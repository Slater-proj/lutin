<script lang="ts">
  // The map of a project as a constellation (2.2 step 6.3): the project at the centre, its topics around, its conversations at the edge.
  // Still when nothing is written: a star blooms once when its summary is written while the map is open; pointing at a star (or reaching it
  // with Tab) lights its path to the centre; the drawing zooms (wheel, + and −, buttons) and moves (drag, arrows) with a short glide after a
  // throw; a star opens with a click, Enter or Space, and its menu with a right click, a long press, Shift+F10 or the Menu key (3.0). A decision is a
  // lozenge beyond its conversation. What the filters do not point at is set back. Only transform and opacity move (styles/tokens.css).
  import { t } from "../lib/messages";
  import { constellation, extentOf, glide, labelAt, panned, pathToRoot, zoomed, type Star, type ViewState } from "../lib/constellation";
  import { asksMenu, placeAt, placeBeside, type MenuPlace } from "../lib/menu_place";
  import type { MapNode } from "../lib/project_map";

  let { nodes, title, bloomed, selected = "", kept = null, onopen, onmenu }: {
    nodes: MapNode[];
    title: string;
    bloomed: Set<string>;
    selected?: string;
    /** The stars the filters point at; null: all of them. The others are set back. */
    kept?: ReadonlySet<string> | null;
    onopen: (star: Star) => void;
    onmenu: (node: MapNode, place: MenuPlace) => void;
  } = $props();
  const uid = $props.id();
  const keysId = "constellation-keys-" + uid; // one per map drawn: two maps on a page must not share it

  const drawing = $derived(constellation(nodes, title));
  const extent = $derived(extentOf(drawing.stars));
  const byId = $derived(new Map(drawing.stars.map((star) => [star.id, star])));
  let pointed = $state(""); // the star under the pointer or the focus
  // a file lights every conversation that changed it, not only the one it hangs from
  const lit = $derived.by(() => {
    const id = pointed || selected;
    const path = pathToRoot(drawing.stars, id);
    for (const source of byId.get(id)?.level === "file" ? byId.get(id)!.node!.sources : []) pathToRoot(drawing.stars, "conv:" + source.conversation).forEach((one) => path.add(one));
    return path;
  });
  let view = $state<ViewState>({ k: 1, x: 0, y: 0 });
  // The names at the edge are all written when they fit: a frame wide enough beside the drawing, and few of them or a closer view. Else on demand.
  let width = $state(0);
  let height = $state(0);
  const FEW = 24;
  const named = $derived(width > height * 1.5 && (drawing.stars.filter((star) => star.level === "conversation").length <= FEW || view.k >= 1.8));
  let gliding = $state(false); // the next change of the view is eased (a button, a key, the end of a throw), never during a drag
  let svg: SVGSVGElement | undefined = $state();

  const LEVEL = { project: "projectmap.level_project", topic: "projectmap.level_topic", conversation: "projectmap.level_conversation", part: "projectmap.level_part", decision: "projectmap.level_decision", file: "projectmap.level_file" } as const;
  const short = (text: string, most: number): string => (text.length > most ? text.slice(0, most - 1) + "…" : text);
  const moving = (): boolean => document.documentElement.dataset.motion === "full";

  function setView(next: ViewState, eased: boolean): void {
    gliding = eased && moving();
    view = next;
  }

  /** Bring a star to the middle of the frame, near enough to read around it, and give it the focus. */
  export function centre(id: string): void {
    const star = drawing.stars.find((item) => item.id === id);
    if (!star) return;
    const k = Math.max(view.k, 1.6);
    setView(panned({ k, x: 0, y: 0 }, -star.x * k, -star.y * k, extent), true);
    svg?.querySelector<SVGGElement>(`.star[data-id="${CSS.escape(id)}"]`)?.focus({ preventScroll: true });
  }

  function onStarMenu(event: MouseEvent, star: Star): void {
    if (!star.node) return;
    event.preventDefault();
    onmenu(star.node, placeAt(event, event.currentTarget as SVGGElement));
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
    setView(panned(view, dx, dy, extent), false);
  }

  function onpointerup(event: PointerEvent): void {
    if (!drag || event.pointerId !== drag.id) return;
    const { vx, vy, at } = drag;
    drag = null;
    if (performance.now() - at < 80 && moving()) setView(panned(view, glide(vx, 320), glide(vy, 320), extent), true); // a throw, not a stop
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
      ArrowLeft: () => panned(view, PAN, 0, extent),
      ArrowRight: () => panned(view, -PAN, 0, extent),
      ArrowUp: () => panned(view, 0, PAN, extent),
      ArrowDown: () => panned(view, 0, -PAN, extent),
    };
    const move = moves[event.key];
    if (!move) return;
    event.preventDefault();
    setView(move(), true);
  }

  function onStarKey(event: KeyboardEvent, star: Star): void {
    if (asksMenu(event) && star.node) {
      event.preventDefault();
      event.stopPropagation();
      onmenu(star.node, placeBeside(event.currentTarget as SVGGElement));
      return;
    }
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      event.stopPropagation();
      onopen(star);
    }
  }
</script>

