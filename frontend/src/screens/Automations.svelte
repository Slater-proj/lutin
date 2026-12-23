<script lang="ts">
  // What starts by itself (#/automations/<part>): everything seen together (UI-007), then the scheduled tasks.
  import { onMount } from "svelte";
  import Screen from "../components/Screen.svelte";
  import Sections from "../components/Sections.svelte";
  import AutomationCentre from "../components/AutomationCentre.svelte";
  import ScheduledTasks from "../components/ScheduledTasks.svelte";
  import { pageOf } from "../lib/address";
  import { AUTOMATIONS_GROUPS, flatten, type AutomationsTab } from "../lib/menu_groups";
  import { t, type MessageKey } from "../lib/messages";

  const TABS: readonly AutomationsTab[] = flatten(AUTOMATIONS_GROUPS);
  let chosen = $state<AutomationsTab | null>(pageOf(location.hash, TABS)); // null: the first one on a wide screen, the list on a phone
  const tab = $derived(chosen ?? TABS[0]);

  onMount(() => {
    const onHash = (): void => void (chosen = pageOf(location.hash, TABS));
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  });
</script>

<Screen name="automations" title={t("nav.automations")} intro={t("automations.intro")}>
  <Sections ids={TABS} label={(id) => t(("agents.tab." + id) as MessageKey)} base="#/automations" navLabel={t("agents.tabs")} backLabel={t("agents.back")} {chosen}>
    {#if tab === "automation"}
      <AutomationCentre />
    {:else}
      <ScheduledTasks />
    {/if}
  </Sections>
</Screen>
