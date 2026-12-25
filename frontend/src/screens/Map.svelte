<script lang="ts">
  // The map of a project (#/map, #/map/<project>): its conversations by topic, with where each summary comes from. Without a project in the address, the
  // current one; the choice at the top changes the map looked at, never the project in use.
  import { onMount } from "svelte";
  import MapEmpty from "../components/MapEmpty.svelte";
  import ProjectMap from "../components/ProjectMap.svelte";
  import Screen from "../components/Screen.svelte";
  import { api, ApiError } from "../lib/api";
  import { t } from "../lib/messages";
  import { loadRights, may } from "../lib/rights.svelte";
  import type { Projects } from "../lib/types";

  let data = $state<Projects | null>(null);
  let problem = $state("");
  let asked = $state("");
  const shown = $derived(data ? (data.projects.find((project) => project.id === (asked || data!.current)) ?? null) : null);

  async function load(): Promise<void> {
    try {
      problem = "";
      data = await api<Projects>("GET", "/projects");
    } catch (cause) {
      problem = cause instanceof ApiError && cause.message ? cause.message : t("error.unreachable");
    }
  }

  onMount(() => {
    const read = (): void => {
      const [area, id = ""] = location.hash.replace(/^#\/?/, "").split("/");
      if (area !== "map") return;
      try {
        asked = decodeURIComponent(id);
      } catch {
        asked = ""; // an address cut short: the current project
      }
    };
    const onProjects = (): void => void load();
    read();
    addEventListener("hashchange", read);
    addEventListener("lutin-projects", onProjects);
    void load();
    void loadRights();
    return () => {
      removeEventListener("hashchange", read);
      removeEventListener("lutin-projects", onProjects);
    };
  });
</script>

{#snippet choice()}
  {#if data && data.projects.length > 1}
    <label class="of">{t("map.of")}
      <select value={shown?.id ?? ""} onchange={(event) => (location.hash = "#/map/" + encodeURIComponent(event.currentTarget.value))}>
        {#each data.projects as project (project.id)}<option value={project.id}>{project.name}</option>{/each}
      </select>
    </label>
  {/if}
{/snippet}

<Screen name="map-screen" title={t("nav.map")} intro={t("projectmap.intro")} aside={choice}>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if shown}
    {#key shown.id}<ProjectMap id={shown.id} name={shown.name} canConfigure={may()} />{/key}
  {:else if data && !data.projects.length}
    <MapEmpty map={null} canConfigure={may()} />
  {:else if data}
    <p class="empty">{t("map.unknown")} <a href="#/projects">{t("nav.projects")}</a></p>
  {:else if !problem}
    <p class="loading" role="status">{t("projects.loading")}</p>
  {/if}
</Screen>

<style>
  .of {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .loading {
    color: var(--color-text-muted);
  }

  .problem {
    padding: var(--space-3);
    border: 1px solid var(--color-danger);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }
</style>
