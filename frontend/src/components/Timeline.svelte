<script lang="ts">
  // The timeline (#/journal/timeline, 3.0 C.5): what happened on this machine, a lane for the answers, the agents, the automations, the changes and what
  // went outside. A block opens under the lanes with what it holds and where it leads. The arrows go from a block to the next and from a lane to another;
  // the same blocks are a list for who prefers to read, and on a phone. Nothing moves but the dot of « now » and a block that is still at work.
  import { onMount, tick, untrack } from "svelte";
  import { api } from "../lib/api";
  import { formatMoment } from "../lib/format";
  import { language, t, type MessageKey } from "../lib/messages";
  import { sendAddress } from "../lib/outbound";
  import { seenInterval } from "../lib/seen_interval";
  import { explainError } from "../lib/session_rights";
  import { inOrder, lasted, markLabel, marks, placed, RANGES, rowsOf, type Block, type LaneId, type Placed, type Range, type TimelineView } from "../lib/timeline";
  import Icon, { type IconName } from "./Icon.svelte";

  const ICONS: Record<LaneId, IconName> = { answers: "chat", agents: "agents", automations: "automations", changes: "file", outside: "cloud" };
  const POLL_MS = 15_000;
  const PAGE = 60; // lines of the list drawn at once

  let view = $state.raw<TimelineView | null>(null);
  let range = $state<Range>(24);
  let shown = $state<Range>(24); // the one of what is on screen, until the one asked for is read
  let display = $state<"lanes" | "list">(matchMedia("(max-width: 44rem)").matches ? "list" : "lanes");
  let problem = $state("");
  let chosen = $state("");
  let reached = $state<Partial<Record<LaneId, string>>>({}); // the block of each lane Tab stops on
  let drawn = $state(PAGE);

  const lanes = $derived(view ? view.lanes.map((lane) => ({ ...lane, list: placed(lane, view!.from, view!.to) })) : []);
  const axis = $derived(view ? marks(view.from, view.to, shown) : []);
  const lines = $derived(view ? inOrder(view) : []);
  const opened = $derived(lines.find((line) => line.key === chosen));

  let asked = 0;
  async function load(): Promise<void> {
    const mine = ++asked;
    const wanted = range;
    try {
      const next = await api<TimelineView>("GET", "/timeline?hours=" + wanted);
      if (mine !== asked) return; // another range was chosen meanwhile
      view = next;
      shown = wanted;
      problem = "";
    } catch (cause) {
      if (mine === asked) problem = explainError(cause);
    }
  }

  $effect(() => {
    void range;
    untrack(() => {
      drawn = PAGE;
      void load();
    });
  });
  onMount(() => {
    const timer = seenInterval(() => void load(), POLL_MS);
    return () => clearInterval(timer);
  });

  const what = (lane: LaneId, block: Block): string => block.title || t(("timeline.untitled." + lane) as MessageKey);
  const span = (block: Block): string => {
    const start = formatMoment(block.start, language());
    return block.end - block.start < 1 ? start : t("timeline.span", start, lasted(block.end - block.start));
  };
  const said = (lane: LaneId, block: Block): string => [t(("timeline.lane." + lane) as MessageKey), what(lane, block), span(block), ...(block.state === "done" ? [] : [t(("timeline.state." + block.state) as MessageKey)])].join(", ");

  /** Where a block leads: its conversation, and the place of its kind. */
  function leads(lane: LaneId, block: Block): { href: string; label: string }[] {
    const out: { href: string; label: string }[] = [];
    if (block.conversation) out.push({ href: "#/chat/" + block.conversation, label: t("timeline.open_conversation") });
    if (lane === "agents") out.push({ href: "#/agents/missions", label: t("timeline.open_missions") });
    if (lane === "automations") out.push({ href: "#/automations/tasks", label: t("timeline.open_tasks") });
    if (lane === "outside" && block.send) out.push({ href: sendAddress(block.send), label: t("timeline.open_send") });
    return out;
  }

  /** The last block of a lane is the one Tab reaches, until another was. */
  const stop = (lane: LaneId, list: Placed[]): string => (list.some((one) => one.key === reached[lane]) ? reached[lane]! : (list.at(-1)?.key ?? ""));

  async function go(lane: LaneId, key: string): Promise<void> {
    reached[lane] = key;
    await tick();
    document.getElementById("block-" + key)?.focus();
  }

  function onkeydown(event: KeyboardEvent, laneIndex: number, index: number): void {
    const { id, list } = lanes[laneIndex];
    const at = list[index].block.start;
    const across = (step: 1 | -1): void => {
      for (let other = laneIndex + step; lanes[other]; other += step) {
        if (!lanes[other].list.length) continue;
        const near = lanes[other].list.reduce((best, one) => (Math.abs(one.block.start - at) < Math.abs(best.block.start - at) ? one : best));
        void go(lanes[other].id, near.key);
        return;
      }
    };
    if (event.key === "ArrowLeft" && list[index - 1]) void go(id, list[index - 1].key);
    else if (event.key === "ArrowRight" && list[index + 1]) void go(id, list[index + 1].key);
    else if (event.key === "Home") void go(id, list[0].key);
    else if (event.key === "End") void go(id, list.at(-1)!.key);
    else if (event.key === "ArrowUp") across(-1);
    else if (event.key === "ArrowDown") across(1);
    else if (event.key === "Escape" && chosen) chosen = "";
    else return;
    event.preventDefault();
  }

  let axisWidth = $state(0);
  /** An hour is written only when « now », at the right end of the same line, leaves it its place (about 6 rem, whatever the width). */
  const clear = (left: number): boolean => (1 - left / 100) * axisWidth > 96;
