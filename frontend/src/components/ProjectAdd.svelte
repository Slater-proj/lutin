<script lang="ts">
  // Bring a project in: a folder of this machine, a project of Claude Code, another assistant's data, the conversations exported from ChatGPT or Claude.
  import { api, ApiError } from "../lib/api";
  import { t } from "../lib/messages";
  import type { Project, Projects } from "../lib/types";
  import ClaudeImport from "./ClaudeImport.svelte";
  import ConversationImport from "./ConversationImport.svelte";
  import Takeover from "./Takeover.svelte";

  let { known, canConfigure, onadded, onchanged }: {
    /** The ids already in the list: the new one is the one that is not there. */
    known: readonly string[];
    canConfigure: boolean;
    onadded: (view: Projects, id: string) => void;
    onchanged: (view: Projects | null) => void;
  } = $props();

  let path = $state("");
  let name = $state("");
  let busy = $state(false);
  let problem = $state("");

  // The folder browser: the sub-folders of one folder, to go down or up, so that nobody has to type a path. Without a path the server gives the starting points.
  type Listing = { path: string; parent: string | null; folders: { name: string; path: string }[]; truncated: boolean };
  let browsing = $state(false);
  let listing = $state<Listing | null>(null);
  let browseProblem = $state("");

  async function look(where: string): Promise<void> {
    try {
      browseProblem = "";
      listing = await api<Listing>("GET", "/projects/folders" + (where ? `?path=${encodeURIComponent(where)}` : ""));
    } catch (cause) {
      browseProblem = explain(cause);
    }
  }

  function toggleBrowser(): void {
    browsing = !browsing;
    if (browsing && !listing) void look(path.trim());
  }

  function useFolder(): void {
    if (!listing?.path) return;
    path = listing.path;
    browsing = false;
  }

  function explain(cause: unknown): string {
    if (!(cause instanceof ApiError)) return t("error.generic", String(cause));
    if (cause.code === "configurator") return t("projects.not_here");
    return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
  }

  async function add(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    if (!path.trim() || busy) return;
    busy = true;
    problem = "";
    try {
      const answer = await api<Projects>("POST", "/projects", { path: path.trim(), name: name.trim() });
      path = name = "";
      onadded(answer, answer.projects.find((project) => !known.includes(project.id))?.id ?? answer.current);
    } catch (cause) {
      problem = explain(cause);
    }
    busy = false;
  }
</script>

<div class="project-add">
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if canConfigure}
    <form class="add" onsubmit={add}>
      <h2>{t("projects.add_title")}</h2>
      <label for="project-path">{t("projects.path")}</label>
      <input id="project-path" type="text" bind:value={path} autocomplete="off" spellcheck="false" aria-describedby="project-path-help" />
      <p class="muted" id="project-path-help">{t("projects.path_help")}</p>
      <div class="actions"><button type="button" class="button" aria-expanded={browsing} aria-controls="folder-browser" onclick={toggleBrowser}>{browsing ? t("projects.browse_close") : t("projects.browse")}</button></div>
      {#if browsing}
        <div class="browser" id="folder-browser" role="group" aria-label={t("projects.browse")}>
          {#if browseProblem}<p class="problem" role="alert">{browseProblem}</p>{/if}
          {#if listing}
            <p class="path">{listing.path || t("projects.places")}</p>
            <div class="actions">
              {#if listing.parent !== null}<button type="button" class="button" onclick={() => look(listing?.parent ?? "")}>{t("projects.up")}</button>{/if}
              {#if listing.path}<button type="button" class="button primary" onclick={useFolder}>{t("projects.use_folder")}</button>{/if}
            </div>
            {#if listing.folders.length === 0}
              <p class="empty">{t("projects.no_subfolder")}</p>
            {:else}
              <ul class="folders">
                {#each listing.folders as folder (folder.path)}
                  <li><button type="button" class="button folder" onclick={() => look(folder.path)}>{folder.name}</button></li>
                {/each}
              </ul>
              {#if listing.truncated}<p class="muted">{t("projects.truncated")}</p>{/if}
            {/if}
          {:else if !browseProblem}
            <p class="muted">{t("projects.loading")}</p>
          {/if}
        </div>
      {/if}
      <label for="project-name">{t("projects.name")}</label>
      <input id="project-name" type="text" bind:value={name} autocomplete="off" />
      <div class="actions"><button type="submit" class="button primary" disabled={busy || !path.trim()}>{t("projects.add")}</button></div>
    </form>
    <ClaudeImport onimported={(answer) => onchanged({ projects: answer.projects as Project[], current: answer.current })} />
  {:else}
    <p class="empty">{t("projects.not_here")}</p>
  {/if}
  <ConversationImport />
  {#if canConfigure}
    <section class="add" aria-labelledby="takeover-title">
      <h2 id="takeover-title">{t("takeover.title")}</h2>
      <p class="muted">{t("takeover.intro")}</p>
      <Takeover ondone={() => onchanged(null)} />
    </section>
  {/if}
</div>

<style>
  .project-add {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
  }

  h2 {
    margin: 0;
    font-size: var(--text-lg);
  }

  p {
    margin: 0;
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .path {
    overflow-wrap: anywhere;
    color: var(--color-text-muted);
    font-family: var(--font-mono);
    font-size: var(--text-sm);
  }

  .problem {
    color: var(--color-danger);
    font-size: var(--text-sm);
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .add {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  label {
    font-weight: 600;
  }

  input {
    min-height: var(--target);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    color: var(--color-text);
    font: inherit;
  }

  .browser {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-bg);
  }

  .folders {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    max-height: 16rem;
    margin: 0;
    padding: 0;
    position: relative; /* the texts hidden for the eyes inside are placed here and scroll with it, never by <main> (which would scroll too) */
    overflow-y: auto;
    list-style: none;
  }

  .folder {
    width: 100%;
    justify-content: flex-start;
    overflow-wrap: anywhere;
    text-align: left;
  }
</style>
