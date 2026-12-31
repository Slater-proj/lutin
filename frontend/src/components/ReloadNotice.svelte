<script lang="ts">
  // What only loading the page again can put right: the sentence that says why, and the button.
  import { t } from "../lib/messages";

  let { message }: { message: string } = $props();
</script>

<div class="reload-notice" role="alert">
  <p>{message}</p>
  <button type="button" class="button primary" onclick={() => location.reload()}>{t("page.reload")}</button>
</div>

<style>
  .reload-notice {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-3);
    margin: var(--space-3);
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-warning-soft);
  }

  p {
    flex: 1 1 18rem;
    margin: 0;
  }
</style>
