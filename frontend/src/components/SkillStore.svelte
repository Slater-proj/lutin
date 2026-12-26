<script lang="ts">
  // The skills side of the store: themes (pre-made searches), skills picked by hand, a search box, and a card for each skill with one button that opens the review. The review
  // (SkillReview) is the same as in the Settings: what the server found in the files, each risk accepted on its own, a second press to copy. Nothing is read from the network
  // until the person searches or looks at a skill. A search goes either to the skills.sh directory (the most installed first; the words typed are sent to skills.sh, and the page says
  // so before the search) or to the repositories of the sources. A hit of the directory is only a name and a repository: its repository is added to the sources by a click when it
  // is not there, then the card is read from the repository and reviewed like any other, so no check is skipped.
  import { onMount, tick } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { language, t, type MessageKey } from "../lib/messages";
  import { may } from "../lib/rights.svelte";
  import { directoryPath, formatInstalls, mergeDirectory, picksFor, safeLink, SKILL_THEMES, mergeHits, searchTerms, type DirectoryHit, type Hit, type SkillPick } from "../lib/store";
  import { searchPath, type SkillCard } from "../lib/thirdskills";
  import Described from "./Described.svelte";
  import RightsNote from "./RightsNote.svelte";
  import SkillReview from "./SkillReview.svelte";

  type Page = { sources: { repo: string; name: string; default: boolean }[]; projects: { id: string; name: string }[]; current: string; offline: boolean };
  type Found = { skills: Hit[]; total: number; page: number; more: boolean };

  const lang = language();

  let page = $state<Page | null>(null);
  let query = $state("");
  let theme = $state<string | null>(null);
  let where = $state<"directory" | "sources">("directory");
  let hits = $state<Hit[] | null>(null);
  let directory = $state<DirectoryHit[] | null>(null);
  let searched = $state(""); // what the results are for, shown in their title
  let more = $state(false);
  let current = $state(1); // the page of results last read
  let searching = $state(false);
  let problem = $state("");
  let done = $state("");
  let busy = $state(false);
  let card = $state<SkillCard | null>(null);
  let review = $state<HTMLElement | null>(null);

  const picks = $derived(picksFor(theme));
  const themeOf = $derived(SKILL_THEMES.find((entry) => entry.id === theme) ?? null);
  const offline = $derived(page?.offline ?? false);

  function explain(cause: unknown): string {
    if (cause instanceof ApiError) {
      if (cause.code === "configurator") return t("tps.only_here");
      if (cause.code === "offline") return t("store.sk.offline");
      return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
    }
    return t("error.generic", String(cause));
  }

  async function act(action: () => Promise<void>): Promise<void> {
    if (busy) return;
    busy = true;
    try {
      problem = "";
      await action();
    } catch (cause) {
      problem = explain(cause);
    }
    busy = false;
  }

  /** Run the searches of what is typed, or of the words of the chosen theme. The sources are read only now, because the person asked. */
  async function run(next = false): Promise<void> {
    const terms = searchTerms(query, themeOf);
    if (terms.length === 0) {
      hits = null;
      directory = null;
      return;
    }
    done = "";
    searching = true;
    if (where === "directory") {
      await act(async () => {
        const lists: DirectoryHit[][] = [];
        for (const term of terms) {
          const path = directoryPath(term);
          if (path === null) continue;
          lists.push((await api<{ skills: DirectoryHit[] }>("GET", path)).skills);
        }
        directory = mergeDirectory(lists);
        more = false;
        searched = terms.length === 1 ? terms[0] : t(("store.theme." + theme) as MessageKey);
      });
      searching = false;
      return;
    }
    await act(async () => {
      const lists: Hit[][] = [];
      const wanted = next ? current + 1 : 1;
      let remaining = false;
      for (const term of terms) {
        const answer = await api<Found>("GET", searchPath(term, [], wanted));
        lists.push(answer.skills);
        remaining = terms.length === 1 && answer.more;
        current = answer.page;
      }
      hits = mergeHits(next && hits ? [hits, ...lists] : lists);
      more = remaining;
      searched = terms.length === 1 ? terms[0] : t(("store.theme." + theme) as MessageKey);
    });
    searching = false;
  }

  function choose(id: string): void {
    theme = theme === id ? null : id;
    query = "";
    hits = null;
    directory = null;
    if (theme) void run();
  }

  function submit(event: SubmitEvent): void {
    event.preventDefault();
    theme = null;
    void run();
  }

  async function readCard(repo: string, dir: string): Promise<void> {
    card = null;
    done = "";
    card = await api<SkillCard>("GET", `/third-party-skills/card?repo=${encodeURIComponent(repo)}&dir=${encodeURIComponent(dir)}`);
  }

  async function reveal(): Promise<void> {
    await tick();
    review?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  async function look(repo: string, dir: string): Promise<void> {
    await act(() => readCard(repo, dir));
    await reveal();
  }

  function markListed(repo: string, listed: boolean): void {
    if (directory) directory = directory.map((other) => (other.repo === repo ? { ...other, listed } : other));
  }

  /** From a hit of the directory to the card: the repository joins the sources when the person clicked for it (the card only reads a repository of the sources), the folder of the skill is looked up in it, then the usual card. */
  async function reviewHit(hit: DirectoryHit): Promise<void> {
    await act(async () => {
      let added = false;
      if (!hit.listed) {
        const answer = await api<{ sources: { repo: string; name: string; default: boolean }[] }>("POST", "/third-party-skills/sources", { repo: hit.repo });
        added = true;
        if (page) page.sources = answer.sources;
        markListed(hit.repo, true);
      }
      try {
        const found = await api<{ repo: string; dir: string }>("GET", `/third-party-skills/resolve?repo=${encodeURIComponent(hit.repo)}&skill=${encodeURIComponent(hit.skill)}`);
        await readCard(found.repo, found.dir);
      } catch (cause) {
        if (added) {
          // The source was only added to read this skill: when it cannot be read, the source does not stay behind.
          await api("DELETE", `/third-party-skills/sources?repo=${encodeURIComponent(hit.repo)}`).catch(() => undefined);
          markListed(hit.repo, false);
          if (page) page.sources = page.sources.filter((source) => source.repo !== hit.repo);
        }
        throw cause;
      }
      if (added) done = t("store.sk.dir_added", hit.repo);
    });
    await reveal();
  }

  function installed(name: string, project: string): void {
    card = null;
    done = t("store.sk.done", name, page?.projects.find((entry) => entry.id === project)?.name ?? project);
  }

  const pickText = (pick: SkillPick): string => t(("store.pick." + pick.id) as MessageKey);
  const initial = (name: string): string => (name.trim()[0] ?? "?").toUpperCase();

  onMount(() => {
    // not one of the actions that wait for each other: a search asked before this answer would be dropped without a word
    void api<Page>("GET", "/third-party-skills").then((answer) => (page = answer), (cause) => (problem = explain(cause)));
  });
</script>

<section class="skills" aria-labelledby="store-sk-title">
  <h2 id="store-sk-title" class="visually-hidden">{t("store.mode.skills")}</h2>
  <RightsNote />

  {#if offline}<p class="warn" role="status">{t("store.sk.offline")}</p>{/if}
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if done}
    <p class="done" role="status">{done} <a href="#/extensions/skills">{t("store.sk.validate_link")}</a></p>
  {/if}

  <fieldset class="where">
    <legend>{t("store.sk.where")}</legend>
    <label><input type="radio" name="store-sk-where" value="directory" bind:group={where} onchange={() => { hits = null; directory = null; }} /> {t("store.sk.where_directory")}</label>
    <label><input type="radio" name="store-sk-where" value="sources" bind:group={where} onchange={() => { hits = null; directory = null; }} /> {t("store.sk.where_sources")}</label>
  </fieldset>
  <p class="muted" id="store-sk-note">{where === "directory" ? t("store.sk.directory_note") : t("store.sk.sources_note")}</p>

  <form class="search" role="search" onsubmit={submit}>
    <label for="store-sk-query" class="visually-hidden">{t("store.sk.search_label")}</label>
    <input id="store-sk-query" type="search" aria-describedby="store-sk-note" bind:value={query} placeholder={t("store.sk.search_ph")} autocomplete="off" spellcheck="false" />
    <button type="submit" class="button primary" disabled={busy || offline || !may() || query.trim().length < (where === "directory" ? 2 : 1)}>{t("store.sk.search_go")}</button>
  </form>

  <div class="chips" role="group" aria-label={t("store.themes")}>
    {#each SKILL_THEMES as entry (entry.id)}
      <button type="button" class="chip" aria-pressed={theme === entry.id} disabled={busy || !may()} onclick={() => choose(entry.id)}>{t(("store.theme." + entry.id) as MessageKey)}</button>
    {/each}
  </div>

  {#if card && page}
    <div bind:this={review} class="review">
      {#key card.repo + "/" + card.dir}
        <SkillReview {card} projects={page.projects} project={page.current || page.projects[0]?.id || ""} {offline} onclose={() => (card = null)} ondone={installed} />
      {/key}
    </div>
  {/if}

  {#if searching}
    <p class="muted" role="status">{where === "directory" ? t("store.sk.dir_searching") : t("store.sk.searching")}</p>
  {:else if where === "directory" && directory !== null}
    <div class="group">
      <h3>{t("store.sk.results", directory.length, searched)}</h3>
      {#if directory.length === 0}
        <p class="empty">{t("store.sk.dir_none", searched)}</p>
      {:else}
        <ul class="cards" aria-label={t("store.sk.results", directory.length, searched)}>
          {#each directory as hit (hit.repo + "/" + hit.skill)}
            <li class="card">
              <div class="head">
                <span class="avatar" aria-hidden="true">{initial(hit.name)}</span>
                <div class="who">
                  <strong>{hit.name}</strong>
                  <span class="muted">{t("store.sk.from", hit.repo)}</span>
                </div>
              </div>
              <p class="muted">
                <span class="badge info">{t("store.sk.dir_installs", formatInstalls(hit.installs, language()))}</span>
                {#if hit.listed}<span class="badge">{t("store.sk.dir_in_sources")}</span>{/if}
              </p>
              {#if !hit.listed}<p class="muted">{t("store.sk.dir_add_help", hit.repo)}</p>{/if}
              <div class="actions">
                <button type="button" class="button" disabled={busy || offline || !may()} onclick={() => reviewHit(hit)}>{hit.listed ? t("store.sk.look") : t("store.sk.dir_add")}</button>
                {#if safeLink(hit.url)}<a href={safeLink(hit.url)} target="_blank" rel="noopener noreferrer">{t("store.sk.dir_view")}</a>{/if}
              </div>
            </li>
          {/each}
        </ul>
      {/if}
    </div>
  {:else if where === "sources" && hits !== null}
    <div class="group">
      <h3>{t("store.sk.results", hits.length, searched)}</h3>
      {#if hits.length === 0}
        <p class="empty">{t("store.sk.none", searched)}</p>
      {:else}
        <ul class="cards" aria-label={t("store.sk.results", hits.length, searched)}>
          {#each hits as hit (hit.repo + "/" + hit.dir)}
            <li class="card">
              <div class="head">
                <span class="avatar" aria-hidden="true">{initial(hit.name)}</span>
                <div class="who">
                  <strong>{hit.name}</strong>
                  <span class="muted">{t("store.sk.from", hit.repo)}</span>
                </div>
              </div>
              {#if hit.description}
                <Described text={hit.description} lang="en" />
              {:else}
                <p class="muted">{t("store.sk.no_description")}</p>
              {/if}
              <p class="muted">{t("tps.files", hit.files)} · {t("tps.tokens", hit.tokens)}{#if hit.scripts}{" "}· <span class="badge warning">{t("tps.scripts")}</span>{/if}</p>
              <div class="actions"><button type="button" class="button" disabled={busy || offline || !may()} onclick={() => look(hit.repo, hit.dir)}>{t("store.sk.look")}</button></div>
            </li>
          {/each}
        </ul>
        {#if more}<div class="actions"><button type="button" class="button" disabled={busy || offline || !may()} onclick={() => run(true)}>{t("tps.more")}</button></div>{/if}
      {/if}
    </div>
  {/if}

  {#if picks.length > 0}
    <div class="group">
      <h3>{t("store.sk.picks")}</h3>
      <p class="muted">{t("store.sk.picks_help")}</p>
      <ul class="cards" aria-label={t("store.sk.picks")}>
        {#each picks as pick (pick.id)}
          <li class="card">
            <div class="head">
              <span class="avatar" aria-hidden="true">{initial(pick.id)}</span>
              <div class="who">
                <strong>{pick.id}</strong>
                <span class="muted">{t("store.sk.from", pick.repo)}</span>
              </div>
            </div>
            <Described text={pickText(pick)} lang={lang} />
            <div class="actions"><button type="button" class="button" disabled={busy || offline || !may()} onclick={() => look(pick.repo, pick.dir)}>{t("store.sk.look")}</button></div>
          </li>
        {/each}
      </ul>
    </div>
  {/if}

  <p class="muted">{t("store.sk.manage")} <a href="#/extensions/skills">{t("store.sk.manage_link")}</a></p>
</section>

<style>
  .skills {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
  }

  h2,
  h3,
  p {
    margin: 0;
  }

  h3 {
    font-size: var(--text-md);
  }

  .group {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  .search {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  .search input {
    flex: 1 1 14rem;
    min-width: 0;
    min-height: var(--target);
    padding: var(--space-2) var(--space-4);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
    background: var(--color-surface);
    color: var(--color-text);
    font: inherit;
  }

  .where {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2) var(--space-4);
    margin: 0;
    padding: 0;
    border: 0;
  }

  .where legend {
    padding: 0;
    margin-bottom: var(--space-1);
    font-weight: 600;
  }

  .where label {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target);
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

  .chip:hover:not(:disabled) {
    background: var(--color-surface-raised);
  }

  .chip[aria-pressed="true"] {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    font-weight: 600;
  }

  .chip:disabled {
    opacity: 0.6;
    cursor: default;
  }

  .cards {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 17rem), 1fr));
    gap: var(--space-3);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .card {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    min-width: 0;
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  .card .actions {
    margin-top: auto;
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

  .who strong,
  .who .muted {
    overflow-wrap: anywhere;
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

  .actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .badge {
    padding: 0 var(--space-2);
    border-radius: var(--radius-pill);
    background: var(--color-warning-soft);
    color: var(--color-text);
    font-size: var(--text-xs);
    font-weight: 600;
  }

  .badge.info {
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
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
