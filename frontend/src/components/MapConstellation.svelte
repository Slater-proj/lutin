<script lang="ts">
  // The map of a project as a constellation (2.2 step 6.3): the project at the centre, its topics around, its conversations at the edge.
  // Still when nothing is written: a star blooms once when its summary is written while the map is open; pointing at a star (or reaching it
  // with Tab) lights its path to the centre; the drawing zooms (wheel, + and −, buttons) and moves (drag, arrows) with a short glide after a
  // throw; a star opens with a click, Enter or Space. Only transform and opacity move (styles/tokens.css).
  import { t } from "../lib/messages";
  import { constellation, EXTENT, glide, panned, pathToRoot, zoomed, type Star, type ViewState } from "../lib/constellation";
  import type { MapNode } from "../lib/project_map";

  let { nodes, title, bloomed, selected = "", onopen }: { nodes: MapNode[]; title: string; bloomed: Set<string>; selected?: string; onopen: (star: Star) => void } = $props();
  const uid = $props.id();
  const keysId = "constellation-keys-" + uid; // one per map drawn: two maps on a page must not share it

  const drawing = $derived(constellation(nodes, title));
  let pointed = $state(""); // the star under the pointer or the focus
  const lit = $derived(pathToRoot(drawing.stars, pointed || selected));
  let view = $state<ViewState>({ k: 1, x: 0, y: 0 });
  let gliding = $state(false); // the next change of the view is eased (a button, a key, the end of a throw), never during a drag
  let svg: SVGSVGElement | undefined = $state();

  const LEVEL = { project: "projectmap.level_project", topic: "projectmap.level_topic", conversation: "projectmap.level_conversation", part: "projectmap.level_part" } as const;
  const short = (text: string, most: number): string => (text.length > most ? text.slice(0, most - 1) + "…" : text);
  const moving = (): boolean => document.documentElement.dataset.motion === "full";

  function setView(next: ViewState, eased: boolean): void {
    gliding = eased && moving();
    view = next;
  }

  /** Screen pixels to units of the drawing. */
  function unitsPerPixel(): number {
    const matrix = svg?.getScreenCTM();
    return matrix && matrix.a ? 1 / matrix.a : 1;
  }

  let drag: { id: number; x: number; y: number; at: number; vx: number; vy: number } | null = null;

  function onpointerdown(event: PointerEvent): void {
    if (event.button !== 0 || (event.target as Element).closest(".star")) return; // a star is clicked, not dragged
    svg?.setPointerCapture(event.pointerId);
    drag = { id: event.pointerId, x: event.clientX, y: event.clientY, at: performance.now(), vx: 0, vy: 0 };
  }

  function onpointermove(event: PointerEvent): void {
    if (!drag || event.pointerId !== drag.id) return;
    const scale = unitsPerPixel();
    const dx = (event.clientX - drag.x) * scale;
    const dy = (event.clientY - drag.y) * scale;
    const now = performance.now();
    const elapsed = Math.max(1, now - drag.at);
    drag = { ...drag, x: event.clientX, y: event.clientY, at: now, vx: dx / elapsed, vy: dy / elapsed };
    setView(panned(view, dx, dy), false);
  }

  function onpointerup(event: PointerEvent): void {
    if (!drag || event.pointerId !== drag.id) return;
    const { vx, vy, at } = drag;
    drag = null;
    if (performance.now() - at < 80 && moving()) setView(panned(view, glide(vx, 320), glide(vy, 320)), true); // a throw, not a stop
  }

  function wheel(node: SVGSVGElement) {
    const listener = (event: WheelEvent): void => {
      event.preventDefault();
      const point = node.createSVGPoint();
      point.x = event.clientX;
      point.y = event.clientY;
      const inside = point.matrixTransform(node.getScreenCTM()?.inverse());
      setView(zoomed(view, event.deltaY < 0 ? 1.15 : 1 / 1.15, inside.x, inside.y), false);
    };
    node.addEventListener("wheel", listener, { passive: false });
    return { destroy: () => node.removeEventListener("wheel", listener) };
  }

  const PAN = 60;

  function onkeydown(event: KeyboardEvent): void {
    if (event.ctrlKey || event.altKey || event.metaKey) return;
    const moves: Record<string, () => ViewState> = {
      "+": () => zoomed(view, 1.25),
      "=": () => zoomed(view, 1.25),
      "-": () => zoomed(view, 0.8),
      "0": () => ({ k: 1, x: 0, y: 0 }),
      ArrowLeft: () => panned(view, PAN, 0),
      ArrowRight: () => panned(view, -PAN, 0),
      ArrowUp: () => panned(view, 0, PAN),
      ArrowDown: () => panned(view, 0, -PAN),
    };
    const move = moves[event.key];
    if (!move) return;
    event.preventDefault();
    setView(move(), true);
  }

  function onStarKey(event: KeyboardEvent, star: Star): void {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      event.stopPropagation();
      onopen(star);
    }
  }
