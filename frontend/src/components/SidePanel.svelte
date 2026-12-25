<script lang="ts">
  // A panel that slides in from the right, beside what one was reading: not a dialog, the rest stays readable and usable. It takes the focus when it
  // opens, Escape closes it, and whoever opened it gives the focus back (components/SourcePanel.svelte, components/OutboundText.svelte).
  import type { Snippet } from "svelte";
  import { t } from "../lib/messages";
  import { readLayout, widthCss, type Panel } from "../lib/layout.svelte";
  import Icon from "./Icon.svelte";
  import Splitter from "./Splitter.svelte";

  let { name, kind, title, closeLabel, onclose, fixed = false, whole = false, usual = fixed ? "38rem" : "30rem", panel = "side", children }: {
    /** The class of the panel, by which the browser tests find it, and the start of the id of its title. */
    name: string;
    kind: string;
    title: string;
    closeLabel: string;
    onclose: () => void;
    /** On the edge of the window instead of the area it is in: for a screen that scrolls as a whole. */
    fixed?: boolean;
    /** Over the whole window, for a moment: its width is not used, nor changed. */
    whole?: boolean;
    /** Its width until the person changes it. */
    usual?: string;
    /** Under which name its width is kept. */
    panel?: Panel;
    children: Snippet;
  } = $props();

  let heading: HTMLElement | undefined = $state();

  readLayout();
  $effect(() => {
    heading?.focus();
  });

  function onkeydown(event: KeyboardEvent): void {
    if (event.key !== "Escape") return;
    event.stopPropagation();
    onclose();
  }
</script>

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<aside class={"side-panel " + name} class:fixed style:--side-width={whole ? "100%" : widthCss(panel, usual)} aria-labelledby={name + "-title"} {onkeydown}>
  {#if !whole}<Splitter {panel} edge="left" label={t("layout.panel")} />{/if}
  <header>
    <h2 id={name + "-title"} tabindex="-1" bind:this={heading}>
      <span class="kind">{kind}</span>
      <span class="name">{title}</span>
    </h2>
    <button type="button" class="close" onclick={onclose}><Icon name="close" size={18} /><span class="visually-hidden">{closeLabel}</span></button>
  </header>
  {@render children()}
</aside>

<style>
  .side-panel {
    position: absolute;
    inset-block: 0;
    right: 0;
    z-index: 5;
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    width: min(var(--side-width), 100%);
    padding: var(--space-4);
    border-left: 1px solid var(--color-border);
    background: var(--color-surface);
    box-shadow: var(--shadow-2);
    animation: slide-in var(--motion-slow) var(--ease-standard);
  }

  .side-panel.fixed {
    position: fixed;
    z-index: 15;
  }

  /* It comes from the side it stays on: a short slide and a fade, nothing else. */
  @keyframes slide-in {
    from {
      opacity: 0;
      transform: translateX(calc(4 * var(--motion-rise)));
    }
  }

  header {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: var(--space-2);
  }

  h2 {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    margin: 0;
    font-size: var(--text-lg);
    font-weight: var(--weight-strong);
    line-height: var(--line-tight);
    letter-spacing: var(--tracking-tight);
    overflow-wrap: anywhere;
  }

  h2:focus {
    outline: none;
  }

  h2:focus-visible {
    outline: 2px solid var(--color-focus);
    outline-offset: 2px;
  }

  .kind {
    color: var(--color-accent-text);
    font-size: var(--text-xs);
    letter-spacing: 0.04em;
    text-transform: uppercase;
  }

  .close {
    display: inline-flex;
    flex: none;
    align-items: center;
    justify-content: center;
    width: var(--target);
    height: var(--target);
    border: 0;
    border-radius: var(--radius-pill);
    background: transparent;
    color: var(--color-text-muted);
    cursor: pointer;
    transition: background-color var(--motion-fast) var(--ease-standard), color var(--motion-fast) var(--ease-standard);
  }

  .close:hover {
    background: var(--color-surface-raised);
    color: var(--color-text);
  }

  @media (max-width: 600px) {
    .side-panel,
    .side-panel.fixed {
      width: 100%;
      border-left: 0;
    }
  }
</style>
