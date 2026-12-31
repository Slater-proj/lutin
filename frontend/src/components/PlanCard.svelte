<script lang="ts">
  // The plan Lutin proposes before the work (ADR 0032): its steps, and three ways on — approve and go, edit then approve, refuse. Approved, the
  // steps become the task list and the next message is sent at once, so the work starts without another click. Read again when `tick` moves.
  // `waiting`: an answer is being written, here or in another conversation. The work could not start: the plan is approved after it.
  import { api, ApiError } from "../lib/api";
  import { editedSteps } from "../lib/plan";
  import type { Structure } from "../lib/structured_plan";
  import FoldNote from "./FoldNote.svelte";
  import PlanProgress from "./PlanProgress.svelte";
  import { t } from "../lib/messages";

  // Once approved, or when the model made its own, one line follows it instead (PlanProgress).
  let { conversation, tick, waiting, onapproved, onmore, ongoon }: { conversation: string; tick: number; waiting: boolean; onapproved: (conversation: string) => void; onmore: () => void; ongoon?: (() => void) | undefined } = $props();

  type Plan = { proposal: string[] | null; approved: string[] | null; structure?: Structure };
  let open = $state(true);
  let plan = $state<Plan | null>(null);
  let editing = $state(false);
  let text = $state("");
  let busy = $state(false);
  let problem = $state("");

  let sequence = 0;
  async function load(id: string): Promise<void> {
    const mine = ++sequence;
    const answer = await api<Plan>("GET", `/conversations/${encodeURIComponent(id)}/plan`).catch(() => null);
    if (mine !== sequence || !answer) return; // not read: what is on screen stays
    if (JSON.stringify(answer.proposal) !== JSON.stringify(plan?.proposal ?? null)) (editing = false), (open = true); // the same plan: what the person changes in it stays, folded or not
    plan = answer;
  }

  $effect(() => {
    void tick;
    void load(conversation);
  });

  async function decide(decision: "approve" | "refuse", steps?: string[]): Promise<void> {
    if (busy || (waiting && decision === "approve")) return;
    busy = true;
    problem = "";
    const asked = conversation; // the work starts in this one, even when another is opened before the server has answered
    try {
      plan = await api<Plan>("POST", `/conversations/${encodeURIComponent(asked)}/plan`, steps ? { decision, steps } : { decision });
      editing = false;
      if (decision === "approve") onapproved(asked);
    } catch (cause) {
      problem = cause instanceof ApiError && cause.message ? cause.message : t("error.generic", String(cause));
    }
    busy = false;
  }

  function startEditing(): void {
    text = (plan?.proposal ?? []).join("\n");
    editing = true;
  }

  const edited = $derived(editedSteps(text));
</script>

{#if plan?.proposal}
  <section class="plan" class:open aria-labelledby="plan-title">
    <div class="line head">
      <h2 id="plan-title">{t("plan.title")}</h2>
      <FoldNote bind:open controls="plan-body" />
    </div>
    <div id="plan-body" class="body" hidden={!open}>
    <p class="muted">{t("plan.help")}</p>
    {#if editing}
      <label class="edit">
        <span>{t("plan.edit_help")}</span>
        <textarea rows={Math.min(12, Math.max(3, edited.length + 1))} bind:value={text}></textarea>
      </label>
      {#if edited.length > 12}<p class="problem" role="alert">{t("plan.too_many")}</p>{/if}
      <div class="line">
        <button type="button" class="button primary" disabled={busy || waiting || !edited.length || edited.length > 12} onclick={() => decide("approve", edited)}>{t("plan.approve_edited")}</button>
        <button type="button" class="button" disabled={busy} onclick={() => (editing = false)}>{t("chat.cancel")}</button>
      </div>
    {:else}
      <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
      <ol tabindex="0">
        {#each plan.proposal as step, index (index)}<li>{step}</li>{/each}
      </ol>
      <div class="line">
        <button type="button" class="button primary" disabled={busy || waiting} onclick={() => decide("approve")}>{t("plan.approve")}</button>
        <button type="button" class="button" disabled={busy} onclick={startEditing}>{t("plan.edit")}</button>
        <button type="button" class="button quiet" disabled={busy} onclick={() => decide("refuse")}>{t("plan.refuse")}</button>
      </div>
    {/if}
    {#if waiting}<p class="muted" role="status">{t("plan.waiting")}</p>{/if}
    </div>
    {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  </section>
{:else if plan?.structure}
  <PlanProgress {conversation} structure={plan.structure} running={waiting} {onmore} {ongoon} />
{/if}

<style>
  .body {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    min-height: 0;
  }

  .body > p,
  .body > .line {
    flex: none;
  }

  .body[hidden] {
    display: none;
  }

  .head {
    justify-content: space-between;
  }

  .plan {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--color-accent);
    border-radius: var(--radius-md);
    background: var(--color-surface);
  }

  .plan.open {
    min-height: 13rem; /* the steps scroll, the buttons stay in sight */
  }

  .plan:not(.open) {
    flex: none;
  }

  h2 {
    margin: 0;
    font-size: var(--text-md);
  }

  ol {
    margin: 0;
    padding-left: var(--space-5);
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    min-height: 0;
    overflow-y: auto;
  }

  ol li {
    flex: none;
  }

  .line {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  .edit {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    font-size: var(--text-sm);
  }

  textarea {
    font: inherit;
    width: 100%;
    resize: vertical;
  }

  .muted {
    margin: 0;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .problem {
    margin: 0;
    color: var(--color-danger);
  }
</style>
