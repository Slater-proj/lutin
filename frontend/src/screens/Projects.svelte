<script lang="ts">
  // The Projects screen (#/projects, lib/projects_page.ts): the projects on the left, one of them on the right with its parts. On a phone, the list alone,
  // then the project alone with a way back. Choosing a project here shows it; « Use this project » makes it the one Lutin works in. Adding or removing one
  // is for the person at this machine (the server refuses it to a paired device and says so). Removing a project from the list deletes nothing in its folder.
  import Splitter from "../components/Splitter.svelte";
  import { widthCss } from "../lib/layout.svelte";
  import { onMount, tick } from "svelte";
  import Icon from "../components/Icon.svelte";
  import ProjectAdd from "../components/ProjectAdd.svelte";
  import ProjectGit from "../components/ProjectGit.svelte";
  import ProjectPage from "../components/ProjectPage.svelte";
  import RightsNote from "../components/RightsNote.svelte";
  import Screen from "../components/Screen.svelte";
  import { api, ApiError } from "../lib/api";
  import { t } from "../lib/messages";
  import { addressOf, placeOf, type ProjectTab } from "../lib/projects_page";
  import { loadRights, may } from "../lib/rights.svelte";
  import { settle } from "../lib/settle";
  import type { Project, Projects } from "../lib/types";

  let data = $state<Projects | null>(null);
  let problem = $state("");
  let busy = $state(false);
  let place = $state(placeOf(location.hash));

  const adding = $derived(place.part === "add" || data?.projects.length === 0);
  const shown = $derived(data?.projects.find((project) => project.id === (place.id || data!.current)) ?? null);
  const tab = $derived<ProjectTab>(place.part && place.part !== "add" ? place.part : "overview");
  const canConfigure = $derived(may());

  function explain(cause: unknown): string {
    if (!(cause instanceof ApiError)) return t("error.generic", String(cause));
    if (cause.code === "configurator") return t("projects.not_here");
    return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
  }

  async function act(action: () => Promise<Projects>): Promise<void> {
    if (busy) return;
    busy = true;
    try {
      problem = "";
      data = await action();
    } catch (cause) {
      problem = explain(cause);
    }
    busy = false;
  }

  const load = (): Promise<void> => act(() => api<Projects>("GET", "/projects"));

  const use = (project: Project): Promise<void> => act(async () => {
    const answer = await api<Projects>("POST", `/projects/${encodeURIComponent(project.id)}/select`, {});
    dispatchEvent(new Event("lutin-project-chosen"));
    return answer;
  });

  function removed(view: Projects): void {
    data = view;
    location.hash = "#/projects";
    dispatchEvent(new Event("lutin-project-chosen")); // the bar at the top names the project in use: it may have been this one
  }

  function added(view: Projects, id: string): void {
    data = view;
    location.hash = addressOf(id);
  }

  onMount(() => {
    const onHash = (): void => {
      const before = place;
      place = placeOf(location.hash);
      // another project, or the way back from the list of a phone: the reader is brought to what changed; a tab keeps its focus
      if (place.id !== before.id || (before.part === null) !== (place.part === null)) void tick().then(() => document.getElementById("project-title")?.focus({ preventScroll: true }));
    };
    const onProjects = (): void => void (busy || load()); // the project chosen in the bar at the top
    addEventListener("hashchange", onHash);
    addEventListener("lutin-projects", onProjects);
    void load();
    void loadRights();
    return () => {
      removeEventListener("hashchange", onHash);
      removeEventListener("lutin-projects", onProjects);
    };
  });
</script>

