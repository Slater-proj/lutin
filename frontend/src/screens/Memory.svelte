<script lang="ts">
  // What Lutin keeps (#/memory): the two notes the model always has in front of it, what it remembers, and the documents it may read.
  // What it may look up, and the exports, stay in Settings › Web and memory.
  import Documents from "../components/Documents.svelte";
  import Memory from "../components/Memory.svelte";
  import Screen from "../components/Screen.svelte";
  import { t } from "../lib/messages";
</script>

<Screen name="memory-screen" title={t("nav.memory")} intro={t("memory.screen_intro")}>
  <div class="card"><Memory /></div>
  <div class="card"><Documents /></div>
  <p><a href="#/settings/knowledge">{t("memory.to_settings")}</a></p>
</Screen>

<style>
  .card {
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }
</style>
