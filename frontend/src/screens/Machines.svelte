<script lang="ts">
  // The machines whose engine this Lutin may use (#/machines), and the way to its own: its health and what it lends stay in Settings.
  import Machines from "../components/Machines.svelte";
  import Screen from "../components/Screen.svelte";
  import { t } from "../lib/messages";

  let { onchanged }: { onchanged: () => void } = $props();
</script>

<Screen name="machines-screen" title={t("nav.machines")} intro={t("machines.screen_intro")}>
  <p class="links">
    <a class="button" href="#/settings/health">{t("settings.s.health")}</a>
    <a class="button" href="#/settings/machine">{t("settings.s.machine")}</a>
  </p>
  <Machines {onchanged} />
</Screen>

<style>
  .links {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }
</style>
