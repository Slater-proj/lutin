<script lang="ts">
  // The one sentence a screen shows above buttons this session may not use: they stay visible, disabled, so the person sees what exists
  // and learns where it is done. Nothing is shown while the rights are not read yet.
  import { onMount } from "svelte";
  import { t } from "../lib/messages";
  import { loadRights, rights } from "../lib/rights.svelte";

  let { need = "configure" }: { need?: "configure" | "here" } = $props();

  const missing = $derived(rights.known && (need === "here" ? !rights.here : !rights.configure));

  onMount(() => void loadRights());
</script>

{#if missing}
  <p class="muted rights-note">{rights.readOnly ? t("settings.read_only") : rights.docker ? t(need === "here" ? "rights.here_docker" : "rights.configure_docker") : need === "here" ? t("rights.here_only") : t("rights.configure_only")}</p>
{/if}
