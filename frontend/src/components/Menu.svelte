<script lang="ts" module>
  import type { IconName } from "./Icon.svelte";

  /** One line of a menu. `href` makes it a link, `checked` the chosen one of a list. A line with only `heading` names what follows it. */
  export type MenuLine =
    | { heading: string }
    | { separator: true }
    | { label: string; icon?: IconName; hint?: string; href?: string; checked?: boolean; danger?: boolean; disabled?: boolean; onselect?: () => void };
</script>

<script lang="ts">
  // A menu opened by a button (bits-ui, ADR 0058: arrow keys, type to find, Escape, focus given back). The look is here, once, for every menu.
  import { DropdownMenu } from "bits-ui";
  import type { Snippet } from "svelte";
  import Icon from "./Icon.svelte";

  let { lines, label, title = "", triggerClass = "", onopen, trigger }: {
    lines: readonly MenuLine[];
    /** What a screen reader says of the button. */
    label: string;
    title?: string;
    triggerClass?: string;
    onopen?: () => void;
    trigger: Snippet;
  } = $props();
</script>

<DropdownMenu.Root onOpenChange={(open) => { if (open) onopen?.(); }}>
  <DropdownMenu.Trigger class={"menu-trigger " + triggerClass} aria-label={label} title={title || undefined}>{@render trigger()}</DropdownMenu.Trigger>
  <DropdownMenu.Portal>
    <DropdownMenu.Content class="menu-box" align="start" sideOffset={6} collisionPadding={8}>
      {#each lines as line, index (index)}
        {#if "heading" in line}
          <p class="menu-heading">{line.heading}</p>
        {:else if "separator" in line}
          <DropdownMenu.Separator class="menu-separator" />
        {:else}
          <DropdownMenu.Item class={"menu-line" + (line.danger ? " danger" : "")} disabled={line.disabled} aria-current={line.checked ? "true" : undefined}
            onSelect={() => { line.onselect?.(); if (line.href) location.hash = line.href; }}>
            <span class="menu-icon">{#if line.checked}<Icon name="check" size={16} />{:else if line.icon}<Icon name={line.icon} size={16} />{/if}</span>
            <span class="menu-label">{line.label}{#if line.hint}<small>{line.hint}</small>{/if}</span>
          </DropdownMenu.Item>
        {/if}
      {/each}
    </DropdownMenu.Content>
  </DropdownMenu.Portal>
</DropdownMenu.Root>

<style>
  /* The box is drawn at the end of the page (a portal): its rules cannot be scoped to this component. */
  :global(.menu-box) {
    z-index: 30;
    min-width: 15rem;
    max-width: min(22rem, calc(100vw - var(--space-4)));
    max-height: min(28rem, 80vh);
    padding: var(--space-1);
    overflow-y: auto;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    box-shadow: var(--shadow-2);
    outline: none;
    animation: menu-in var(--motion-fast) var(--ease-standard) both;
  }

  @keyframes -global-menu-in {
    from {
      opacity: 0;
      transform: translateY(calc(-1 * var(--motion-rise)));
    }
  }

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
