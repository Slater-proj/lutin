<script lang="ts">
  // The edge of a panel one drags to make it wider or narrower: with the pointer, or with the arrow keys once it has the focus; a double click or Home gives
  // the usual width back. The width is kept by the server for this device (lib/layout.svelte.ts). It lies over the border of its panel, which is `position: relative`; a panel
  // that scrolls has it in its neighbour instead (`beside`), or it would scroll with it.
  import { onMount } from "svelte";
  import { boundsOf, keepWidth, readLayout, showWidth, widthOf, type Panel } from "../lib/layout.svelte";
  import { t } from "../lib/messages";

  let { panel, edge, label, beside = false }: { panel: Panel; edge: "left" | "right"; label: string; beside?: boolean } = $props();

  const STEP = 24;
  let bar: HTMLElement | undefined = $state();
  let from: { x: number; width: number } | null = null;
  let dragging = $state(false);
  let measured = $state(0);

  const [low, high] = $derived(boundsOf(panel));
  const now = (): number => (beside ? bar?.parentElement?.previousElementSibling : bar?.parentElement)?.getBoundingClientRect().width ?? 0;
  const sign = $derived(edge === "right" ? 1 : -1);

  function down(event: PointerEvent): void {
    if (event.button !== 0) return;
    event.preventDefault();
    from = { x: event.clientX, width: now() };
    dragging = true;
    bar?.setPointerCapture(event.pointerId);
  }

  function move(event: PointerEvent): void {
    if (from) showWidth(panel, from.width + sign * (event.clientX - from.x));
  }

  function up(event: PointerEvent): void {
    if (!from) return;
    const moved = event.clientX !== from.x;
    from = null;
    dragging = false;
    if (moved) keepWidth(panel, widthOf(panel));
  }

  function key(event: KeyboardEvent): void {
    const wider = edge === "right" ? "ArrowRight" : "ArrowLeft";
    const narrower = edge === "right" ? "ArrowLeft" : "ArrowRight";
    if (event.key === wider) keepWidth(panel, now() + STEP);
    else if (event.key === narrower) keepWidth(panel, now() - STEP);
    else if (event.key === "Home") keepWidth(panel, undefined);
    else return;
    event.preventDefault();
    measured = Math.round(now());
  }

  onMount(() => {
    readLayout();
    measured = Math.round(now());
  });
</script>

<!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
<div bind:this={bar} class={"splitter " + (beside ? "left" : edge)} class:dragging role="separator" aria-orientation="vertical" aria-label={label} title={t("layout.resize")} tabindex="0"
  aria-valuemin={low} aria-valuemax={high} aria-valuenow={Math.min(high, Math.max(low, widthOf(panel) ?? measured))}
  onpointerdown={down} onpointermove={move} onpointerup={up} onpointercancel={up} onkeydown={key} ondblclick={() => keepWidth(panel, undefined)}></div>

<style>
  .splitter {
    position: absolute;
    inset-block: 0;
    z-index: 4;
    width: 0.75rem;
    cursor: col-resize;
    touch-action: none;
  }

  .splitter.right {
    right: -0.375rem;
  }

  .splitter.left {
    left: -0.375rem;
  }

  /* The line that shows where one holds it: under the pointer, with the keyboard, and while it moves. */
  .splitter::after {
    content: "";
    position: absolute;
    inset-block: 0;
    left: 50%;
    width: 2px;
    background: var(--color-accent);
    opacity: 0;
    transform: translateX(-50%);
    transition: opacity var(--motion-fast) var(--ease-standard);
  }

  .splitter:hover::after,
  .splitter:focus-visible::after,
  .splitter.dragging::after {
    opacity: 1;
  }

  .splitter:focus-visible {
    outline: none;
  }

  /* One panel at a time on a narrow screen: nothing to share. */
  @media (max-width: 900px) {
    .splitter {
      display: none;
    }
  }
</style>
