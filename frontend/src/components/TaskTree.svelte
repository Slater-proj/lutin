<script lang="ts">
  // The task tree (V2 RUNTIME-007), a part of the task centre (#/agents/overview): the nodes of GET /task-tree nested under their parents, each with its
  // state in words, its attempts against its budget, what it waits for, the progress of what is under it and, when opened, its history (GET
  // /task-tree/{id}, read only then). Reading only: starting, pausing and cancelling a goal are in the goals part, a task of the tree is steered
  // through the API. Read again every 3 s while a node is at work, every 15 s otherwise.
  import { onDestroy, onMount } from "svelte";
  import { api } from "../lib/api";
  import { t, type MessageKey } from "../lib/messages";
  import { explainError } from "../lib/session_rights";
  import { shownMoment } from "../lib/tasks";
  import { attemptsOf, counts, eventLine, nest, titleOf, treeDelay, type Branch, type TreeEvent, type TreeNode } from "../lib/task_tree";

  type Listing = { available: boolean; notice: string; states: string[]; nodes: TreeNode[]; runnable: string[] };

  let data = $state<Listing | null>(null);
  let problem = $state("");
  let histories = $state<Record<string, TreeEvent[] | "loading" | "failed">>({});
  let timer: ReturnType<typeof setTimeout> | undefined;
  let left = false; // the screen was closed: a reading still on its way sets no new timer

  const roots = $derived(nest(data?.nodes ?? []));
  const total = $derived(counts(data?.nodes ?? []));

  async function load(): Promise<void> {
    clearTimeout(timer);
    try {
      data = await api<Listing>("GET", "/task-tree");
      problem = "";
    } catch (cause) {
      problem = explainError(cause);
    }
    if (left) return;
    timer = setTimeout(() => void load(), treeDelay(data?.nodes ?? []));
  }

  async function opened(node: TreeNode, event: Event): Promise<void> {
    if (!(event.currentTarget as HTMLDetailsElement).open) return;
    histories[node.id] = "loading";
    try {
      histories[node.id] = (await api<{ history: TreeEvent[] }>("GET", "/task-tree/" + encodeURIComponent(node.id))).history;
    } catch (cause) {
      histories[node.id] = "failed"; // said in place, instead of « Loading » for ever
      problem = explainError(cause);
    }
  }

  const eventsOf = (id: string): TreeEvent[] => {
    const known = histories[id];
    return Array.isArray(known) ? known : [];
  };
  const stateWord = (value: string): string => (value ? t(("tstate." + value) as MessageKey) : "");
  const names = (ids: string[]): string => ids.map((id) => titleOf(id, data?.nodes ?? [])).join(", ");

  function describe(event: TreeEvent): string {
    const line = eventLine(event);
    const [a = "", b = "", c = ""] = line.values;
    if (line.key === "state") return t("ttree.event.state", stateWord(a), stateWord(b));
    if (line.key === "attempt_started") return t("ttree.event.attempt_started", a, b || "?");
    if (line.key === "attempt_failed") return t("ttree.event.attempt_failed", a, b || "?", c);
    if (line.key === "edited") return t("ttree.event.edited", a);
    return t(("ttree.event." + line.key) as MessageKey, a);
  }

  onMount(() => void load());
  onDestroy(() => {
    left = true;
    clearTimeout(timer);
  });
</script>

{#snippet branch(item: Branch)}
  {@const node = item.node}
  {@const attempts = attemptsOf(node)}
  {@const name = node.title || node.goal || node.id}
  <li class="node">
    <p class="line">
      <strong>{name}</strong>
      <span class="tag">{stateWord(node.state)}</span>
      {#if node.kind === "goal"}<a class="tag" href="#/agents/goals">{t("ttree.kind.goal")}</a>{/if}
      {#if data?.runnable.includes(node.id)}<span class="tag">{t("ttree.runnable")}</span>{/if}
    </p>
    <p class="muted">
      {#if attempts.of !== null}{t("ttree.attempts", attempts.made, attempts.of)}{:else}{t("ttree.attempts_alone", attempts.made)}{/if}{#if node.budget.hours}{" "}· {t("ttree.hours", node.budget.hours)}{/if}{#if node.progress.total}{" "}· {t("ttree.progress", node.progress.done, node.progress.total)}{/if}
    </p>
    {#if node.waiting_for.length}<p class="muted">{t("ttree.waits_for", names(node.waiting_for))}</p>{:else if node.depends.length}<p class="muted">{t("ttree.depends_met", names(node.depends))}</p>{/if}
    {#if node.reason}<p class="muted">{node.reason}</p>{/if}
    {#if node.result}<p class="muted">{t("ttree.result", node.result)}</p>{/if}
    <details ontoggle={(event) => opened(node, event)}>
      <summary>{t("ttree.history")}<span class="visually-hidden"> : {name}</span></summary>
      {#if histories[node.id] === "failed"}
        <p class="problem">{t("ttree.history_failed")}</p>
      {:else if histories[node.id] === "loading" || histories[node.id] === undefined}
        <p class="muted">{t("diag.loading")}</p>
      {:else}
        <ol class="events">
          {#each eventsOf(node.id) as event (event.id)}
            <li><span class="muted">{shownMoment(event.time)}</span> · {describe(event)}</li>
          {/each}
        </ol>
      {/if}
    </details>
    {#if item.children.length}
      <ul class="tree" aria-label={t("ttree.under", name)}>
        {#each item.children as child (child.node.id)}{@render branch(child)}{/each}
      </ul>
    {/if}
  </li>
{/snippet}

{#if problem || (data && (data.nodes.length > 0 || (!data.available && data.notice)))}
<section class="ttree" aria-labelledby="ttree-title">
  <h3 id="ttree-title">{t("ttree.title")}</h3>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if data === null}{:else if !data.available && data.notice}
    <p class="muted" role="status">{data.notice}</p>
  {:else}
    <p class="muted" role="status">{t("ttree.summary", total.total, total.working)}</p>
    <ul class="tree root" aria-label={t("ttree.title")}>
      {#each roots as item (item.node.id)}{@render branch(item)}{/each}
    </ul>
  {/if}
</section>
{/if}

<style>
  .ttree {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  h3,
  p {
    margin: 0;
  }

  h3 {
    margin-top: var(--space-3);
    font-size: var(--text-md);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .problem {
    color: var(--color-danger);
  }

  .tree {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .tree .tree {
    margin-top: var(--space-2);
    padding-left: var(--space-4);
    border-left: 2px solid var(--color-border-strong);
  }

  .node {
    position: relative;
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-bg);
  }

  .line {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .tag {
    padding: 0 var(--space-2);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
    font-size: var(--text-xs);
    font-weight: 600;
  }

  a.tag {
    color: var(--color-accent-text);
  }

  details {
    font-size: var(--text-sm);
  }

  summary {
    min-height: var(--target);
    display: inline-flex;
    align-items: center;
    color: var(--color-accent-text);
    cursor: pointer;
  }

  .events {
    margin: 0;
    padding-left: var(--space-5);
  }
</style>