<Screen name="projects" title={t("projects.title")} intro={t("projects.intro")}>
  <RightsNote />
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if data}
    <div class="layout" class:opened={place.part !== null} style:--projects-list={widthCss("projects", "17rem")}>
      <div class="side">
        <nav aria-label={t("projects.list")}>
          {#if data.projects.length}<ul class="list">
            {#each data.projects as project (project.id)}
              <li class="card" class:current={project.id === data.current}>
                <a href={addressOf(project.id)} aria-current={!adding && project.id === shown?.id ? "page" : undefined}>
                  <span class="mark"><Icon name="projects" size={18} /></span>
                  <strong>{project.name}</strong>
                  <span class="about">{project.conversations === 1 ? t("projects.conversation_one") : t("projects.conversations", project.conversations)}{#if project.id === data.current}{" · "}<span class="in-use">{t("projects.current")}</span>{/if}{#if !project.usable}{" · "}<span class="warn">{t("projects.unusable")}</span>{/if}</span>
                </a>
              </li>
            {/each}
          </ul>{/if}
          <a class="button add-one" href="#/projects/add" aria-current={place.part === "add" ? "page" : undefined}><Icon name="plus" size={18} />{t("projects.add_or_import")}</a>
        </nav>
        <section class="shared" aria-labelledby="projects-shared">
          <h2 id="projects-shared">{t("projects.shared")}</h2>
          <p>{t("projects.shared_help")}</p>
          <ul>
            <li><a href="#/memory"><Icon name="memory" size={16} />{t("projects.shared_memory")}</a></li>
            <li><a href="#/extensions/connectors"><Icon name="extensions" size={16} />{t("projects.shared_connectors")}</a></li>
            <li><a href="#/settings/general"><Icon name="settings" size={16} />{t("projects.shared_settings")}</a></li>
          </ul>
        </section>
      </div>
      <div class="content" use:settle={(place.part ?? "") + "/" + (shown?.id ?? "")}>
        <Splitter panel="projects" edge="right" beside label={t("layout.projects")} />
        <a class="back" href="#/projects">← {t("projects.back")}</a>
        {#if place.part === "git" && data.projects.length === 0}
          <!-- no project in the list yet: Lutin still works in a folder, whose changes can be seen -->
          <ProjectGit {canConfigure} />
        {:else if adding}
          {#if data.projects.length === 0}<p class="empty">{t("projects.none")} <a href="#/projects/git">{t("projects.git_here")}</a></p>{/if}
          <h2 id="project-title" class="visually-hidden" tabindex="-1">{t("projects.add_or_import")}</h2>
          <ProjectAdd known={data.projects.map((project) => project.id)} {canConfigure} onadded={added} onchanged={(view) => (view ? (data = view) : void load())} />
        {:else if shown}
          {#key shown.id}
            <ProjectPage project={shown} {tab} current={shown.id === data.current} {canConfigure} {busy} onuse={() => void use(shown)} onchanged={(view) => (data = view)} onremoved={removed} />
          {/key}
        {:else}
          <p class="empty">{t("map.unknown")}</p>
        {/if}
      </div>
    </div>
  {:else if !problem}
    <p class="muted" role="status">{t("projects.loading")}</p>
  {/if}
</Screen>

<style>
  .layout {
    display: grid;
    grid-template-columns: var(--projects-list) minmax(0, 1fr);
    align-items: start;
    gap: var(--space-5);
  }

  .side,
  .side nav,
  .content {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    min-width: 0;
  }

  .side {
    gap: var(--space-5);
  }

  .content {
    position: relative; /* the edge one drags lies in the gap at its left */
  }

  .content > :global(.splitter) {
    left: calc(-0.5 * var(--space-5) - 0.375rem);
  }

  .list,
  .shared ul {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .card a {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    align-items: center;
    gap: 0 var(--space-3);
    padding: var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    color: var(--color-text);
    text-decoration: none;
  }

  .card a:hover {
    border-color: var(--color-border-strong);
  }

  .card a[aria-current] {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
  }

  .mark {
    display: inline-flex;
    grid-row: 1 / 3;
    color: var(--color-text-muted);
  }

  .card.current .mark {
    color: var(--color-accent-text);
  }

  .card strong {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .about {
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  .in-use {
    color: var(--color-accent-text);
    font-weight: var(--weight-strong);
  }

  .warn,
  .problem {
    color: var(--color-danger);
  }

  .problem,
  .shared p {
    margin: 0;
    font-size: var(--text-sm);
  }

  .add-one {
    gap: var(--space-2);
  }

  .shared {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .shared h2 {
    margin: 0;
    font-size: var(--text-sm);
  }

  .shared p,
  .muted {
    color: var(--color-text-muted);
  }

  .shared ul {
    gap: 0;
  }

  .shared a {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target);
    font-size: var(--text-sm);
    text-decoration: none;
  }

  .shared a:hover {
    text-decoration: underline;
  }

  .back {
    display: none;
  }

  @media (max-width: 720px) {
    .layout {
      grid-template-columns: minmax(0, 1fr);
    }

    .layout.opened .side,
    .layout:not(.opened) .content {
      display: none;
    }

    .back {
      display: flex;
      align-items: center;
      min-height: var(--target);
    }
  }
</style>
