<script lang="ts">
  // The sends (#/journal/sends): the rings, then a line for each text that left this machine, the latest first. A line opens beside the list with what left
  // exactly; its address (#/journal/sends/<id>) is what an answer of the chat links to.
  import { formatMoment } from "../lib/format";
  import { onMount, tick } from "svelte";
  import { api, saveFile } from "../lib/api";
  import { language, t } from "../lib/messages";
  import { filtered, KINDS, NO_FILTER, NO_PROJECT, projectsOf, sendAddress, type Filter, type SendEntry, type SendLog } from "../lib/outbound";
  import { may } from "../lib/rights.svelte";
  import { explainError } from "../lib/session_rights";
  import Box from "./Box.svelte";
  import Icon from "./Icon.svelte";
  import OutboundRings from "./OutboundRings.svelte";
  import OutboundText, { removed, why } from "./OutboundText.svelte";

  const PAGE = 100; // lines drawn at once
  let log = $state<SendLog | null>(null);
  let offline = $state(false);
  let filter = $state<Filter>({ ...NO_FILTER });
  let drawn = $state(PAGE);
  let opened = $state<SendEntry | null>(null);
  let problem = $state("");
  let done = $state("");
  let busy = $state(false);
  let asked = $state<"" | "texts" | "log">(""); // what is deleted does not come back: asked once more
  let from: HTMLElement | null = null; // the button that opened the panel: it gets the focus back

  const entries = $derived(log?.entries ?? []);
  const shown = $derived(filtered(entries, filter));
  const projects = $derived(projectsOf(entries));
  const narrowed = $derived(!!(filter.place || filter.kind || filter.project));

  async function load(): Promise<void> {
    try {
      log = await api<SendLog>("GET", "/outbound/log?limit=1000");
      problem = "";
    } catch (cause) {
      problem = explainError(cause);
    }
  }

  const named = (): string => decodeURIComponent(location.hash.split("/")[3] ?? "");

  /** The line an address names, once the list is read. */
  function follow(): void {
    const id = named();
    const found = id ? entries.find((entry) => entry.id === id) : undefined;
    if (found) opened = found;
    else if (!id && opened?.id) opened = null;
    if (id && log && !found) problem = t("journal.not_found");
  }

  onMount(() => {
    void load().then(follow);
    api<{ active: boolean }>("GET", "/offline").then((answer) => (offline = answer.active), () => {});
    addEventListener("hashchange", follow);
    return () => removeEventListener("hashchange", follow);
  });

  function open(entry: SendEntry, button: HTMLElement): void {
    from = button;
    opened = entry;
    history.replaceState(history.state, "", entry.id ? sendAddress(entry.id) : "#/journal/sends");
  }

  function close(): void {
    opened = null;
    history.replaceState(history.state, "", "#/journal/sends");
    const button = from;
    from = null;
    void tick().then(() => (button?.isConnected ? button : document.querySelector<HTMLElement>(".sends"))?.focus());
  }

  async function remove(what: "texts" | "log"): Promise<void> {
    asked = "";
    busy = true;
    done = "";
    try {
      await api("DELETE", "/outbound/" + what);
      done = t(what === "texts" ? "journal.texts_deleted" : "journal.log_cleared");
      opened = null;
      await load();
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }

  const save = (): void => saveFile(new Blob([JSON.stringify(shown, null, 2)], { type: "application/json" }), "lutin-outbound-log.json");
  const when = (at: string): string => formatMoment(at, language());
</script>

<div class="sends" tabindex="-1">
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if !log}
    {#if !problem}<p class="muted" role="status">{t("journal.loading")}</p>{/if}
  {:else}
    <Box><OutboundRings {entries} {offline} chosen={filter.place} onchoose={(place) => ((filter.place = place), (drawn = PAGE))} /></Box>
    {#if entries.length}
      <div class="bar">
        <label>{t("journal.filter_kind")}
          <select bind:value={filter.kind} onchange={() => (drawn = PAGE)}>
            <option value="">{t("journal.all_kinds")}</option>
            {#each KINDS as kind (kind)}<option value={kind}>{t(`journal.kind.${kind}`)}</option>{/each}
          </select>
        </label>
        <label>{t("journal.project")}
          <select bind:value={filter.project} onchange={() => (drawn = PAGE)}>
            <option value="">{t("journal.all_projects")}</option>
            {#each projects as project (project.id)}<option value={project.id}>{project.id === NO_PROJECT ? t("journal.no_project") : project.name || project.id}</option>{/each}
          </select>
        </label>
        <p class="muted count" role="status">{t("journal.count", shown.length)}{#if log.more}{" " + t("journal.only_latest", entries.length)}{/if}</p>
        {#if narrowed}<button type="button" class="button quiet" onclick={() => (filter = { ...NO_FILTER })}>{t("journal.show_all")}</button>{/if}
      </div>
      {#if shown.length}
        <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
        <div class="table" tabindex="0" role="region" aria-label={t("journal.table")}>
          <!-- the roles are written: laid as cards (the styles below), a table and its lines lose theirs -->
          <!-- svelte-ignore a11y_no_redundant_roles -->
          <table role="table">
            <thead role="rowgroup">
              <tr role="row">
                <th role="columnheader" scope="col">{t("journal.when")}</th>
                <th role="columnheader" scope="col">{t("journal.to")}</th>
                <th role="columnheader" scope="col">{t("journal.why")}</th>
                <th role="columnheader" scope="col" class="wide">{t("journal.project")}</th>
                <th role="columnheader" scope="col" class="wide">{t("journal.removed")}</th>
                <th role="columnheader" scope="col" class="wide number">{t("journal.tokens")}</th>
                <th role="columnheader" scope="col">{t("journal.state")}</th>
                <th role="columnheader" scope="col"><span class="visually-hidden">{t("journal.details")}</span></th>
              </tr>
            </thead>
            <tbody role="rowgroup">
              {#each shown.slice(0, drawn) as entry, index (entry.id || entry.at + index)}
                <tr role="row" class:current={opened === entry}>
                  <td role="cell" class="nowrap at"><time datetime={entry.at}>{when(entry.at)}</time></td>
                  <td role="cell" class="to">
                    <strong>{entry.service || t("journal.unnamed")}</strong>{#if entry.model}<span class="muted">{" · " + entry.model}</span>{/if}
                    <span class={"place " + entry.place}><span class="mark" aria-hidden="true"></span>{t(`journal.place.${entry.place}`)}</span>
                  </td>
                  <td role="cell" class="why">{#if entry.kind !== "model"}<span class="muted">{t(`journal.kind.${entry.kind}`) + " · "}</span>{/if}{why(entry)}</td>
                  <td role="cell" class="wide">{entry.project_name || (entry.project ? entry.project : "—")}</td>
                  <td role="cell" class="wide">{removed(entry) || "—"}</td>
                  <td role="cell" class="wide number nowrap">{entry.tokens_in || entry.tokens_out ? t("journal.tokens_short", (entry.tokens_in ?? 0).toLocaleString(language()), (entry.tokens_out ?? 0).toLocaleString(language())) : "—"}</td>
                  <td role="cell" class={"nowrap state " + entry.status}>{t(`journal.status.${entry.status}`)}</td>
                  <td role="cell" class="see"><button type="button" class="button quiet" aria-expanded={opened === entry} onclick={(event) => open(entry, event.currentTarget)}><Icon name="eye" size={16} />{t("journal.see")}<span class="visually-hidden">{" " + entry.service + " " + when(entry.at)}</span></button></td>
                </tr>
              {/each}
            </tbody>
          </table>
        </div>
        {#if shown.length > drawn}<button type="button" class="button more" onclick={() => (drawn += PAGE)}>{t("journal.more", shown.length - drawn)}</button>{/if}
      {:else}
        <p class="muted">{t("journal.none_match")}</p>
      {/if}
      <div class="actions">
        <button type="button" class="button" onclick={save}><Icon name="down" size={16} />{t("journal.export")}</button>
        {#if asked}
          <div class="confirm">
            <p>{t(asked === "texts" ? "journal.confirm_texts" : "journal.confirm_log")}</p>
            <button type="button" class="button danger" disabled={busy} onclick={() => asked && remove(asked)}>{t("confirm.do_it")}</button>
            <button type="button" class="button" onclick={() => (asked = "")}>{t("chat.cancel")}</button>
          </div>
        {:else}
          <button type="button" class="button" disabled={busy || !may() || !entries.some((entry) => entry.text)} onclick={() => (asked = "texts")}>{t("journal.delete_texts")}</button>
          <button type="button" class="button danger" disabled={busy || !may()} onclick={() => (asked = "log")}>{t("journal.clear")}</button>
        {/if}
      </div>
    {/if}
    {#if done}<p class="muted" role="status">{done}</p>{/if}
    <p class="muted">{t("journal.kept")}</p>
  {/if}
</div>
{#if opened}<OutboundText entry={opened} onclose={close} />{/if}

<style>
  .sends {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
    min-width: 0;
    container-type: inline-size; /* what is drawn follows the room beside the menus, not the window */
  }

  .sends:focus {
    outline: none;
  }

  p {
    margin: 0;
  }

  .muted {
    color: var(--color-text-muted);
  }

  .bar,
  .actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2) var(--space-4);
  }

  .bar label {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .bar select {
    max-width: 14rem;
  }

  .count {
    margin-inline-start: auto;
    font-size: var(--text-sm);
  }

  .table {
    position: relative; /* the hidden texts inside scroll with it */
    overflow: auto;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  table {
    width: 100%;
    border-collapse: collapse;
    font-size: var(--text-sm);
  }

  th {
    padding: var(--space-3);
    border-bottom: 1px solid var(--color-border);
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    font-weight: var(--weight-strong);
    text-align: left;
    white-space: nowrap;
  }

  td {
    padding: var(--space-2) var(--space-3);
    vertical-align: middle;
    overflow-wrap: break-word; /* a column is never narrower than its longest word */
  }

  tbody tr + tr > * {
    border-top: 1px solid var(--color-border);
  }

  tbody tr:hover,
  tr.current {
    background: var(--color-surface-raised);
  }

  .nowrap,
  td .button {
    white-space: nowrap;
  }

  .number {
    font-variant-numeric: tabular-nums;
    text-align: right;
  }

  .why {
    max-width: 24rem;
  }

  .place {
    --tone: var(--color-accent);
    display: flex;
    align-items: center;
    gap: var(--space-1);
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  .place.local_network {
    --tone: var(--color-file);
  }

  .place.internet {
    --tone: var(--color-warning);
  }

  .mark {
    flex: none;
    width: 0.5rem;
    height: 0.5rem;
    border-radius: 50%;
    background: var(--tone);
  }

  .state.failed {
    color: var(--color-danger);
  }

  .more {
    align-self: center;
  }

  .problem {
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-danger);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }

  /* The columns left out here are in the panel of the line. */
  @container (max-width: 56rem) {
    .wide {
      display: none;
    }
  }

  /* No room for columns: each send is a small card, the same cells laid on three lines. */
  @container (max-width: 40rem) {
    thead {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
    }

    table,
    tbody {
      display: block;
    }

    tbody tr {
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto;
      gap: var(--space-1) var(--space-3);
      align-items: center;
      padding: var(--space-3) var(--space-4);
    }

    tbody tr + tr {
      border-top: 1px solid var(--color-border);
    }

    tbody tr > td {
      padding: 0;
      border: 0;
    }

    .to {
      order: 1;
    }

    .state {
      order: 2;
      color: var(--color-text-muted);
    }

    .state.failed {
      color: var(--color-danger);
    }

    .why {
      order: 3;
      grid-column: 1 / -1;
      max-width: none;
    }

    .at {
      order: 4;
      color: var(--color-text-muted);
      font-size: var(--text-xs);
    }

    .see {
      order: 5;
    }
  }
</style>