</script>

{#snippet facts(lane: LaneId, block: Block)}
  <dl>
    {#if block.state !== "done"}<dt>{t("timeline.fact_state")}</dt><dd class="state" data-state={block.state}>{t(("timeline.state." + block.state) as MessageKey)}</dd>{/if}
    {#if block.count}<dt>{t(("timeline.count." + lane) as MessageKey)}</dt><dd>{block.count}</dd>{/if}
    {#if block.model}<dt>{t("timeline.fact_model")}</dt><dd class="code">{block.model}</dd>{/if}
    {#if block.tokens}<dt>{t("timeline.fact_tokens")}</dt><dd>{block.tokens.toLocaleString(language() === "fr" ? "fr-FR" : "en-GB")}</dd>{/if}
    {#if block.place}<dt>{t("timeline.fact_place")}</dt><dd>{t(("journal.place." + block.place) as MessageKey)}</dd>{/if}
    {#if block.cost !== undefined}<dt>{t("timeline.fact_cost")}</dt><dd>{block.cost.toLocaleString(language() === "fr" ? "fr-FR" : "en-GB", { style: "currency", currency: "USD", maximumFractionDigits: 4 })}</dd>{/if}
  </dl>
  {#if block.targets?.length}
    <ul class="targets">
      {#each block.targets as target (target)}<li><code>{target}</code></li>{/each}
      {#if block.more_targets}<li class="muted">{t("timeline.more_targets", block.more_targets)}</li>{/if}
    </ul>
  {/if}
  {@const links = leads(lane, block)}
  {#if links.length}<p class="leads">{#each links as link (link.href)}<a class="button" href={link.href}>{link.label}</a>{/each}</p>{/if}
{/snippet}

<section class="timeline" aria-labelledby="timeline-title">
  <header>
    <div>
      <h2 id="timeline-title">{t("timeline.title")}</h2>
      <p class="muted">{t("timeline.intro")}</p>
    </div>
    <fieldset>
      <legend class="visually-hidden">{t("timeline.range")}</legend>
      {#each RANGES as one (one)}<label class="choice"><input type="radio" name="timeline-range" value={one} bind:group={range} />{t(("timeline.range_" + one) as MessageKey)}</label>{/each}
    </fieldset>
    <fieldset>
      <legend class="visually-hidden">{t("projectmap.display")}</legend>
      <label class="choice"><input type="radio" name="timeline-display" value="lanes" bind:group={display} />{t("timeline.display_lanes")}</label>
      <label class="choice"><input type="radio" name="timeline-display" value="list" bind:group={display} />{t("projectmap.display_list")}</label>
    </fieldset>
  </header>

  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if !view}
    {#if !problem}<p class="muted" role="status">{t("journal.loading")}</p>{/if}
  {:else if display === "lanes"}
    <div class="board">
      <div class="axis" aria-hidden="true" bind:clientWidth={axisWidth}>
        {#each axis as mark (mark.at)}{#if clear(mark.left)}<span style:left={mark.left + "%"}>{markLabel(mark.at, shown, language())}</span>{/if}{/each}
        <span class="now">{t("timeline.now")}</span>
      </div>
      {#each lanes as lane, laneIndex (lane.id)}
        <div class="lane" data-lane={lane.id}>
          <h3><Icon name={ICONS[lane.id]} size={16} />{t(("timeline.lane." + lane.id) as MessageKey)}<span class="count">{lane.blocks.length + lane.more}</span></h3>
          <div class="track" role="group" aria-label={t(("timeline.lane." + lane.id) as MessageKey)} style:--rows={rowsOf(lane.list)}>
            {#each axis as mark (mark.at)}<i class="mark" style:left={mark.left + "%"}></i>{/each}
            {#each lane.list as one, index (one.key)}
              <button type="button" class="block" id={"block-" + one.key} data-state={one.block.state} aria-label={said(lane.id, one.block)} title={what(lane.id, one.block) + "\n" + span(one.block)}
                aria-pressed={chosen === one.key} tabindex={stop(lane.id, lane.list) === one.key ? 0 : -1} style:left={one.left + "%"} style:width={one.width + "%"} style:--row={one.row}
                onclick={() => { reached[lane.id] = one.key; chosen = chosen === one.key ? "" : one.key; }} onkeydown={(event) => onkeydown(event, laneIndex, index)}>{#if one.width > 9}<span>{what(lane.id, one.block)}</span>{/if}</button>
            {/each}
            {#if !lane.list.length}<span class="none">{t(("timeline.none." + lane.id) as MessageKey)}</span>{/if}
          </div>
        </div>
      {/each}
      <i class="present" aria-hidden="true"></i>
    </div>
    {#if opened}
      {#key opened.key}
        <article class="card" data-lane={opened.lane} aria-live="polite">
          <h3><Icon name={ICONS[opened.lane]} size={16} />{what(opened.lane, opened.block)}</h3>
          <p class="muted">{t(("timeline.lane." + opened.lane) as MessageKey)} · {span(opened.block)}</p>
          {@render facts(opened.lane, opened.block)}
        </article>
      {/key}
    {:else if lines.length}
      <p class="muted hint">{t("timeline.hint")}</p>
    {/if}
  {:else if lines.length}
    <ol class="lines" aria-label={t("timeline.title")}>
      {#each lines.slice(0, drawn) as line (line.key)}
        <li data-lane={line.lane}>
          <details>
            <summary><Icon name={ICONS[line.lane]} size={16} /><strong>{what(line.lane, line.block)}</strong>{#if line.block.state !== "done"}<span class="state" data-state={line.block.state}>{t(("timeline.state." + line.block.state) as MessageKey)}</span>{/if}<span class="muted when">{t(("timeline.lane." + line.lane) as MessageKey)} · {span(line.block)}</span></summary>
            {@render facts(line.lane, line.block)}
          </details>
        </li>
      {/each}
    </ol>
    {#if lines.length > drawn}<button type="button" class="button" onclick={() => (drawn += PAGE)}>{t("timeline.show_more", lines.length - drawn)}</button>{/if}
  {:else}
    <p class="empty">{t("timeline.nothing")}</p>
  {/if}
  {#each view?.lanes ?? [] as lane (lane.id)}
    {#if lane.begins}<p class="muted begins">{t("timeline.begins", t(("timeline.lane." + lane.id) as MessageKey), formatMoment(lane.begins, language()))}</p>{/if}
  {/each}
</section>

<style>
  .timeline {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
    min-width: 0;
    container-type: inline-size;
  }

  [data-lane="answers"] {
    --lane: var(--color-conversation);
  }

  [data-lane="agents"] {
    --lane: var(--color-agent);
  }

  [data-lane="automations"] {
    --lane: var(--color-automation);
  }

  [data-lane="changes"] {
    --lane: var(--color-file);
  }

  [data-lane="outside"] {
    --lane: var(--color-memory);
  }

  header {
    display: flex;
    flex-wrap: wrap;
    align-items: end;
    gap: var(--space-3);
  }

  header > div {
    flex: 1 1 20rem;
  }

  h2,
  h3,
  p,
  dl,
  dd {
    margin: 0;
  }

  h2 {
    font-size: var(--text-lg);
  }

  h3 {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-width: 0;
    font-size: var(--text-sm);
    font-weight: var(--weight-strong);
  }

  h3 :global(.icon) {
    color: var(--lane);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  fieldset {
    display: flex;
    margin: 0;
    padding: 0.1875rem;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-surface);
  }

  .choice {
    position: relative;
    display: inline-flex;
    align-items: center;
    min-height: 2.25rem;
    padding: 0 var(--space-3);
    border-radius: var(--radius-sm);
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    cursor: pointer;
    transition: background-color var(--motion-fast) var(--ease-standard);
  }

  .choice input {
    position: absolute;
    inset: 0;
    margin: 0;
    opacity: 0;
    cursor: pointer;
  }

  .choice:has(:checked) {
    background: var(--color-surface-raised);
    color: var(--color-text);
    font-weight: var(--weight-strong);
  }

  .choice:has(:focus-visible) {
    outline: 2px solid var(--color-focus);
    outline-offset: 1px;
  }

  .board {
    --names: 11rem;
    position: relative;
    padding: var(--space-3) var(--space-5) var(--space-3) var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  .axis {
    position: relative;
    height: 1.5rem;
    margin-left: var(--names);
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    font-variant-numeric: tabular-nums;
  }

  .axis span {
    position: absolute;
    white-space: nowrap;
    transform: translateX(-50%);
  }

  .axis .now {
    right: 0;
    color: var(--color-accent-text);
    font-weight: var(--weight-strong);
    transform: none;
  }

  .lane {
    display: grid;
    grid-template-columns: var(--names) minmax(0, 1fr);
    align-items: center;
    border-top: 1px solid var(--color-border);
  }

  .count {
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    font-weight: var(--weight-normal);
    font-variant-numeric: tabular-nums;
  }

  .track {
    --height: 1.5rem;
    position: relative;
    height: calc(var(--rows) * (var(--height) + var(--space-1)) + var(--space-4));
    min-height: 3.25rem;
  }

  .mark {
    position: absolute;
    inset-block: 0;
    width: 1px;
    background: var(--color-border);
    opacity: 0.6;
  }

  .block {
    position: absolute;
    top: calc(var(--space-2) + var(--row) * (var(--height) + var(--space-1)));
    height: var(--height);
    min-width: 0.375rem;
    padding: 0;
    border: 1px solid var(--lane);
    border-radius: var(--radius-sm);
    background: color-mix(in oklab, var(--lane) 28%, var(--color-surface));
    color: var(--color-text);
    font: inherit;
    font-size: var(--text-xs);
    text-align: left;
    overflow: hidden;
    cursor: pointer;
  }

  .block span {
    display: block;
    padding: 0 var(--space-2);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .block:hover,
  .block[aria-pressed="true"] {
    background: color-mix(in oklab, var(--lane) 55%, var(--color-surface));
  }

  .block[aria-pressed="true"],
  .block:focus-visible {
    z-index: 2;
    outline: 2px solid var(--color-focus);
    outline-offset: 1px;
  }

  .block[data-state="failed"] {
    border-color: var(--color-danger);
    background: repeating-linear-gradient(135deg, var(--color-danger-soft) 0 4px, color-mix(in oklab, var(--color-danger) 45%, var(--color-surface)) 4px 6px);
  }

  .block[data-state="stopped"],
  .block[data-state="waiting"] {
    border-style: dashed;
    background: var(--color-surface);
  }

  .block[data-state="running"] {
    animation: at-work var(--motion-working) ease-in-out infinite alternate;
  }

  @keyframes at-work {
    to {
      opacity: 0.6;
    }
  }

  .none {
    position: absolute;
    top: 50%;
    left: var(--space-2);
    padding: 0 var(--space-2);
    background: var(--color-surface);
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    transform: translateY(-50%);
  }

  /* « now »: the right edge of every lane */
  .present {
    position: absolute;
    top: 2.25rem;
    right: var(--space-5);
    bottom: var(--space-3);
    width: 2px;
    border-radius: var(--radius-pill);
    background: var(--color-accent);
    pointer-events: none;
  }

  .present::before {
    content: "";
    position: absolute;
    top: -0.1875rem;
    left: 50%;
    width: 0.5rem;
    height: 0.5rem;
    border-radius: var(--radius-pill);
    background: var(--color-accent);
    transform: translateX(-50%);
  }

  .card,
  .lines > li {
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  .card {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-4);
    animation: card-in var(--motion-base) var(--ease-standard) both;
  }

  .card h3 {
    font-size: var(--text-md);
  }

  @keyframes card-in {
    from {
      opacity: 0;
      transform: translateY(var(--motion-rise));
    }
  }

  dl {
    display: grid;
    grid-template-columns: max-content minmax(0, 1fr);
    gap: var(--space-1) var(--space-4);
    font-size: var(--text-sm);
  }

  dt {
    color: var(--color-text-muted);
  }

  .code,
  code {
    font-family: var(--font-mono);
    font-size: var(--text-xs);
    overflow-wrap: anywhere;
  }

  .state[data-state="failed"] {
    color: var(--color-danger);
  }

  .targets {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .leads {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    margin-top: var(--space-2);
  }

  .lines {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  summary {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-1) var(--space-2);
    min-height: var(--target);
    padding: var(--space-2) var(--space-4);
    border-radius: var(--radius-lg);
    cursor: pointer;
    list-style: none;
  }

  summary :global(.icon) {
    color: var(--lane);
  }

  summary strong {
    min-width: 0;
    font-weight: var(--weight-strong);
    overflow-wrap: anywhere;
  }

  .when {
    margin-left: auto;
    font-variant-numeric: tabular-nums;
  }

  details > :global(:not(summary)) {
    margin-inline: var(--space-4);
  }

  details[open] {
    padding-bottom: var(--space-4);
  }

  .problem {
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-danger);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }

  /* the width of the screen beside the menus, not that of the window: a tablet has a wide window and a narrow journal */
  @container (max-width: 40rem) {
    .board {
      --names: 0rem;
    }

    /* one mark in two: their names would touch */
    .axis span:nth-child(even):not(.now) {
      display: none;
    }

    .lane {
      grid-template-columns: minmax(0, 1fr);
      padding-top: var(--space-2);
    }

    .when {
      margin-left: 0;
      flex-basis: 100%;
    }
  }
</style>
