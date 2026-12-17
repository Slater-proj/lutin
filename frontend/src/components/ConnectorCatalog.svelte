<script lang="ts">
  // The connectors shipped with Lutin, as a store: known servers pinned to an exact version, with a search, categories and a card each (what it does, what it needs, where it is published),
  // plugged in with a few values. Installing one starts a program, so it is for the machine itself. If the program that runs the server is missing, Lutin downloads it first: the page says
  // so and waits for a click before it does.
  import { onMount, tick } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { installInput, readyToInstall, type CatalogEntry } from "../lib/catalog";
  import { catalogue, t, type MessageKey } from "../lib/messages";
  import { connectorCategories, filterConnectors, needsOf, POPULAR, safeLink } from "../lib/store";
  import { connectorOf } from "../lib/suggestion";
  import Described from "./Described.svelte";
  import { may } from "../lib/rights.svelte";
  import RightsNote from "./RightsNote.svelte";

  let { onchange }: { onchange?: () => void } = $props();

  let entries = $state<CatalogEntry[] | null>(null);
  let problem = $state("");
  let done = $state("");
  let busy = $state(false);
  let opened = $state("");
  let confirming = $state(false);
  let typed = $state<Record<string, string>>({});
  let query = $state("");
  let category = $state<string | null>(null);

  const shown = $derived(entries ? filterConnectors(entries, query, category) : []);
  const categories = $derived(entries ? connectorCategories(entries) : []);

  /** The name of a category: written for the ones of the catalogue, the identifier itself for one that is not (a button must never be empty). */
  function categoryName(id: string): string {
    const key = "store.cn.cat." + id;
    return key in catalogue.en ? t(key as MessageKey) : id;
  }

  function explain(cause: unknown): string {
    if (cause instanceof ApiError) {
      if (cause.code === "configurator") return t("connectors.only_here");
      if (cause.code === "offline") return t("catalog.offline");
      return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
    }
    return t("error.generic", String(cause));
  }

  async function act(action: () => Promise<void>): Promise<void> {
    if (busy) return;
    busy = true;
    try {
      problem = "";
      done = "";
      await action();
    } catch (cause) {
      problem = explain(cause);
    }
    busy = false;
  }

  const load = (): Promise<void> =>
    act(async () => {
      entries = (await api<{ entries: CatalogEntry[] }>("GET", "/mcp-catalog")).entries;
    });

  function open(entry: CatalogEntry): void {
    opened = opened === entry.id ? "" : entry.id;
    confirming = false;
    typed = {};
    problem = "";
    done = "";
  }

  const install = (entry: CatalogEntry, event: SubmitEvent): Promise<void> => {
    event.preventDefault();
    if (entry.prerequisite && !confirming) {
      confirming = true;
      return Promise.resolve();
    }
    return act(async () => {
      const answer = await api<{ connector: string; tool_count: number; allowed_count: number }>("POST", `/mcp-catalog/${encodeURIComponent(entry.id)}/install`, {
        input: installInput(entry.fields, typed),
        confirm: confirming,
      });
      opened = "";
      confirming = false;
      typed = {};
      entries = (await api<{ entries: CatalogEntry[] }>("GET", "/mcp-catalog")).entries;
      onchange?.();
      done = t("catalog.installed", entry.name, answer.tool_count, answer.allowed_count);
    });
  };

  /** The address names a connector (a card in a conversation, or a link): its set-up opens, on the whole list. */
  async function openNamed(): Promise<void> {
    const id = connectorOf(location.hash);
    const entry = entries?.find((candidate) => candidate.id === id);
    if (!entry || entry.installed) return;
    query = "";
    category = null;
    if (opened !== entry.id) open(entry);
    await tick();
    document.getElementById("catalog-card-" + entry.id)?.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  onMount(() => {
    void load().then(openNamed);
    const onHash = (): void => void openNamed();
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  });
</script>

<section class="catalog" aria-labelledby="catalog-title">
  <h3 id="catalog-title" class="visually-hidden">{t("catalog.title")}</h3>
  <RightsNote />
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if done}<p class="done" role="status">{done}</p>{/if}

  {#if entries}
    <div class="search" role="search">
      <label for="catalog-query" class="visually-hidden">{t("store.cn.search_label")}</label>
      <input id="catalog-query" type="search" bind:value={query} placeholder={t("store.cn.search_ph")} autocomplete="off" spellcheck="false" />
    </div>
    <div class="chips" role="group" aria-label={t("store.themes")}>
      <button type="button" class="chip" aria-pressed={category === null} onclick={() => (category = null)}>{t("store.theme_all")}</button>
      <button type="button" class="chip" aria-pressed={category === POPULAR} onclick={() => (category = category === POPULAR ? null : POPULAR)}>{t("store.cn.popular")}</button>
      {#each categories as entry (entry)}
        <button type="button" class="chip" aria-pressed={category === entry} onclick={() => (category = category === entry ? null : entry)}>{categoryName(entry)}</button>
      {/each}
    </div>

    {#if shown.length === 0}
      <p class="empty">{t("store.cn.none")}</p>
    {:else}
      <ul class="cards" aria-label={t("catalog.title")}>
        {#each shown as entry (entry.id)}
          <li class="entry-card" id={"catalog-card-" + entry.id} class:open={opened === entry.id}>
            <div class="head">
              <span class="avatar" aria-hidden="true">{(entry.name.trim()[0] ?? "?").toUpperCase()}</span>
              <div class="who">
                <strong>{entry.name}</strong>
                <span class="muted">{categoryName(entry.category)}</span>
              </div>
            </div>
            <div class="badges">
              {#if entry.popular}<span class="badge pop">{t("store.cn.popular")}</span>{/if}
              {#if entry.online}<span class="badge" title={t("store.cn.online_help")}>{t("store.cn.online")}</span>{/if}
              {#if entry.installed}<span class="badge ok">{t("catalog.installed_badge")}</span>{/if}
              {#if entry.version}<span class="badge">{entry.version}</span>{/if}
            </div>
            <Described text={entry.description} />
            {#if needsOf(entry).length > 0}
              <p class="muted">{t("store.cn.needs")} {needsOf(entry).map((kind) => t(("store.cn.need." + kind) as MessageKey)).join(", ")}</p>
            {/if}
            {#if !entry.installed}
              {#if opened === entry.id}
                <form onsubmit={(event) => install(entry, event)}>
                  {#each entry.fields as field (field.key)}
                    <label for={`catalog-${entry.id}-${field.key}`}>{field.label}</label>
                    {#if field.multiple}
                      <textarea id={`catalog-${entry.id}-${field.key}`} rows="3" placeholder={field.example} bind:value={typed[field.key]} autocomplete="off" spellcheck="false"></textarea>
                    {:else}
                      <input id={`catalog-${entry.id}-${field.key}`} type={field.type === "secret" ? "password" : "text"} placeholder={field.example} bind:value={typed[field.key]} autocomplete="off" spellcheck="false" />
                    {/if}
                  {/each}
                  {#if confirming}<p class="warn" role="status">{entry.prerequisite}</p>{/if}
                  <div class="actions">
                    <button type="submit" class="button primary" disabled={busy || !may() || !readyToInstall(entry.fields, typed)}>{confirming ? t("catalog.confirm_yes") : t("catalog.install")}</button>
                    <button type="button" class="button" onclick={() => open(entry)}>{t("chat.cancel")}</button>
                  </div>
                </form>
              {:else}
                <div class="actions">
                  <button type="button" class="button primary" disabled={busy || !may()} onclick={() => open(entry)}>{t("catalog.set_up")}</button>
                  {#if safeLink(entry.source)}<a class="source" href={safeLink(entry.source)} target="_blank" rel="noopener noreferrer">{t("store.cn.source")}</a>{/if}
                </div>
              {/if}
            {:else if safeLink(entry.source)}
              <div class="actions"><a class="source" href={safeLink(entry.source)} target="_blank" rel="noopener noreferrer">{t("store.cn.source")}</a></div>
            {/if}
          </li>
        {/each}
      </ul>
    {/if}
  {:else if !problem}
    <p class="muted">{t("catalog.loading")}</p>
  {/if}
</section>

<style>
  .catalog {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
  }

  h3,
  p {
    margin: 0;
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .search input {
    box-sizing: border-box;
    width: 100%;
    min-height: var(--target);
    padding: var(--space-2) var(--space-4);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
    background: var(--color-surface);
    color: var(--color-text);
    font: inherit;
  }

  .chips {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  .chip {
    min-height: var(--target);
    padding: 0 var(--space-4);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
    background: var(--color-surface);
    color: var(--color-text);
    font: inherit;
    cursor: pointer;
  }

  .chip:hover {
    background: var(--color-surface-raised);
  }

  .chip[aria-pressed="true"] {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    font-weight: 600;
  }

  .cards {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 17rem), 1fr));
    gap: var(--space-3);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .entry-card {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    min-width: 0;
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  .entry-card.open {
    grid-column: 1 / -1;
    border-color: var(--color-accent);
  }

  .head {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    min-width: 0;
  }

  .who {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }

  .avatar {
    display: grid;
    flex: none;
    place-items: center;
    width: 2.5rem;
    height: 2.5rem;
    border-radius: var(--radius-md);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    font-weight: 700;
  }

  .badges,
  .actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .entry-card:not(.open) .actions {
    margin-top: auto;
  }

  .badge {
    padding: 0 var(--space-2);
    border-radius: var(--radius-pill);
    background: var(--color-surface-raised);
    color: var(--color-text);
    font-size: var(--text-xs);
    font-weight: 600;
  }

  .badge.ok {
    color: var(--color-accent-text);
  }

  .badge.pop {
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
  }

  .source {
    display: inline-flex;
    align-items: center;
    min-height: var(--target);
    padding: 0 var(--space-2);
    font-size: var(--text-sm);
  }

  form {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  label {
    font-weight: 600;
  }

  input[type="text"],
  input[type="password"],
  textarea {
    box-sizing: border-box;
    width: 100%;
    max-width: 32rem;
    min-height: var(--target);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    color: var(--color-text);
    font: inherit;
  }

  .empty {
    padding: var(--space-3);
    border: 1px dashed var(--color-border-strong);
    border-radius: var(--radius-md);
    color: var(--color-text-muted);
  }

  .problem,
  .warn {
    color: var(--color-danger);
    font-size: var(--text-sm);
  }

  .done {
    color: var(--color-accent-text);
    font-size: var(--text-sm);
  }
</style>
