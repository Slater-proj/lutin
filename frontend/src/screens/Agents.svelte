<script lang="ts">
  // The Agents screen: the work given to Lutin, in parts kept in the address (#/agents/<part>): an overview of what is at work now (the task centre,
  // UI-001), the goals, the missions, the team and the background work. What starts by itself is in Automations, what extends Lutin in Extensions.
  import { onMount } from "svelte";
  import Screen from "../components/Screen.svelte";
  import Sections from "../components/Sections.svelte";
  import BackgroundJobs from "../components/BackgroundJobs.svelte";
  import Goals from "../components/Goals.svelte";
  import Missions from "../components/Missions.svelte";
  import Recipes from "../components/Recipes.svelte";
  import TaskCentre from "../components/TaskCentre.svelte";
  import Team from "../components/Team.svelte";
  import { pageOf } from "../lib/address";
  import { AGENTS_GROUPS, flatten, type AgentsTab } from "../lib/menu_groups";
  import { t, type MessageKey } from "../lib/messages";

  const TABS: readonly AgentsTab[] = flatten(AGENTS_GROUPS);
  let chosen = $state<AgentsTab | null>(pageOf(location.hash, TABS)); // null: the first one on a wide screen, the list on a phone
  const tab = $derived(chosen ?? TABS[0]);

  onMount(() => {
    const onHash = (): void => void (chosen = pageOf(location.hash, TABS));
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  });
</script>

<Screen name="agents" title={t("nav.agents")} intro={t("agents.intro")}>
  <Sections ids={TABS} groups={AGENTS_GROUPS} groupLabel={(id) => t(("agents.group." + id) as MessageKey)} label={(id) => t(("agents.tab." + id) as MessageKey)} base="#/agents" navLabel={t("agents.tabs")} backLabel={t("agents.back")} {chosen}>
    {#if tab === "overview"}
      <TaskCentre />
    {:else if tab === "goals"}
      <Goals />
    {:else if tab === "missions"}
      <Missions />
      <Recipes />
    {:else if tab === "team"}
      <Team />
    {:else}
      <BackgroundJobs />
    {/if}
  </Sections>
</Screen>
