<script lang="ts">
  // A call to the store, shown at the top of the pages where a person manages what they have already: the store is where new skills and connectors are found.
  import { t } from "../lib/messages";
  import type { StoreMode } from "../lib/store";

  let { mode }: { mode: StoreMode } = $props();
</script>

<aside class="banner">
  <p>{t(mode === "skills" ? "store.banner_skills" : "store.banner_connectors")}</p>
  <a class="button primary" href={mode === "skills" ? "#/extensions/store" : "#/extensions/store/connectors"}>{t("store.open")}</a>
</aside>

<style>
  .banner {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3);
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--color-accent);
    border-radius: var(--radius-lg);
    background: var(--color-accent-soft);
  }

  p {
    flex: 1 1 14rem;
    margin: 0;
    color: var(--color-accent-text);
    font-weight: 600;
  }
</style>
