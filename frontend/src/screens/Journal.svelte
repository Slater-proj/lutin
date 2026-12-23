<script lang="ts">
  // The Log (#/journal/<part>): every text that left this machine, and what each project lets leave (ADR 0048, S-3).
  import OutboundPermissions from "../components/OutboundPermissions.svelte";
  import OutboundSends from "../components/OutboundSends.svelte";
  import Screen from "../components/Screen.svelte";
  import Sections from "../components/Sections.svelte";
  import { JOURNAL_GROUPS } from "../lib/menu_groups";
  import { t, type MessageKey } from "../lib/messages";
  import { createPart } from "../lib/part.svelte";

  const part = createPart(JOURNAL_GROUPS);
</script>

<Screen name="journal-screen" title={t("nav.journal")} intro={t("journal.intro")}>
  <Sections ids={part.ids} label={(id) => t(("journal.tab." + id) as MessageKey)} base="#/journal" navLabel={t("agents.tabs")} backLabel={t("agents.back")} chosen={part.chosen}>
    {#if part.current === "sends"}
      <OutboundSends />
    {:else}
      <OutboundPermissions />
    {/if}
  </Sections>
</Screen>
