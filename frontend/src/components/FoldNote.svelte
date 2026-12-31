<script lang="ts">
  // « Reduce » / « Show »: a card over the field that asks something is not closed by mistake, it is folded to its title.
  import { t } from "../lib/messages";
  import Icon from "./Icon.svelte";

  let { open = $bindable(), controls }: { open: boolean; controls: string } = $props();
</script>

<button type="button" class="fold" aria-expanded={open} aria-controls={controls} onclick={() => (open = !open)}>{t(open ? "dock.reduce" : "dock.show")}<Icon name={open ? "chevron" : "chevron_up"} size={16} /></button>

<style>
  .fold {
    display: inline-flex;
    flex: none;
    align-items: center;
    gap: var(--space-1);
    min-height: 2rem;
    padding: 0 var(--space-2);
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--color-text-muted);
    font: inherit;
    font-size: var(--text-sm);
    cursor: pointer;
  }

  .fold:hover {
    background: var(--color-surface-raised);
    color: var(--color-text);
  }
</style>
