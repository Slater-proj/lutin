<script lang="ts">
  // What gives Lutin new abilities (#/extensions/<part>): the store of skills and connectors, the add-ons, the connectors plugged in.
  import { onMount } from "svelte";
  import Screen from "../components/Screen.svelte";
  import Sections from "../components/Sections.svelte";
  import Addons from "../components/Addons.svelte";
  import Connectors from "../components/Connectors.svelte";
  import Store from "../components/Store.svelte";
  import { pageOf } from "../lib/address";
  import { EXTENSIONS_GROUPS, flatten, type ExtensionsTab } from "../lib/menu_groups";
  import { t, type MessageKey } from "../lib/messages";

  const TABS: readonly ExtensionsTab[] = flatten(EXTENSIONS_GROUPS);
  let chosen = $state<ExtensionsTab | null>(pageOf(location.hash, TABS)); // null: the first one on a wide screen, the list on a phone
  const tab = $derived(chosen ?? TABS[0]);

  onMount(() => {
    const onHash = (): void => void (chosen = pageOf(location.hash, TABS));
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  });
</script>

<Screen name="extensions" title={t("nav.extensions")} intro={t("extensions.intro")}>
  <Sections ids={TABS} label={(id) => t(("agents.tab." + id) as MessageKey)} base="#/extensions" navLabel={t("agents.tabs")} backLabel={t("agents.back")} {chosen}>
    {#if tab === "store"}
      <Store />
    {:else if tab === "addons"}
      <Addons />
    {:else}
      <Connectors />
    {/if}
  </Sections>
</Screen>
