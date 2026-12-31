<script lang="ts">
  // One project: its name and folder, what one does with it (work in it, see its map), and its parts, each an address (lib/projects_page.ts). Everything
  // here is about this project only, whether it is the one in use or not; the Git part alone needs it to be.
  import { t, type MessageKey } from "../lib/messages";
  import { addressOf, PROJECT_TABS, type ProjectTab } from "../lib/projects_page";
  import { rights } from "../lib/rights.svelte";
  import type { Project, Projects } from "../lib/types";
  import type { IconName } from "./Icon.svelte";
  import Icon from "./Icon.svelte";
  import FileBrowser from "./FileBrowser.svelte";
  import ProjectConversations from "./ProjectConversations.svelte";
  import ProjectDecisions from "./ProjectDecisions.svelte";
  import ProjectFolder from "./ProjectFolder.svelte";
  import ProjectGit from "./ProjectGit.svelte";
  import ProjectOverview from "./ProjectOverview.svelte";
  import ProjectPermissions from "./ProjectPermissions.svelte";
  import ProjectSettings from "./ProjectSettings.svelte";
  import ProjectTools from "./ProjectTools.svelte";
  import ProjectTransfer from "./ProjectTransfer.svelte";
  import Tabs from "./Tabs.svelte";

  let { project, tab, current, canConfigure, busy, onuse, onchanged, onremoved }: {
    project: Project;
    tab: ProjectTab;
    /** This project is the one in use. */
    current: boolean;
    canConfigure: boolean;
    busy: boolean;
    onuse: () => void;
    onchanged: (view: Projects) => void;
    onremoved: (view: Projects) => void;
  } = $props();

  const ICONS: Record<ProjectTab, IconName> = { overview: "overview", conversations: "chat", files: "file", instructions: "book", decisions: "decision", tools: "skill", permissions: "shield", git: "git", folder: "projects" };
  // its settings are in the store once the data update is accepted (M-4): before, those parts would have nothing to show
  const ready = $derived(project.instructions !== null);
  const tabs = $derived(
    PROJECT_TABS.filter((id) => ready || (id !== "instructions" && id !== "tools")).map((id) => ({ id, label: t(("ptab." + id) as MessageKey), href: addressOf(project.id, id), icon: ICONS[id] })),
  );
</script>

<article class="project" aria-labelledby="project-title">
  <header>
    <div class="who">
      <h2 id="project-title" tabindex="-1">{project.name}{#if current}{" "}<span class="badge">{t("projects.current")}</span>{/if}</h2>
      <p class="path">{project.path}</p>
      {#if !project.usable}<p class="warn" role="alert">{project.problem}</p>{/if}
    </div>
    <div class="actions">
      {#if current}
        <a class="button primary" href="#/chat"><Icon name="chat" size={18} />{t("projects.work")}</a>
      {:else}
        <button type="button" class="button primary" disabled={busy || !project.usable} onclick={onuse}>{t("projects.use")}</button>
      {/if}
      <a class="button" href={"#/map/" + encodeURIComponent(project.id)}><Icon name="map" size={18} />{t("projects.map")}</a>
    </div>
  </header>

  <Tabs {tabs} current={tab} label={t("projects.parts", project.name)} />

  <div class="part">
    {#if tab === "overview" || (!ready && (tab === "instructions" || tab === "tools"))}
      <ProjectOverview {project} {canConfigure} />
    {:else if tab === "conversations"}
      {#key project.id}<ProjectConversations project={project.id} {current} {onuse} />{/key}
    {:else if tab === "files"}
      {#key project.id}<FileBrowser project={project.id} canChange={!rights.readOnly} />{/key}
    {:else if tab === "instructions"}
      <ProjectSettings {project} {canConfigure} {onchanged} />
    {:else if tab === "decisions"}
      <ProjectDecisions id={project.id} name={project.name} />
    {:else if tab === "tools"}
      <ProjectTools id={project.id} {canConfigure} />
    {:else if tab === "permissions"}
      <ProjectPermissions id={project.id} name={project.name} {canConfigure} />
    {:else if tab === "git"}
      <!-- the Git routes read the folder in use: another project is another repository -->
      {#if current}<ProjectGit {canConfigure} />{:else}<p class="empty">{t("projects.git_elsewhere")}</p>{/if}
    {:else}
      <ProjectFolder {project} {canConfigure} {onchanged} {onremoved} />
      {#if ready}<ProjectTransfer id={project.id} name={project.name} {canConfigure} {onchanged} />{/if}
    {/if}
  </div>
</article>

<style>
  .project,
  .part {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
    min-width: 0;
  }

  header {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-start;
    justify-content: space-between;
    gap: var(--space-3);
  }

  .who {
    flex: 1 1 18rem;
    min-width: 0;
  }

  h2 {
    margin: 0;
    font-size: var(--text-lg);
    line-height: var(--line-tight);
    overflow-wrap: anywhere;
  }

  h2:focus {
    outline: none; /* a place to bring the reader to, not a control */
  }

  .badge {
    display: inline-block;
    padding: 0 var(--space-2);
    border-radius: var(--radius-pill);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    font-size: var(--text-xs);
    font-weight: var(--weight-strong);
    line-height: var(--line);
    vertical-align: middle;
  }

  .path {
    margin: var(--space-1) 0 0;
    overflow-wrap: anywhere;
    color: var(--color-text-muted);
    font-family: var(--font-mono);
    font-size: var(--text-sm);
  }

  .warn {
    margin: var(--space-1) 0 0;
    color: var(--color-danger);
    font-size: var(--text-sm);
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  .actions .button {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
  }
</style>
