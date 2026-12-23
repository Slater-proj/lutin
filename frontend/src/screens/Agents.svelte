<script lang="ts">
  // The Agents screen: the work given to Lutin, in parts kept in the address (#/agents/<part>): an overview of what is at work now (the task centre,
  // UI-001), the goals, the missions, the team and the background work. What starts by itself is in Automations, what extends Lutin in Extensions.
  import Screen from "../components/Screen.svelte";
  import Sections from "../components/Sections.svelte";
  import BackgroundJobs from "../components/BackgroundJobs.svelte";
  import Goals from "../components/Goals.svelte";
  import Missions from "../components/Missions.svelte";
  import Recipes from "../components/Recipes.svelte";
  import TaskCentre from "../components/TaskCentre.svelte";
  import Team from "../components/Team.svelte";
  import { AGENTS_GROUPS } from "../lib/menu_groups";
  import { t, type MessageKey } from "../lib/messages";
  import { createPart } from "../lib/part.svelte";

  const part = createPart(AGENTS_GROUPS);
</script>

<Screen name="agents" title={t("nav.agents")} intro={t("agents.intro")}>
  <Sections ids={part.ids} groups={AGENTS_GROUPS} groupLabel={(id) => t(("agents.group." + id) as MessageKey)} label={(id) => t(("agents.tab." + id) as MessageKey)} base="#/agents" navLabel={t("agents.tabs")} backLabel={t("agents.back")} chosen={part.chosen}>
    {#if part.current === "overview"}
      <TaskCentre />
    {:else if part.current === "goals"}
      <Goals />
    {:else if part.current === "missions"}
      <Missions />
      <Recipes />
    {:else if part.current === "team"}
      <Team />
    {:else}
      <BackgroundJobs />
    {/if}
  </Sections>
</Screen>
