<script lang="ts">
  // What Lutin keeps (#/memory/<part>): what it remembers, what it learned and waits for a yes, what it always reads, the documents it draws from, the
  // upkeep of all that, and what it learns to do.
  import { onMount } from "svelte";
  import Box from "../components/Box.svelte";
  import Documents from "../components/Documents.svelte";
  import LearningCentre from "../components/LearningCentre.svelte";
  import Memory from "../components/Memory.svelte";
  import MemoryDoctor from "../components/MemoryDoctor.svelte";
  import MemoryList from "../components/MemoryList.svelte";
  import MemoryTransfer from "../components/MemoryTransfer.svelte";
  import MessageSearch from "../components/MessageSearch.svelte";
  import Proposals from "../components/Proposals.svelte";
  import Screen from "../components/Screen.svelte";
  import Sections from "../components/Sections.svelte";
  import SettingGroup from "../components/SettingGroup.svelte";
  import TrajectoryExports from "../components/TrajectoryExports.svelte";
  import { api } from "../lib/api";
  import { MEMORY_GROUPS } from "../lib/menu_groups";
  import { t, type MessageKey } from "../lib/messages";
  import { createPart } from "../lib/part.svelte";

  const part = createPart(MEMORY_GROUPS);
  let waiting = $state(0);

  /** How many notes wait for a yes: said in the menu, so that nobody has to open the part to know. */
  async function count(): Promise<void> {
    waiting = await api<{ waiting: number }>("GET", "/proposals?kind=fact,preference,decision,lesson").then((answer) => answer.waiting, () => 0);
  }

  onMount(() => void count());
</script>

<Screen name="memory-screen" title={t("nav.memory")} intro={t("memory.screen_intro")}>
  <Sections ids={part.ids} label={(id) => t(("memory.tab." + id) as MessageKey)} base="#/memory" navLabel={t("agents.tabs")} backLabel={t("agents.back")} chosen={part.chosen} counts={{ waiting }}>
    {#if part.current === "memories"}
      <MemoryList />
    {:else if part.current === "waiting"}
      <Proposals changed={count} />
    {:else if part.current === "context"}
      <Box><Memory /></Box>
    {:else if part.current === "documents"}
      <Box><Documents /></Box>
      <Box><MessageSearch /></Box>
      <SettingGroup group="knowledge" />
    {:else if part.current === "checkup"}
      <Box><MemoryDoctor /></Box>
      <Box><MemoryTransfer /></Box>
    {:else}
      <Box><LearningCentre /></Box>
      <SettingGroup group="learning" />
      <Box><TrajectoryExports /></Box>
    {/if}
  </Sections>
</Screen>
