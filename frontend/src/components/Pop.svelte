<script lang="ts">
  // What a button of the composer opens: a small panel over it (bits-ui, ADR 0058: the focus goes in, Escape or a click outside closes, the focus goes
  // back). It holds controls of the page (choices, switches), so a screen reader reads them as such; a list of actions is a Menu.svelte instead.
  import { Popover } from "bits-ui";
  import type { Snippet } from "svelte";

  let { label, name, title = "", kind, wide = false, disabled = false, open = $bindable(false), trigger, children }: {
    /** What a screen reader says of the button: what it shows, and that it opens a choice. */
    label: string;
    /** The name of the panel. */
    name: string;
    title?: string;
    /** One of a kind on the page: the class of the button (`pick-<kind>`) and of the panel (`pop-<kind>`). */
    kind: string;
    wide?: boolean;
    disabled?: boolean;
    open?: boolean;
    trigger: Snippet;
    children: Snippet;
  } = $props();

  /** The focus goes to what is chosen now, else to the first control. */
  function focusFirst(event: Event): void {
    event.preventDefault();
    const box = document.querySelector<HTMLElement>(".pop");
    (box?.querySelector<HTMLElement>("input[type=radio]:checked, [aria-current=true]") ?? box?.querySelector<HTMLElement>("input:not(:disabled), select, button, a"))?.focus();
  }

  /** Back to the button, which some browsers (Safari) never focus when it is clicked: they would leave the focus on nothing. */
  function focusBack(event: Event): void {
    event.preventDefault();
    const now = document.activeElement;
    if (!now || now === document.body || now.closest(".pop")) document.querySelector<HTMLElement>(".pick-" + kind)?.focus({ preventScroll: true });
  }
</script>

<Popover.Root bind:open>
  <Popover.Trigger class={"pick pick-" + kind} aria-label={label} {title} {disabled}>{@render trigger()}</Popover.Trigger>
  <Popover.Portal>
    <Popover.Content class={"pop pop-" + kind + (wide ? " wide" : "")} side="top" align="start" sideOffset={8} collisionPadding={8} aria-label={name} onOpenAutoFocus={focusFirst} onCloseAutoFocus={focusBack}>
      <h2 class="pop-title">{name}</h2>
      {@render children()}
    </Popover.Content>
  </Popover.Portal>
</Popover.Root>

<style>
  :global(.pick) {
    display: inline-flex;
    flex: none;
    align-items: center;
    gap: var(--space-2);
    min-width: var(--target);
    min-height: var(--target);
    padding: 0 var(--space-3);
    border: 1px solid transparent;
    border-radius: var(--radius-pill);
    background: transparent;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    cursor: pointer;
    transition: background-color var(--motion-fast) var(--ease-standard), color var(--motion-fast) var(--ease-standard);
  }

  :global(.pick:hover:not(:disabled)),
  :global(.pick[data-state="open"]) {
    background: var(--color-surface-raised);
    color: var(--color-text);
  }

  :global(.pick:disabled) {
    cursor: not-allowed;
    opacity: 0.5;
  }

  /* Drawn at the end of the page (a portal): the rules cannot be scoped to this component. */
  :global(.pop) {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    z-index: 30;
    width: min(22rem, calc(100vw - var(--space-4)));
    max-height: min(40rem, var(--bits-popover-content-available-height, 84vh)); /* never beyond the window */
    padding: var(--space-3);
    overflow-y: auto;
    scrollbar-width: thin;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    box-shadow: var(--shadow-3);
    font-size: var(--text-sm);
    outline: none;
    animation: menu-in var(--motion-fast) var(--ease-standard) both;
  }

  :global(.pop.wide) {
    width: min(27rem, calc(100vw - var(--space-4)));
  }

  :global(.pop-title),
  :global(.pop-group) {
    margin: 0;
    padding: 0 var(--space-2);
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    font-weight: var(--weight-strong);
  }

  :global(.pop-title) {
    color: var(--color-text);
    font-size: var(--text-sm);
  }

  :global(.pop small) {
    display: block;
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    font-weight: var(--weight-normal);
  }

  :global(.pop-note) {
    margin: 0;
    padding: 0 var(--space-2);
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  :global(.pop-links) {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1) var(--space-4);
    padding: var(--space-2) var(--space-2) 0;
    border-top: 1px solid var(--color-border);
  }

  :global(.pop-links a) {
    display: inline-flex;
    align-items: center;
    min-height: 2rem;
  }

  :global(.pop-field) {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3);
    padding: var(--space-1) var(--space-2);
  }

  :global(.pop-field > span) {
    flex: 1;
    min-width: 0;
  }
</style>
