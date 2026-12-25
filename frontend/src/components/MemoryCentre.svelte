<script lang="ts">
  // The memory centre (ADR 0023, UI-002), in Memory once the data update M-4 is done: the durable memory one note at a time, of the person or of a
  // project, searched by words; where each note comes from and every version (who wrote it, from where, why); change, forget, put back an older version, or delete
  // for real after a confirmation that says it cannot be undone. Everything is written by the server (memory_store), which refuses a secret.
  import { formatDay, formatMoment } from "../lib/format";
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { language, t, type MessageKey } from "../lib/messages";
  import { may } from "../lib/rights.svelte";
  import Icon from "./Icon.svelte";
  import type { Projects } from "../lib/types";

  type Memory = { id: string; kind: string; text: string; status: string; created_at: string; version: number; scope: string; project: string };
  type State = { text: string; status: string } | null;
  type Version = { version: number; author: string; source: string; reason: string; time: string; before: State; after: State };

  let list = $state<Memory[] | null>(null);
  let forgotten = $state(false);
  let words = $state("");
  let text = $state("");
  let open = $state("");
  let history = $state<Version[]>([]);
  let editing = $state("");
  let draft = $state("");
  let purging = $state("");
  let busy = $state(false);
  let problem = $state("");

  type Scope = "all" | "me" | "project";
  let scope = $state<Scope>("all");
  let forProject = $state(false); // the note being written is for the project in use only
  let projects = $state<Projects | null>(null);
  const here = $derived(projects?.current ?? "");
  const inProject = (memory: Memory): boolean => memory.scope === "project";
  const shown = $derived((list ?? []).filter((memory) => scope === "all" || (scope === "me" ? !inProject(memory) : inProject(memory) && memory.project === here)));

  /** The name of a project from its id; a project taken out of the list keeps its id. */
  const projectName = (ident: string): string => projects?.projects.find((entry) => entry.id === ident)?.name ?? ident;

  function explain(cause: unknown): string {
    if (cause instanceof ApiError) return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
    return t("error.generic", String(cause));
  }

  async function act(action: () => Promise<void>): Promise<void> {
    busy = true;
    problem = "";
    try {
      await action();
    } catch (cause) {
      problem = explain(cause);
    }
    busy = false;
  }

  async function reload(): Promise<void> {
    const query = "?scope=all" + (forgotten ? "&status=deleted" : "") + (words.trim() ? "&q=" + encodeURIComponent(words.trim()) : ""); // the notes of the projects too: what the model keeps while a project is open
    list = (await api<{ memories: Memory[] }>("GET", "/memories" + query)).memories;
  }

  const load = (): Promise<void> => act(reload);
  const find = (event: SubmitEvent): Promise<void> => {
    event.preventDefault();
    return load();
  };
  const add = (event: SubmitEvent): Promise<void> => {
    event.preventDefault();
    return act(async () => {
      await api("POST", "/memories", forProject && here ? { text, scope: "project", project: here } : { text });
      text = "";
      await reload();
    });
  };
  const save = (memory: Memory): Promise<void> =>
    act(async () => {
      await api("PATCH", `/memories/${memory.id}`, { text: draft });
      editing = "";
      await reload();
    });
  /** From the person to the project in use, or back: a new version of the note. */
  const hand = (memory: Memory): Promise<void> =>
    act(async () => {
      await api("PATCH", `/memories/${memory.id}`, inProject(memory) ? { scope: "user", project: "" } : { scope: "project", project: here });
      await reload();
    });
  const forget = (memory: Memory): Promise<void> =>
    act(async () => {
      await api("DELETE", `/memories/${memory.id}`);
      await reload();
    });
  const restore = (memory: Memory, version: number): Promise<void> =>
    act(async () => {
      await api("POST", `/memories/${memory.id}/restore`, { version });
      open = "";
      await reload();
    });
  const purge = (memory: Memory): Promise<void> =>
    act(async () => {
      await api("POST", `/memories/${memory.id}/purge`, { confirm: true });
      purging = "";
      await reload();
    });
  const showHistory = (memory: Memory): Promise<void> =>
    act(async () => {
      if (open === memory.id) {
        open = "";
        return;
      }
      history = (await api<{ history: Version[] }>("GET", `/memories/${memory.id}`)).history;
      open = memory.id;
    });

  const LONGEST = 600; // characters: what the server keeps of a note
  const NEAR = 480; // the room left is said from here on
  const kind = (name: string): string => t(("mcentre.kind." + name) as MessageKey);
  const author = (name: string): string => t(("mcentre.by." + name) as MessageKey);

  onMount(() => {
    void load();
    api<Projects>("GET", "/projects").then((answer) => (projects = answer), () => undefined);
  });