<div class="constellation" class:named bind:clientWidth={width} bind:clientHeight={height}>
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
    viewBox={`${-extent} ${-extent} ${2 * extent} ${2 * extent}`}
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
          {@const from = byId.get(link.from)}
          {@const to = byId.get(link.to)}
          {#if from && to}<line class={link.type ?? "part_of"} class:also={to.level === "file" && to.parent !== link.from} class:back={kept !== null && !(kept.has(link.from) && kept.has(link.to))} class:lit={lit.has(link.to) && lit.has(link.from)} x1={from.x} y1={from.y} x2={to.x} y2={to.y} />{/if}
        {/each}
      </g>
      {#each drawing.stars as star (star.id)}
        {@const label = labelAt(star)}
        <g
          class="star"
          class:lit={lit.has(star.id)}
          class:chosen={star.id === selected}
          class:stale={star.node !== null && !star.node.fresh}
          class:bloom={bloomed.has(star.id)}
          class:back={kept !== null && star.level !== "project" && !kept.has(star.id)}
          class:past={star.node?.decision !== undefined && star.node.decision.state !== "current"}
          data-id={star.id}
          data-level={star.level}
          transform={`translate(${star.x} ${star.y})`}
          role="button"
          tabindex="0"
          aria-label={t(LEVEL[star.level]) + " : " + (star.title || star.id)}
          aria-pressed={star.id === selected}
          onclick={() => onopen(star)}
          oncontextmenu={(event) => onStarMenu(event, star)}
          onkeydown={(event) => onStarKey(event, star)}
          onpointerenter={() => (pointed = star.id)}
          onpointerleave={() => (pointed = pointed === star.id ? "" : pointed)}
          onfocusin={() => (pointed = star.id)}
          onfocusout={() => (pointed = pointed === star.id ? "" : pointed)}
        >
          <circle class="halo" r={star.r + 10} />
          {#if star.level === "decision"}<path class="dot" d={`M0 ${-star.r - 2}L${star.r + 2} 0L0 ${star.r + 2}L${-star.r - 2} 0Z`} />{:else if star.level === "file"}<rect class="dot" x={-star.r + 1} y={-star.r} width={2 * star.r - 2} height={2 * star.r} rx="2" />{:else}<circle class="dot" r={star.r} />{/if}
          <text class="label" x={label.x} y={label.y} text-anchor={label.anchor}>{short(star.title || star.id, star.level === "conversation" || star.level === "decision" || star.level === "file" ? 28 : 22)}</text>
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
    height: clamp(20rem, 62vh, 48rem);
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

  line.decided_in {
    stroke: var(--color-decision);
    stroke-dasharray: 5 4;
    stroke-width: 2;
  }

  line.changed_in {
    stroke: var(--color-file);
    stroke-width: 1.5;
    opacity: 0.45;
  }

  /* the other conversations that changed the same file: there, without hiding the rest */
  line.changed_in.also:not(.lit) {
    opacity: 0.2;
  }

  line.changed_in.lit {
    stroke: var(--color-file);
    opacity: 1;
  }

  line.replaces {
    stroke: var(--color-text-muted);
    stroke-dasharray: 2 4;
    stroke-width: 2;
  }

  line.back {
    opacity: 0.2;
  }

  .star {
    cursor: pointer;
    outline: none;
    transition: opacity var(--motion-base) var(--ease-standard);
  }

  .star.back:not(:focus-visible):not(.chosen) {
    opacity: 0.2;
  }

  .dot {
    fill: var(--color-surface);
    stroke: var(--color-border-strong);
    stroke-width: 3;
    transition: fill var(--motion-fast) var(--ease-standard), stroke var(--motion-fast) var(--ease-standard);
  }

  .star[data-level="conversation"] .dot {
    stroke: var(--color-conversation);
  }

  .star[data-level="file"] .dot {
    stroke: var(--color-file);
    stroke-width: 2.5;
  }

  .star[data-level="file"].lit .dot,
  .star[data-level="file"].chosen .dot {
    fill: var(--color-file);
  }

  .star[data-level="decision"] .dot {
    fill: var(--color-surface);
    stroke: var(--color-decision);
  }

  .star[data-level="decision"].lit .dot,
  .star[data-level="decision"].chosen .dot {
    fill: var(--color-decision);
  }

  .star.past .dot {
    stroke: var(--color-text-muted);
    stroke-dasharray: 3 3;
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
  .star[data-level="conversation"] .label,
  .star[data-level="decision"] .label,
  .star[data-level="file"] .label {
    fill: var(--color-text-muted);
    opacity: 0;
    transition: opacity var(--motion-fast) var(--ease-standard);
  }

  .named .star[data-level="conversation"] .label,
  .star[data-level="conversation"].lit .label,
  .star[data-level="conversation"]:focus-visible .label,
  .star[data-level="decision"].lit .label,
  .star[data-level="decision"]:focus-visible .label,
  .star[data-level="file"].lit .label,
  .star[data-level="file"]:focus-visible .label {
    opacity: 1;
  }

  /* A name that shows is a part of its star: one clicks it as well. A hidden one never catches the pointer. */
  .star[data-level="project"] .label,
  .star[data-level="topic"] .label,
  .named .star[data-level="conversation"] .label,
  .star.lit .label {
    pointer-events: auto;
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
