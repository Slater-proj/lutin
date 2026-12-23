<script lang="ts">
  // What starts by itself (#/automations/<part>): everything seen together (UI-007), then the scheduled tasks.
  import Screen from "../components/Screen.svelte";
  import Sections from "../components/Sections.svelte";
  import AutomationCentre from "../components/AutomationCentre.svelte";
  import ScheduledTasks from "../components/ScheduledTasks.svelte";
  import { AUTOMATIONS_GROUPS } from "../lib/menu_groups";
  import { t, type MessageKey } from "../lib/messages";
  import { createPart } from "../lib/part.svelte";

  const part = createPart(AUTOMATIONS_GROUPS);
</script>

<Screen name="automations" title={t("nav.automations")} intro={t("automations.intro")}>
  <Sections ids={part.ids} label={(id) => t(("agents.tab." + id) as MessageKey)} base="#/automations" navLabel={t("agents.tabs")} backLabel={t("agents.back")} chosen={part.chosen}>
    {#if part.current === "automation"}
      <AutomationCentre />
    {:else}
      <ScheduledTasks />
    {/if}
  </Sections>
</Screen>
