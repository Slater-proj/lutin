<script lang="ts">
  // What gives Lutin new abilities (#/extensions/<part>): the store of skills and connectors, the skills
  // and the connectors in place, the add-ons, the saved prompts.
  import Screen from "../components/Screen.svelte";
  import Sections from "../components/Sections.svelte";
  import Addons from "../components/Addons.svelte";
  import { onMount } from "svelte";
  import Box from "../components/Box.svelte";
  import Connectors from "../components/Connectors.svelte";
  import SavedPrompts from "../components/SavedPrompts.svelte";
  import Skills from "../components/Skills.svelte";
  import Store from "../components/Store.svelte";
  import ThirdPartySkills from "../components/ThirdPartySkills.svelte";
  import { EXTENSIONS_GROUPS } from "../lib/menu_groups";
  import { t, type MessageKey } from "../lib/messages";
  import { createPart } from "../lib/part.svelte";

  const part = createPart(EXTENSIONS_GROUPS);

  // `#/extensions/skills/<place>`: a figure of the learning centre leads to its own heading, not only to the page
  const PLACES: Record<string, string> = { list: "skills-title", waiting: "proposals-skills-title", archive: "learning-title", others: "tps-title" };

  onMount(() => {
    const id = PLACES[location.hash.split("/")[3] ?? ""];
    if (!id) return;
    const land = (): boolean => {
      const target = document.getElementById(id);
      if (!target) return false;
      target.setAttribute("tabindex", "-1");
      target.scrollIntoView({ block: "start" });
      target.focus();
      return true;
    };
    if (land()) return;
    const watcher = new MutationObserver(() => void (land() && watcher.disconnect())); // some headings are drawn once their list is read
    watcher.observe(document.body, { childList: true, subtree: true });
    return () => watcher.disconnect();
  });
</script>

<Screen name="extensions" title={t("nav.extensions")} intro={t("extensions.intro")}>
  <Sections ids={part.ids} label={(id) => t(("agents.tab." + id) as MessageKey)} base="#/extensions" navLabel={t("agents.tabs")} backLabel={t("agents.back")} chosen={part.chosen}>
    {#if part.current === "store"}
      <Store />
    {:else if part.current === "skills"}
      <Box><Skills /></Box>
      <Box><ThirdPartySkills /></Box>
    {:else if part.current === "prompts"}
      <Box><SavedPrompts /></Box>
    {:else if part.current === "addons"}
      <Addons />
    {:else}
      <Connectors />
    {/if}
  </Sections>
</Screen>
