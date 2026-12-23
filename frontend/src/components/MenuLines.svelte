<script lang="ts">
  // The lines of a menu, drawn once for the menu of a button (Menu.svelte) and the one opened on an element (MenuAt.svelte).
  import { DropdownMenu } from "bits-ui";
  import Icon from "./Icon.svelte";
  import type { MenuLine } from "./Menu.svelte";

  type Action = Extract<MenuLine, { label: string }>;
  let { lines, onchoose }: {
    lines: readonly MenuLine[];
    /** What to do with the line chosen; by default its action, then its address. */
    onchoose?: (line: Action) => void;
  } = $props();

  function choose(line: Action): void {
    if (onchoose) return onchoose(line);
    line.onselect?.();
    if (line.href) location.hash = line.href;
  }
</script>

{#each lines as line, index (index)}
  {#if "heading" in line}
    <p class="menu-heading">{line.heading}</p>
  {:else if "separator" in line}
    <DropdownMenu.Separator class="menu-separator" />
  {:else}
    <DropdownMenu.Item class={"menu-line" + (line.danger ? " danger" : "")} disabled={line.disabled} aria-current={line.checked ? "true" : undefined}
      onSelect={() => choose(line)}>
      <span class="menu-icon">{#if line.checked}<Icon name="check" size={16} />{:else if line.icon}<Icon name={line.icon} size={16} />{/if}</span>
      <span class="menu-label">{line.label}{#if line.hint}<small>{line.hint}</small>{/if}</span>
    </DropdownMenu.Item>
  {/if}
{/each}

<style>
  :global(.menu-heading) {
    margin: 0;
    padding: var(--space-2) var(--space-3) var(--space-1);
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    font-weight: var(--weight-strong);
  }

  :global(.menu-separator) {
    height: 1px;
    margin: var(--space-1) var(--space-2);
    background: var(--color-border);
  }

  :global(.menu-line) {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target);
    padding: var(--space-1) var(--space-3);
    border-radius: var(--radius-md);
    outline: none;
    cursor: pointer;
  }

  :global(.menu-line[data-highlighted]) {
    background: var(--color-surface-raised);
  }

  :global(.menu-line[data-disabled]) {
    color: var(--color-text-muted);
    cursor: default;
  }

  :global(.menu-line.danger) {
    color: var(--color-danger);
  }

  :global(.menu-line[aria-current="true"]) {
    font-weight: var(--weight-strong);
  }

  :global(.menu-icon) {
    display: inline-flex;
    flex: none;
    width: 1rem;
    color: var(--color-text-muted);
  }

  :global(.menu-line[aria-current="true"] .menu-icon) {
    color: var(--color-accent-text);
  }

  :global(.menu-label) {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  :global(.menu-label small) {
    display: block;
    overflow: hidden;
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    font-weight: var(--weight-normal);
    text-overflow: ellipsis;
    white-space: nowrap;
  }
</style>
