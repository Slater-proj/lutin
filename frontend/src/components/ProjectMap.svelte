<script lang="ts">
  // The Map tab of a project (2.2, ADR 0038): the tree of summaries of its conversations, written while Lutin rests, its state (off by default, paused,
  // on), « run now », and « regenerate » per node. Each node shows where it comes from and whether it is up to date.
  import { api, ApiError } from "../lib/api";
  import { t } from "../lib/messages";
  import { buildTree, conversationOf, rangeOf, type MapBranch, type MapView } from "../lib/project_map";

  let { id, name, canConfigure }: { id: string; name: string; canConfigure: boolean } = $props();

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

  const load = (): Promise<void> => act(async () => void (view = await api<MapView>("GET", base)));
  const setState = (state: MapView["state"]): Promise<void> => act(async () => void (view = await api<MapView>("PUT", `${base}/state`, { state })));
  const runNow = (): Promise<void> =>
    act(async () => {
      const answer = await api<{ started: boolean }>("POST", `${base}/run`, {});
      notice = t(answer.started ? "projectmap.run_started" : "projectmap.run_not_here");
    });
  const regenerate = (node: string): Promise<void> =>
    act(async () => {
      view = await api<MapView>("POST", `${base}/nodes/${encodeURIComponent(node)}/regenerate`, {});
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
      <button type="button" class="button quiet" disabled={busy} onclick={() => regenerate(item.node.id)}>{t("projectmap.regenerate")}<span class="visually-hidden"> : {item.node.title || item.node.id}</span></button>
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

<details class="map" ontoggle={(event) => (event.currentTarget as HTMLDetailsElement).open && !view && void load()}>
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
      <ul class="tree" aria-label={t("projectmap.title")}>{#each roots as root (root.node.id)}{@render branch(root)}{/each}</ul>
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
    background: var(--color-bg-subtle, transparent);
    color: var(--color-text-muted);
  }

  .badge.stale {
    color: var(--color-accent-text);
  }

  p {
    margin: 0;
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
