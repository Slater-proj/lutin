<script lang="ts">
  // The Map tab of a project (2.2, ADR 0038): the tree of summaries of its conversations, written while Lutin rests, its state (off by default, paused,
  // on), « run now », and « regenerate » per node. Each node shows where it comes from and whether it is up to date.
  import { api, ApiError } from "../lib/api";
  import { t } from "../lib/messages";
  import { buildTree, conversationOf, rangeOf, type MapBranch, type MapNode, type MapView } from "../lib/project_map";
  import { freshlyWritten, type Star } from "../lib/constellation";
  import type { SourceRef } from "../lib/sources";
  import MapConstellation from "./MapConstellation.svelte";
  import SourceChips from "./SourceChips.svelte";
  import SourcePanel from "./SourcePanel.svelte";

  // `shown`: the address asked for this map (#/projects/map, the « Map » button of a project, the conversation tools): it opens unfolded, in view
  let { id, name, canConfigure, shown = false }: { id: string; name: string; canConfigure: boolean; shown?: boolean } = $props();
  let mapBox: HTMLDetailsElement | null = $state(null);

  $effect(() => {
    if (!shown || !mapBox) return;
    mapBox.open = true;
    requestAnimationFrame(() => mapBox?.scrollIntoView({ block: "start" }));
  });

  let view = $state<MapView | null>(null);
  let busy = $state(false);
  let notice = $state("");
  let problem = $state("");
  const LABELS = { off: "projectmap.state_off", paused: "projectmap.state_paused", on: "projectmap.state_on" } as const;
  const roots = $derived(view ? buildTree(view.nodes) : []);
  const base = $derived(`/projects/${encodeURIComponent(id)}/map`);

  async function act(action: () => Promise<void>): Promise<void> {
    busy = true;
    problem = "";
    try {
      await action();
    } catch (cause) {
      problem = cause instanceof ApiError ? cause.message || t("error.generic", cause.code) : t("error.generic", String(cause));
    }
    busy = false;
  }

  // A star blooms when its summary was written since the last reading of this open map (never at the first one).
  let written: Map<string, string> | null = null;
  let bloomed = $state(new Set<string>());
  let display = $state<"stars" | "list">("stars");
  let open = $state(false);
  let chosen = $state<MapNode | null>(null);
  let source = $state<SourceRef | null>(null);
  let sourceChip: HTMLElement | null = null;
  const POLL_MS = 8000; // while summaries are being written: read the map again, nothing moves in between

  function show(next: MapView): void {
    bloomed = freshlyWritten(written, next.nodes);
    written = new Map(next.nodes.map((node) => [node.id, node.updated]));
    view = next;
    if (!next.pending) notice = ""; // « started », « will be written again »: said while the work waits, not after it
    if (chosen) chosen = next.nodes.find((node) => node.id === chosen!.id) ?? null;
  }

  const load = (): Promise<void> => act(async () => show(await api<MapView>("GET", base)));

  $effect(() => {
    // « run now » also works while the map is paused: follow it then too
    if (!open || !view || view.state === "off" || !view.pending) return;
    const timer = setTimeout(() => void load(), POLL_MS);
    return () => clearTimeout(timer);
  });

  // the centre before the project's own summary is written has no node: it says so instead of doing nothing
  let centrePending = $state(false);
  function choose(star: Star): void {
    chosen = star.node;
    centrePending = star.node === null;
  }

  /** The sources of a node: the conversations and message ranges it was written from. */
  const sourcesOf = (node: MapNode): SourceRef[] => node.sources.map((item) => ({ id: "conv:" + item.conversation, from: item.first, to: item.last }));

  function openSource(ref: SourceRef): void {
    sourceChip = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    source = ref;
  }

  function closeSource(): void {
    source = null;
    sourceChip?.focus();
    sourceChip = null;
  }
  const setState = (state: MapView["state"]): Promise<void> => act(async () => show(await api<MapView>("PUT", `${base}/state`, { state })));
  const runNow = (): Promise<void> =>
    act(async () => {
      const answer = await api<{ started: boolean }>("POST", `${base}/run`, {});
      notice = t(answer.started ? "projectmap.run_started" : "projectmap.run_not_here");
    });
  const regenerate = (node: string): Promise<void> =>
    act(async () => {
      show(await api<MapView>("POST", `${base}/nodes/${encodeURIComponent(node)}/regenerate`, {}));
      notice = t("projectmap.regenerating");
    });
</script>

