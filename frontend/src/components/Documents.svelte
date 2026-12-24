<script lang="ts">
  // The documents of Memory (docs/modernization/PARITY.md, item 14): those Lutin reads in the work folder and a search in them (with the notes, skills
  // and conversations); and the small model of the search by meaning, installed with one click from this machine.
  import { seenInterval } from "../lib/seen_interval";
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { loadRights, may } from "../lib/rights.svelte";
  import { formatBytes, percent } from "../lib/format";
  import { language, t, type MessageKey } from "../lib/messages";

  type DocumentsView = { folders: string[]; formats: string[]; files: { name: string; passages: number }[]; errors: string[]; max: number };
  type Passage = { source: string; title: string; extract: string; conversation: boolean; tier: string };
  type Meaning = { active: boolean; model: string; installed: boolean; installation: { state: string; done_bytes: number; total_bytes: number; error: string } };

  const lang = language();
  let docs = $state<DocumentsView | null>(null);
  let words = $state("");
  let passages = $state<Passage[] | null>(null);
  let meaning = $state<Meaning | null>(null);
  const canConfigure = $derived(may());
  let busy = $state(false);
  let problem = $state("");
  let timer: ReturnType<typeof setInterval> | undefined;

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

  const search = (event: SubmitEvent): Promise<void> => {
    event.preventDefault();
    return act(async () => void (passages = (await api<{ passages: Passage[] }>("GET", "/documents/search?q=" + encodeURIComponent(words.trim()))).passages));
  };
  /** The installation followed while it runs; three reads in a row that fail stop the following and say why (it never polls forever). */
  function follow(): void {
    clearInterval(timer);
    let misses = 0;
    timer = seenInterval(async () => {
      try {
        meaning = await api<Meaning>("GET", "/search-by-meaning");
        misses = 0;
      } catch (cause) {
        misses += 1;
        if (misses >= 3) {
          clearInterval(timer);
          problem = explain(cause);
        }
        return;
      }
      if (meaning?.installation.state !== "running") clearInterval(timer);
    }, 1500);
  }

  const install = (): Promise<void> =>
    act(async () => {
      meaning = await api<Meaning>("POST", "/search-by-meaning/install", {});
      follow();
    });

  onMount(() => {
    api<DocumentsView>("GET", "/documents").then((answer) => (docs = answer), (cause) => (problem = explain(cause)));
    api<Meaning>("GET", "/search-by-meaning").then((answer) => {
      meaning = answer;
      if (answer.installation.state === "running") follow(); // started earlier, maybe from another screen
    }, () => undefined);
    void loadRights();
    return () => clearInterval(timer);
  });
</script>

<section class="documents" aria-labelledby="documents-title">
  <h2 id="documents-title">{t("docs.title")}</h2>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if docs}
    <p class="muted">{t("docs.where", docs.folders.join(", "), docs.formats.join(" "))}</p>
    {#if docs.files.length}
      <details>
        <summary>{t("docs.files", docs.files.length)}</summary>
        <ul>{#each docs.files as file (file.name)}<li>{file.name} <span class="muted">{t("docs.passages", file.passages)}</span></li>{/each}</ul>
      </details>
    {:else}
      <p class="muted">{t("docs.none")}</p>
    {/if}
    {#each docs.errors as error, index (index)}<p class="warn">{error}</p>{/each}
  {/if}
  <form class="row" onsubmit={search}>
    <label class="field" for="documents-search">{t("docs.search")}</label>
    <input id="documents-search" type="search" bind:value={words} />
    <button type="submit" class="button" disabled={busy || words.trim().length < 2}>{t("olib.search")}</button>
  </form>
  {#if passages}
    {#if passages.length === 0}<p class="muted">{t("olib.none")}</p>{/if}
    <ul class="passages">
      {#each passages as passage, index (index)}<li><strong>{passage.title}</strong> <span class="muted">{passage.source}{passage.tier ? " · " + t(("docs.tier." + passage.tier) as MessageKey) : ""}</span><p>{passage.extract}</p></li>{/each}
    </ul>
  {/if}

  {#if meaning}
    <h3>{t("meaning.title")}</h3>
    <p class="muted">{t("meaning.help", meaning.model)}</p>
    {#if meaning.installed}
      <p>{t("meaning.installed")}{meaning.active ? "" : " " + t("meaning.off")}</p>
    {:else if meaning.installation.state === "running"}
      {@const share = percent(meaning.installation.done_bytes, meaning.installation.total_bytes)}
      <progress max="100" value={share ?? undefined} aria-label={meaning.model}></progress>
      <p class="muted" role="status">{t("meaning.installing")}{meaning.installation.total_bytes ? " " + formatBytes(meaning.installation.done_bytes, lang) + " / " + formatBytes(meaning.installation.total_bytes, lang) : ""}</p>
    {:else}
      {#if meaning.installation.error}<p class="problem">{meaning.installation.error}</p>{/if}
      {#if canConfigure}<div class="row"><button type="button" class="button" disabled={busy} onclick={install}>{t("meaning.install")}</button></div>{/if}
    {/if}
  {/if}
</section>

<style>
  .documents {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  h2,
  h3,
  p {
    margin: 0;
  }

  h2 {
    font-size: var(--text-lg);
  }

  h3 {
    margin-top: var(--space-3);
    font-size: var(--text-md, 1rem);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    overflow-wrap: anywhere;
  }

  .problem {
    color: var(--color-danger);
  }

  .warn {
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-warning-soft);
  }

  .row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .row input {
    flex: 1 1 14rem;
    min-width: 0;
  }

  .field {
    flex-basis: 100%;
    font-weight: 600;
  }

  ul {
    margin: 0;
    padding-left: var(--space-4);
  }

  .passages li {
    margin-bottom: var(--space-2);
    overflow-wrap: anywhere;
  }
</style>
