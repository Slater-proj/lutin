<script lang="ts">
  // A block of a screen: a surface with a border around what goes together.
  import type { Snippet } from "svelte";
  let { children }: { children: Snippet } = $props();
</script>

<div class="box">{@render children()}</div>

<style>
  .box {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    min-width: 0;
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }
</style>