{#snippet branch(item: MapBranch)}
  {@const conversation = conversationOf(item.node)}
  {@const range = rangeOf(item.node)}
  <li class="node" data-level={item.node.level}>
    <p class="head">
      <strong>{item.node.title || item.node.id}</strong>
      <span class="badge" class:stale={!item.node.fresh}>{t(item.node.fresh ? "projectmap.fresh" : "projectmap.stale")}</span>
      {#if range}<span class="muted">{t("projectmap.messages", range[0], range[1])}</span>{/if}
      {#if conversation}<a href={"#/chat/" + conversation}>{t("projectmap.open")}<span class="visually-hidden"> : {item.node.title}</span></a>{/if}
      <button type="button" class="button quiet" disabled={busy || view?.state === "off"} onclick={() => regenerate(item.node.id)}>{t("projectmap.regenerate")}<span class="visually-hidden"> : {item.node.title || item.node.id}</span></button>
    </p>
    {#if item.node.summary}<p class="summary">{item.node.summary}</p>{/if}
    {#if item.children.length}
      <details open={item.node.level !== "conversation"}>
        <summary>{t("projectmap.children", item.children.length)}</summary>
        <ul>{#each item.children as child (child.node.id)}{@render branch(child)}{/each}</ul>
      </details>
    {/if}
  </li>
{/snippet}

<details class="map" id={"project-map-" + id} bind:this={mapBox} ontoggle={(event) => { open = (event.currentTarget as HTMLDetailsElement).open; if (open && !view) void load(); }}>
  <summary>{t("projectmap.title")}<span class="visually-hidden"> {name}</span></summary>
  <p class="muted">{t("projectmap.intro")}</p>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if notice}<p class="notice" role="status">{notice}</p>{/if}
  {#if view}
    <div class="line">
      <fieldset class="state" disabled={busy || !canConfigure}>
        <legend>{t("projectmap.state")}</legend>
        {#each ["off", "paused", "on"] as const as state (state)}
          <label><input type="radio" name={"map-state-" + id} checked={view.state === state} onchange={() => setState(state)} />{t(LABELS[state])}</label>
        {/each}
      </fieldset>
      <p class="muted" role="status">{view.pending ? t("projectmap.pending", view.pending) : t("projectmap.done")}</p>
      <button type="button" class="button" disabled={busy || view.state === "off" || !view.pending} onclick={runNow}>{t("projectmap.run")}</button>
      <button type="button" class="button quiet" disabled={busy} onclick={load}>{t("projectmap.reload")}</button>
    </div>
    {#if roots.length}
      <fieldset class="display">
        <legend class="visually-hidden">{t("projectmap.display")}</legend>
        <label><input type="radio" name={"map-display-" + id} value="stars" bind:group={display} />{t("projectmap.display_stars")}</label>
        <label><input type="radio" name={"map-display-" + id} value="list" bind:group={display} />{t("projectmap.display_list")}</label>
      </fieldset>
      <div class="body">
        {#if display === "stars"}
          <MapConstellation nodes={view.nodes} title={name} {bloomed} selected={chosen?.id ?? ""} onopen={choose} />
          {#if chosen}
            {@const range = rangeOf(chosen)}
            {@const conversation = conversationOf(chosen)}
            <section class="node-card" aria-labelledby={"map-chosen-" + id}>
              <p class="head">
                <strong id={"map-chosen-" + id}>{chosen.title || chosen.id}</strong>
                <span class="badge" class:stale={!chosen.fresh}>{t(chosen.fresh ? "projectmap.fresh" : "projectmap.stale")}</span>
                {#if range}<span class="muted">{t("projectmap.messages", range[0], range[1])}</span>{/if}
              </p>
              {#if chosen.summary}<p class="summary">{chosen.summary}</p>{/if}
              <SourceChips refs={sourcesOf(chosen)} onopen={openSource} />
              <p class="head">
                {#if conversation}<a href={"#/chat/" + conversation}>{t("projectmap.open")}</a>{/if}
                <button type="button" class="button quiet" disabled={busy || view?.state === "off"} onclick={() => regenerate(chosen!.id)}>{t("projectmap.regenerate")}</button>
                <button type="button" class="button quiet" onclick={() => (chosen = null)}>{t("projectmap.close")}</button>
              </p>
            </section>
          {:else if centrePending}
            <p class="muted" role="status">{t("projectmap.centre_pending")}</p>
          {/if}
        {:else}
          <ul class="tree" aria-label={t("projectmap.title")}>{#each roots as root (root.node.id)}{@render branch(root)}{/each}</ul>
        {/if}
        {#if source}
          {#key source.id + ":" + (source.from ?? "") + ":" + (source.to ?? "")}
            <SourcePanel {source} conversation="" onclose={closeSource} />
          {/key}
        {/if}
      </div>
    {:else}
      <p class="muted">{t("projectmap.empty")}</p>
    {/if}
  {:else if !problem}
    <p class="muted" role="status">{t("projectmap.loading")}</p>
  {/if}
</details>

<style>
  .map {
    flex-basis: 100%;
    font-size: var(--text-sm);
  }

  summary {
    min-height: var(--target);
    display: inline-flex;
    align-items: center;
    color: var(--color-accent-text);
    cursor: pointer;
  }

  .map > :not(summary) {
    margin-top: var(--space-2);
  }

  .line,
  .head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .state {
    display: flex;
    gap: var(--space-3);
    margin: 0;
    padding: var(--space-1) var(--space-2);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
  }

  .state label {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    min-height: var(--target);
  }

  .tree,
  .tree ul {
    margin: 0;
    padding-left: var(--space-4);
    list-style: none;
  }

  .tree {
    padding-left: 0;
  }

  .node {
    margin-top: var(--space-2);
    padding-left: var(--space-2);
    border-left: 2px solid var(--color-border);
  }

  .summary {
    color: var(--color-text);
  }

  .badge {
    padding: 0 var(--space-2);
    border-radius: var(--radius-md);
    background: var(--color-surface-raised);
    color: var(--color-text-muted);
  }

  .badge.stale {
    color: var(--color-accent-text);
  }

  p {
    margin: 0;
  }

  .display {
    display: flex;
    gap: var(--space-3);
    margin: 0;
    padding: 0;
    border: 0;
  }

  .display label {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    min-height: var(--target);
  }

  .body {
    position: relative; /* the passage of a source opens over its right side */
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    min-height: 24rem;
  }

  .node-card {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    box-shadow: var(--shadow-1);
  }

  .muted {
    color: var(--color-text-muted);
  }

  .notice {
    color: var(--color-accent-text);
  }

  .problem {
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-danger);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }
</style>
