<script lang="ts">
  // The store: where a person gives their model new abilities, the skills (instructions it follows) and the connectors (tools it can use). Two ways to browse, named in the address
  // (#/extensions/store for the skills, #/extensions/store/connectors for the connectors) so that a link from another page lands on the right one. Nothing here installs without the review of
  // each side: SkillReview for a skill, the values and the trial of the connector for a connector.
  import { onMount } from "svelte";
  import { t } from "../lib/messages";
  import { storeModeOf, type StoreMode } from "../lib/store";
  import ConnectorCatalog from "./ConnectorCatalog.svelte";
  import SkillStore from "./SkillStore.svelte";

  let mode = $state<StoreMode>(storeModeOf(location.hash));

  onMount(() => {
    const onHash = (): void => void (mode = storeModeOf(location.hash));
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  });
</script>

<section class="store" aria-labelledby="store-title">
  <header>
    <h2 id="store-title">{t("store.title")}</h2>
    <p class="muted">{t("store.intro")}</p>
  </header>

  <nav class="modes" aria-label={t("store.modes")}>
    <a class="mode" href="#/extensions/store" aria-current={mode === "skills" ? "page" : undefined}>
      <strong>{t("store.mode.skills")}</strong>
      <span class="muted">{t("store.mode.skills_help")}</span>
    </a>
    <a class="mode" href="#/extensions/store/connectors" aria-current={mode === "connectors" ? "page" : undefined}>
      <strong>{t("store.mode.connectors")}</strong>
      <span class="muted">{t("store.mode.connectors_help")}</span>
    </a>
  </nav>

  {#if mode === "skills"}
    <SkillStore />
  {:else}
    <ConnectorCatalog />
  {/if}
</section>

<style>
  .store {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
  }

  h2,
  p {
    margin: 0;
  }

  h2 {
    font-size: var(--text-lg);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .modes {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 15rem), 1fr));
    gap: var(--space-3);
  }

  .mode {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    min-height: var(--target);
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    color: var(--color-text);
    text-decoration: none;
  }

  .mode:hover {
    background: var(--color-surface-raised);
  }

  .mode[aria-current="page"] {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
  }

  .mode[aria-current="page"] strong {
    color: var(--color-accent-text);
  }
</style>
