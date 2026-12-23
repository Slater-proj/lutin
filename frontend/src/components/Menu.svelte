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
  import MenuLines from "./MenuLines.svelte";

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
      <MenuLines {lines} />
    </DropdownMenu.Content>
  </DropdownMenu.Portal>
</DropdownMenu.Root>

<style>
  /* The box is drawn at the end of the page (a portal): its rules cannot be scoped to this component. */
  :global(.menu-box) {
    z-index: 30;
    min-width: 15rem;
    max-width: min(22rem, calc(100vw - var(--space-4)));
    max-height: min(36rem, var(--bits-dropdown-menu-content-available-height, 84vh)); /* never beyond the window */
    padding: var(--space-1);
    overflow-y: auto;
    scrollbar-width: thin;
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
</style>
