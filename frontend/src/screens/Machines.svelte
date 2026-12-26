<script lang="ts">
  // The machines (#/machines/<part>): this one (its health, its limits), the others (those whose engine this Lutin may use, and what it lends), and who
  // may reach it (the devices, the API).
  import Access from "../components/Access.svelte";
  import ApiCentre from "../components/ApiCentre.svelte";
  import Box from "../components/Box.svelte";
  import Devices from "../components/Devices.svelte";
  import Health from "../components/Health.svelte";
  import LendMachine from "../components/LendMachine.svelte";
  import Machines from "../components/Machines.svelte";
  import MachineTuning from "../components/MachineTuning.svelte";
  import Screen from "../components/Screen.svelte";
  import Sections from "../components/Sections.svelte";
  import SettingGroup from "../components/SettingGroup.svelte";
  import { MACHINES_GROUPS } from "../lib/menu_groups";
  import { t, type MessageKey } from "../lib/messages";
  import { createPart } from "../lib/part.svelte";

  let { onchanged }: { onchanged: () => void } = $props();
  const part = createPart(MACHINES_GROUPS);
</script>

<Screen name="machines-screen" title={t("nav.machines")} intro={t("machines.screen_intro")}>
  <Sections ids={part.ids} groups={MACHINES_GROUPS} groupLabel={(id) => t(("machines.group." + id) as MessageKey)} label={(id) => t(("machines.tab." + id) as MessageKey)} base="#/machines" navLabel={t("agents.tabs")} backLabel={t("agents.back")} chosen={part.chosen}>
    {#if part.current === "health"}
      <Box><Health /></Box>
    {:else if part.current === "limits"}
      <SettingGroup group="machine" />
      <Box><MachineTuning /></Box>
    {:else if part.current === "paired"}
      <Machines {onchanged} />
    {:else if part.current === "lending"}
      <Box><LendMachine /></Box>
    {:else if part.current === "devices"}
      <Box><Access /></Box>
      <Box><Devices /></Box>
    {:else}
      <Box><ApiCentre /></Box>
    {/if}
  </Sections>
</Screen>
