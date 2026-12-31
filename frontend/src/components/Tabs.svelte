<script lang="ts">
  // The parts of one thing (a project), each an address: links in a row, the one shown marked. On a narrow screen the row scrolls by itself and brings
  // the current one into view. Links, not the « tab » pattern: the back button and a link to one part work.
  import Icon, { type IconName } from "./Icon.svelte";

  type Tab = { id: string; label: string; href: string; icon?: IconName };
  let { tabs, current, label }: { tabs: readonly Tab[]; current: string; label: string } = $props();

  let row = $state<HTMLElement | null>(null);
  $effect(() => {
    const shown = row?.querySelector<HTMLElement>(`[data-tab="${current}"]`);
    if (row && shown) row.scrollLeft = shown.offsetLeft - (row.clientWidth - shown.offsetWidth) / 2;
  });
</script>

<nav class="tabs" aria-label={label} bind:this={row}>
  {#each tabs as tab (tab.id)}
    <a href={tab.href} data-tab={tab.id} aria-current={tab.id === current ? "page" : undefined}>{#if tab.icon}<Icon name={tab.icon} size={16} />{/if}{tab.label}</a>
  {/each}
</nav>

<style>
  .tabs {
    position: relative; /* what the scroll of the row is measured from */
    display: flex;
    gap: var(--space-1);
    overflow-x: auto;
    border-bottom: 1px solid var(--color-border);
    scrollbar-width: none;
  }

  a {
    display: inline-flex;
    flex: none;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target);
    padding: 0 var(--space-3);
    border-bottom: 2px solid transparent;
    border-radius: var(--radius-sm) var(--radius-sm) 0 0;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    font-weight: var(--weight-strong);
    text-decoration: none;
  }

  a:hover {
    background: var(--color-surface-raised);
    color: var(--color-text);
  }

  a[aria-current] {
    border-bottom-color: var(--color-accent);
    color: var(--color-accent-text);
  }

  a:focus-visible {
    outline-offset: -2px; /* the row cuts what goes beyond it */
  }
</style>
