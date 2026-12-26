<script lang="ts">
  // The Log (#/journal/<part>): what happened on this machine (3.0 C.5), every text that left this machine, and what each project lets leave, and what the online services cost (ADR 0048, ADR 0050).
  import OnlineBudget from "../components/OnlineBudget.svelte";
  import OutboundPermissions from "../components/OutboundPermissions.svelte";
  import OutboundSends from "../components/OutboundSends.svelte";
  import Screen from "../components/Screen.svelte";
  import Sections from "../components/Sections.svelte";
  import Timeline from "../components/Timeline.svelte";
  import { JOURNAL_GROUPS } from "../lib/menu_groups";
  import { t, type MessageKey } from "../lib/messages";
  import { createPart } from "../lib/part.svelte";

  const part = createPart(JOURNAL_GROUPS);
</script>

<Screen name="journal-screen" title={t("nav.journal")} intro={t("journal.intro")}>
  <Sections ids={part.ids} label={(id) => t(("journal.tab." + id) as MessageKey)} base="#/journal" navLabel={t("agents.tabs")} backLabel={t("agents.back")} chosen={part.chosen}>
    {#if part.current === "timeline"}
      <Timeline />
    {:else if part.current === "sends"}
      <OutboundSends />
    {:else if part.current === "budget"}
      <OnlineBudget />
    {:else}
      <OutboundPermissions />
    {/if}
  </Sections>
</Screen>