</script>

<div class="constellation">
  <div class="tools" role="group" aria-label={t("projectmap.view_controls")}>
    <button type="button" class="round" onclick={() => setView(zoomed(view, 1.25), true)}><span aria-hidden="true">+</span><span class="visually-hidden">{t("projectmap.zoom_in")}</span></button>
    <button type="button" class="round" onclick={() => setView(zoomed(view, 0.8), true)}><span aria-hidden="true">−</span><span class="visually-hidden">{t("projectmap.zoom_out")}</span></button>
    <button type="button" class="round" onclick={() => setView({ k: 1, x: 0, y: 0 }, true)}><span aria-hidden="true">◎</span><span class="visually-hidden">{t("projectmap.zoom_reset")}</span></button>
  </div>
  <!-- The drawing is reached with Tab to zoom and move it with the keyboard; each star is a button of its own. -->
  <!-- svelte-ignore a11y_no_noninteractive_element_interactions, a11y_no_noninteractive_tabindex -->
  <svg
    bind:this={svg}
    use:wheel
    viewBox={`${-EXTENT} ${-EXTENT} ${2 * EXTENT} ${2 * EXTENT}`}
    role="group"
    aria-label={t("projectmap.constellation", title)}
    aria-describedby={keysId}
    tabindex="0"
    {onkeydown}
    {onpointerdown}
    {onpointermove}
    {onpointerup}
    onpointercancel={() => (drag = null)}
  >
    <g class="world" class:gliding style={`transform: translate(${view.x}px, ${view.y}px) scale(${view.k})`}>
      <g class="links">
        {#each drawing.links as link (link.from + ">" + link.to)}
          {@const from = drawing.stars.find((star) => star.id === link.from)}
          {@const to = drawing.stars.find((star) => star.id === link.to)}
          {#if from && to}<line class:lit={lit.has(link.to) && lit.has(link.from)} x1={from.x} y1={from.y} x2={to.x} y2={to.y} />{/if}
        {/each}
      </g>
      {#each drawing.stars as star (star.id)}
        <g
          class="star"
          class:lit={lit.has(star.id)}
          class:chosen={star.id === selected}
          class:stale={star.node !== null && !star.node.fresh}
          class:bloom={bloomed.has(star.id)}
          data-id={star.id}
          data-level={star.level}
          transform={`translate(${star.x} ${star.y})`}
          role="button"
          tabindex="0"
          aria-label={t(LEVEL[star.level]) + " : " + (star.title || star.id)}
          aria-pressed={star.id === selected}
          onclick={() => onopen(star)}
          onkeydown={(event) => onStarKey(event, star)}
          onpointerenter={() => (pointed = star.id)}
          onpointerleave={() => (pointed = pointed === star.id ? "" : pointed)}
          onfocusin={() => (pointed = star.id)}
          onfocusout={() => (pointed = pointed === star.id ? "" : pointed)}
        >
          <circle class="halo" r={star.r + 10} />
          <circle class="dot" r={star.r} />
          <text class="label" y={star.r + 30} text-anchor="middle">{short(star.title || star.id, star.level === "conversation" ? 28 : 22)}</text>
        </g>
      {/each}
    </g>
  </svg>
  <p class="keys" id={keysId}>{t("projectmap.keys")}</p>
</div>

<style>
  .constellation {
    position: relative;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    overflow: hidden;
  }

  svg {
    display: block;
    width: 100%;
    height: clamp(20rem, 55vh, 34rem);
    touch-action: none;
    cursor: grab;
    user-select: none;
  }

  svg:active {
    cursor: grabbing;
  }

  svg:focus-visible {
    outline: 2px solid var(--color-focus);
    outline-offset: -2px;
  }

  .world.gliding {
    transition: transform var(--motion-slow) var(--ease-standard);
  }

  line {
    stroke: var(--color-border);
    stroke-width: 2.5;
    transition: stroke var(--motion-fast) var(--ease-standard);
  }

  line.lit {
    stroke: var(--color-accent);
  }

  .star {
    cursor: pointer;
    outline: none;
  }

  .dot {
    fill: var(--color-surface);
    stroke: var(--color-border-strong);
    stroke-width: 3;
    transition: fill var(--motion-fast) var(--ease-standard), stroke var(--motion-fast) var(--ease-standard);
  }

  .star[data-level="topic"] .dot {
    fill: var(--color-accent-soft);
    stroke: var(--color-accent);
  }

  .star[data-level="project"] .dot {
    fill: var(--color-accent);
    stroke: var(--color-accent-hover);
    stroke-width: 3;
  }

  .star.stale .dot {
    stroke: var(--color-warning);
    stroke-dasharray: 4 3;
  }

  .star.lit .dot {
    stroke: var(--color-accent);
  }

  .halo {
    fill: none;
    stroke: var(--color-focus);
    stroke-width: 4;
    opacity: 0;
    transition: opacity var(--motion-fast) var(--ease-standard);
  }

  .star:focus-visible .halo,
  .star.chosen .halo {
    opacity: 1;
  }

  .label {
    fill: var(--color-text);
    font-size: 24px;
    font-family: var(--font-sans);
    pointer-events: none;
    paint-order: stroke;
    stroke: var(--color-surface);
    stroke-width: 6px;
    stroke-linejoin: round;
  }

  .star[data-level="project"] .label {
    font-size: 28px;
    font-weight: var(--weight-strong);
  }

  .star[data-level="topic"] .label {
    font-weight: var(--weight-strong);
  }

  /* The edge says its names only when asked: pointed at, reached with Tab, chosen, or on its path. */
  .star[data-level="conversation"] .label {
    fill: var(--color-text-muted);
    opacity: 0;
    transition: opacity var(--motion-fast) var(--ease-standard);
  }

  .star[data-level="conversation"].lit .label,
  .star[data-level="conversation"]:focus-visible .label {
    opacity: 1;
  }

  /* A summary written while the map is open: its star blooms, once. */
  .star.bloom .dot {
    transform-box: fill-box;
    transform-origin: center;
    animation: bloom var(--motion-slow) var(--ease-spring) both;
  }

  @keyframes bloom {
    from {
      opacity: 0;
      transform: scale(0.3);
    }
  }

  .tools {
    position: absolute;
    top: var(--space-2);
    right: var(--space-2);
    z-index: 1;
    display: flex;
    gap: var(--space-1);
  }

  .round {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: var(--target);
    height: var(--target);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-pill);
    background: var(--color-surface);
    color: var(--color-text);
    font: inherit;
    font-size: var(--text-lg);
    box-shadow: var(--shadow-1);
    cursor: pointer;
    transition: border-color var(--motion-fast) var(--ease-standard), background-color var(--motion-fast) var(--ease-standard);
  }

  .round:hover {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
  }

  .keys {
    margin: 0;
    padding: var(--space-1) var(--space-3) var(--space-2);
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }
</style>
