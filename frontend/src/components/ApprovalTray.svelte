<script lang="ts">
  // The one queue of what waits for the person (3.0, C.1), opened from the trust strip on any screen: each approval asked by a conversation, a task or a
  // mission, with everything needed to decide (what, the detail, the change, why), answered here or in its conversation. The words and the answers are
  // the ones of the card of the chat; the server checks each answer.
  import { Popover } from "bits-ui";
  import { onMount, type Snippet } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { queueOf, waitingCount } from "../lib/approval_queue";
  import { t } from "../lib/messages";
  import { may } from "../lib/rights.svelte";
  import { approvalOf, type Approval } from "../lib/turn";
  import type { Status } from "../lib/types";
  import Diff from "./Diff.svelte";
  import Icon from "./Icon.svelte";

  let { status, nodeWaiting, triggerClass, trigger }: {
    status: Status | null;
    /** What another machine asks this one: answered in Settings, said here too. */
    nodeWaiting: number;
    triggerClass: string;
    trigger: Snippet<[number]>;
  } = $props();

  let open = $state(false);
  let cards = $state(new Map<string, Approval[]>());
  let busy = $state("");
  let problem = $state("");
  const ids = $derived(status?.pending_approvals ?? []);
  const queue = $derived(queueOf(ids, cards, status?.turns ?? []));
  const count = $derived(waitingCount(ids, cards) + nodeWaiting);

  async function read(wanted: readonly string[]): Promise<void> {
    const answers = await Promise.all(
      wanted.map(async (id) => {
        const answer = await api<{ approvals: Parameters<typeof approvalOf>[0][] }>("GET", `/conversations/${encodeURIComponent(id)}/approvals`).catch(() => null);
        return [id, answer?.approvals.map(approvalOf)] as const;
      }),
    );
    cards = new Map(answers.flatMap(([id, list]) => (list ? [[id, list] as [string, Approval[]]] : [])));
  }

  // Read when the list of who waits changes, and at each opening: a card answered elsewhere is gone, a new one is there.
  const asked = $derived(ids.join(","));
  $effect(() => {
    void read(asked ? asked.split(",") : []);
  });

  async function answer(approval: Approval, approved: boolean, remember: "once" | "chat" | "always" = "once"): Promise<void> {
    if (busy) return;
    busy = approval.id;
    problem = "";
    try {
      await api("POST", "/approvals/" + encodeURIComponent(approval.id), { approved, remember });
    } catch (cause) {
      // answered elsewhere, or its fifteen minutes are over: the queue is read again and shows what is true
      problem = cause instanceof ApiError && cause.message ? cause.message : t("error.unreachable");
    }
    await read(ids);
    dispatchEvent(new Event("lutin-status"));
    busy = "";
  }

  onMount(() => {
    const onAsk = (): void => void (open = true); // the command bar
    addEventListener("lutin-open-queue", onAsk);
    return () => removeEventListener("lutin-open-queue", onAsk);
  });
</script>

<Popover.Root bind:open onOpenChange={(now) => { problem = ""; if (now) void read(ids); }}>
  <Popover.Trigger class={triggerClass} title={count ? t("trust.waiting_hint") : t("trust.waiting_none")}>{@render trigger(count)}</Popover.Trigger>
  <Popover.Portal>
    <Popover.Content class="approval-tray" sideOffset={8} collisionPadding={8} aria-label={t("trust.queue")}>
      <p class="tray-head"><Icon name="shield" size={16} /><strong>{t("trust.queue")}</strong><span role="status">{count ? t("trust.waiting_count", count) : t("trust.waiting_none")}</span></p>
      {#if problem}<p class="tray-problem" role="alert">{problem}</p>{/if}
      {#each queue as item (item.approval.id)}
        <article class="tray-item" aria-label={item.approval.title}>
          <p class="tray-who">{t(("trust.asked_by_" + item.holder) as "trust.asked_by_task", item.name || t("palette.untitled"))}</p>
          <p class="tray-title">{item.approval.title}</p>
          {#if item.approval.detail}<p class="tray-detail">{item.approval.detail}</p>{/if}
          {#if item.approval.diff}<pre class="tray-diff"><Diff text={item.approval.diff} /></pre>{/if}
          {#if item.approval.reason}<p class="tray-reason">{item.approval.reason}</p>{/if}
          <div class="tray-actions">
            <a class="button quiet" href={"#/chat/" + item.conversation} onclick={() => (open = false)}>{t("trust.open")}</a>
            <button type="button" class="button danger" disabled={busy !== ""} onclick={() => answer(item.approval, false)}>{t("approval.refuse")}</button>
            {#if item.approval.canRemember}
              <button type="button" class="button" disabled={busy !== ""} onclick={() => answer(item.approval, true, "chat")}>{t("approval.chat")}</button>
              {#if may()}<button type="button" class="button" disabled={busy !== ""} onclick={() => answer(item.approval, true, "always")}>{t("approval.always")}</button>{/if}
            {/if}
            <button type="button" class="button primary" disabled={busy !== ""} onclick={() => answer(item.approval, true)}>{item.approval.canRemember ? t("approval.once") : t("approval.approve")}</button>
          </div>
        </article>
      {/each}
      {#if nodeWaiting > 0}
        <p class="tray-item"><a href="#/machines/lending" onclick={() => (open = false)}>{t("nav.waiting", nodeWaiting)}</a> · {t("trust.other_machine")}</p>
      {/if}
      {#if count === 0}<p class="tray-none">{t("trust.nothing")}</p>{/if}
    </Popover.Content>
  </Popover.Portal>
</Popover.Root>

<style>
  /* Drawn at the end of the page (a portal): the rules cannot be scoped to this component, their names are the tray's own. */
  :global(.approval-tray) {
    z-index: 30;
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    width: min(32rem, calc(100vw - var(--space-4)));
    max-height: min(40rem, 80vh);
    padding: var(--space-3);
    overflow-y: auto;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    box-shadow: var(--shadow-3);
    outline: none;
    animation: menu-in var(--motion-fast) var(--ease-standard) both;
  }

  :global(.approval-tray p) {
    margin: 0;
  }

  :global(.tray-head) {
    display: flex;
    align-items: center;
    gap: var(--space-2);
  }

  :global(.tray-head span[role="status"]) {
    margin-left: auto;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  :global(.tray-item) {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    padding: var(--space-3);
    border: 1px solid var(--color-waiting);
    border-radius: var(--radius-md);
    background: var(--color-bg);
  }

  :global(.tray-who),
  :global(.tray-reason),
  :global(.tray-none) {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  :global(.tray-title) {
    font-weight: var(--weight-strong);
    overflow-wrap: anywhere;
  }

  :global(.tray-detail) {
    max-height: 10rem;
    overflow-y: auto;
    font-family: var(--font-mono);
    font-size: var(--text-sm);
    overflow-wrap: anywhere;
    white-space: pre-wrap;
  }

  :global(.tray-diff) {
    max-height: 14rem;
    margin: 0;
    overflow: auto;
  }

  :global(.tray-actions) {
    display: flex;
    flex-wrap: wrap;
    justify-content: flex-end;
    gap: var(--space-2);
    margin-top: var(--space-1);
  }

  :global(.tray-actions a) {
    margin-right: auto;
  }

  :global(.tray-problem) {
    color: var(--color-danger);
    font-size: var(--text-sm);
  }
</style>