</script>

{#snippet room(id: string, used: number)}<span class="room" class:full={used >= LONGEST} {id} role="status">{t("mcentre.room", used, LONGEST)}</span>{/snippet}

<section class="memory-centre" aria-labelledby="mcentre-title">
  <div class="top">
    <h2 id="mcentre-title">{t("mcentre.title")}</h2>
    <p class="muted">{t("mcentre.help")}</p>
  </div>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  <form class="new" onsubmit={add}>
    <label class="visually-hidden" for="mcentre-text">{t("mcentre.add")}</label>
    <input id="mcentre-text" type="text" maxlength={LONGEST} placeholder={t("mcentre.add")} aria-describedby={text.length >= NEAR ? "mcentre-room" : undefined} bind:value={text} />
    {#if text.length >= NEAR}{@render room("mcentre-room", text.length)}{/if}
    {#if here}
      <select aria-label={t("mcentre.for_whom")} value={forProject ? "project" : "me"} onchange={(event) => (forProject = event.currentTarget.value === "project")}>
        <option value="me">{t("mcentre.for_me")}</option>
        <option value="project">{t("mcentre.for_project", projectName(here))}</option>
      </select>
    {/if}
    <button type="submit" class="button primary" disabled={busy || !text.trim()}>{t("notes.keep")}</button>
  </form>
  <div class="filters">
    <fieldset class="scopes">
      <legend class="visually-hidden">{t("mcentre.scope")}</legend>
      {#each ["all", "me", ...(here ? ["project"] : [])] as Scope[] as value (value)}
        <label><input type="radio" name="memory-scope" {value} bind:group={scope} />{t(("mcentre.scope_" + value) as "mcentre.scope_all")}</label>
      {/each}
    </fieldset>
    <form class="row" role="search" onsubmit={find}>
      <label class="visually-hidden" for="mcentre-search">{t("mcentre.search")}</label>
      <input id="mcentre-search" type="search" placeholder={t("mcentre.search")} bind:value={words} />
      <button type="submit" class="button" disabled={busy}>{t("olib.search")}</button>
    </form>
    <label class="check"><input type="checkbox" bind:checked={forgotten} disabled={busy} onchange={load} /> {t("mcentre.show_forgotten")}</label>
  </div>
  {#if list}
    {#if shown.length === 0}<p class="empty">{t(list.length || forgotten || words.trim() ? "mcentre.none" : "mcentre.empty")}</p>{/if}
    <ul class="memories">
      {#each shown as memory (memory.id)}
        <li class:wide={open === memory.id || editing === memory.id}>
          {#if editing === memory.id}
            <form class="row" onsubmit={(event) => { event.preventDefault(); void save(memory); }}>
              <label class="visually-hidden" for={"mcentre-edit-" + memory.id}>{t("mcentre.edit")}</label>
              <input id={"mcentre-edit-" + memory.id} type="text" maxlength={LONGEST} aria-describedby={draft.length >= NEAR ? "mcentre-room-edit" : undefined} bind:value={draft} />
              {#if draft.length >= NEAR}{@render room("mcentre-room-edit", draft.length)}{/if}
              <button type="submit" class="button primary" disabled={busy || !draft.trim()}>{t("mcentre.save")}</button>
              <button type="button" class="button quiet" onclick={() => (editing = "")}>{t("chat.cancel")}</button>
            </form>
          {:else}
            <span class="owner" class:project={inProject(memory)}><Icon name={inProject(memory) ? "projects" : "person"} size={14} />{inProject(memory) ? projectName(memory.project) : t("mcentre.mine")}</span>
            <span class="text">{memory.text}</span>
            <span class="muted">{kind(memory.kind)} · {formatDay(memory.created_at, language())}</span>
            <span class="actions">
              {#if memory.status === "active"}
                <button type="button" class="button quiet" disabled={busy} onclick={() => { editing = memory.id; draft = memory.text; }}>{t("mcentre.edit")}</button>
                {#if here && (!inProject(memory) || memory.project === here)}<button type="button" class="button quiet" disabled={busy} title={t(inProject(memory) ? "mcentre.to_me_help" : "mcentre.to_project_help")} onclick={() => hand(memory)}>{t(inProject(memory) ? "mcentre.to_me" : "mcentre.to_project")}</button>{/if}
                <button type="button" class="button quiet" disabled={busy} onclick={() => forget(memory)}>{t("mcentre.forget")}</button>
              {:else}
                <button type="button" class="button quiet" disabled={busy} onclick={() => restore(memory, memory.version - 1)}>{t("mcentre.put_back")}</button>
                <button type="button" class="button quiet danger" disabled={busy || !may()} onclick={() => (purging = memory.id)}>{t("mcentre.purge")}</button>
              {/if}
              <button type="button" class="button quiet" disabled={busy} aria-expanded={open === memory.id} onclick={() => showHistory(memory)}>{t("mcentre.history")}</button>
            </span>
          {/if}
          {#if purging === memory.id}
            <p class="confirm" role="group" aria-label={t("mcentre.purge")}>
              <span>{t("mcentre.purge_confirm", memory.text)}</span>
              <button type="button" class="button danger" disabled={busy} onclick={() => purge(memory)}>{t("mcentre.purge_yes")}</button>
              <button type="button" class="button" onclick={() => (purging = "")}>{t("chat.cancel")}</button>
            </p>
          {/if}
          {#if open === memory.id}
            <ol class="history">
              {#each history as version (version.version)}
                <li>
                  <span class="muted">{t("mcentre.version", version.version, formatMoment(version.time, language()), author(version.author), version.source || "—")}</span>
                  <span>{version.after ? version.after.text : ""}{version.after?.status === "deleted" ? " — " + t("mcentre.forgotten") : ""}</span>
                  {#if version.reason}<span class="muted">{version.reason}</span>{/if}
                  {#if version.version < memory.version && version.after?.status === "active"}
                    <button type="button" class="button quiet" disabled={busy} onclick={() => restore(memory, version.version)}>{t("mcentre.back_to")}</button>
                  {/if}
                </li>
              {/each}
            </ol>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
</section>

<style>
  .memory-centre {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
  }

  h2,
  p {
    margin: 0;
  }

  h2 {
    font-size: var(--text-lg);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .new,
  .row,
  .filters {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: center;
  }

  .new input {
    flex: 1 1 18rem;
  }

  .row input {
    flex: 1 1 12rem;
  }

  .filters {
    gap: var(--space-2) var(--space-4);
  }

  .scopes {
    display: inline-flex;
    margin: 0;
    padding: var(--space-1);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-surface);
  }

  .scopes label {
    display: inline-flex;
    align-items: center;
    min-height: 2.25rem;
    padding: 0 var(--space-3);
    border-radius: var(--radius-sm);
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    cursor: pointer;
  }

  .scopes label:has(input:checked) {
    background: var(--color-surface-raised);
    color: var(--color-text);
    font-weight: var(--weight-strong);
  }

  .scopes label:has(input:focus-visible) {
    outline: 2px solid var(--color-focus);
  }

  .scopes input {
    position: absolute;
    width: 1px;
    height: 1px;
    opacity: 0;
  }

  .check {
    display: inline-flex;
    gap: var(--space-2);
    align-items: center;
    min-height: var(--target);
    font-size: var(--text-sm);
  }

  .memories {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 21rem), 1fr));
    gap: var(--space-3);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .memories > li {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  .memories > li.wide {
    grid-column: 1 / -1;
  }

  .text {
    flex: 1;
    overflow-wrap: anywhere;
  }

  .owner {
    display: inline-flex;
    align-items: center;
    align-self: flex-start;
    gap: var(--space-1);
    padding: 0 var(--space-2);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    font-weight: var(--weight-strong);
  }

  .owner.project {
    border-color: transparent;
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: 0 var(--space-1);
    margin: 0 calc(-1 * var(--space-2)) calc(-1 * var(--space-1));
  }

  /* what can be done with a note stays a line of words under it: the note is what one reads */
  .actions .button {
    padding: 0 var(--space-2);
    border-color: transparent;
    font-size: var(--text-sm);
    font-weight: 500;
  }

  .actions .button:not(.danger):not(:hover) {
    color: var(--color-text-muted);
  }

  .history {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin: 0;
    padding: var(--space-2) 0 0 var(--space-4);
    border-top: 1px solid var(--color-border);
  }

  .history li {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: baseline;
    overflow-wrap: anywhere; /* a note, a source or a reason may be one long word */
  }

  .history li > span {
    min-width: 0;
  }

  .room {
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    font-variant-numeric: tabular-nums;
  }

  .room.full {
    color: var(--color-danger);
  }
</style>
