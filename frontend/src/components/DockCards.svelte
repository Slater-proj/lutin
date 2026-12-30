<script lang="ts">
  // What the dock shows above the field when Lutin waits for the person: the check of an answer against the web, and the approval it asks before it acts.
  import { may } from "../lib/rights.svelte";
  import Diff from "./Diff.svelte";
  import { t } from "../lib/messages";
  import type { Approval, LiveTurn } from "../lib/turn";
  import type { SourceCheck } from "../lib/types";
  import { approvalKey, takesFocus } from "../lib/approval_keys";

  let {
    verify,
    shownLive,
    elsewhere,
    waitingCards,
    where,
    draft = "",
    onclose,
    onanswer,
  }: {
    verify: SourceCheck | null;
    shownLive: LiveTurn | null;
    elsewhere: boolean; // an answer is written by another page of this conversation
    waitingCards: Approval[]; // the cards that answer waits for, read again from the server
    where: string; // the machine that holds the conversation: "" for this one
    draft?: string; // the message being written: a card that appears never takes the focus from it
    onclose: () => void;
    onanswer: (approved: boolean, remember?: "once" | "chat" | "always", restore?: boolean) => Promise<void>;
  } = $props();

  // The card arrives: it takes the focus unless a message is being written, and from then on Y / O / N answer it while the focus is in it
  // (lib/approval_keys.ts). Read once, when the card appears: a card that waits does not jump at the person later.
  function arrive(card: HTMLElement): void {
    card.dataset.shownAt = String(performance.now());
    if (takesFocus(draft)) card.focus({ preventScroll: true });
  }

  function onCardKey(event: KeyboardEvent): void {
    const card = event.currentTarget as HTMLElement;
    const answer = approvalKey(event, performance.now() - Number(card.dataset.shownAt ?? 0));
    if (answer === null) return;
    event.preventDefault();
    event.stopPropagation();
    void onanswer(answer === "approve"); // « once » or « refuse », never a « yes » kept for later
  }
</script>

{#snippet approvalCard(approval: Approval, suspended: boolean)}
  <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
  <div class="card approval" role="group" aria-label={t("approval.heading")} aria-describedby="approval-keys" tabindex="-1" use:arrive onkeydown={onCardKey}>
    <p class="card-head">{t("approval.heading")}</p>
    <p class="card-title">{approval.title}</p>
    {#if approval.detail}<p class="pre">{approval.detail}</p>{/if}
    {#if approval.diff}<pre><Diff text={approval.diff} /></pre>{/if}
    {#if approval.reason}<p class="hint">{approval.reason}</p>{/if}
    <div class="actions">
      <button type="button" class="button primary" aria-keyshortcuts="Y O" onclick={() => onanswer(true)}>{approval.canRemember && !where ? t("approval.once") : t("approval.approve")}</button>
      {#if approval.canRemember && !where}
        <button type="button" class="button" onclick={() => onanswer(true, "chat")}>{t("approval.chat")}</button>
        <!-- a permanent rule is the configurator's (POST /turns/{id}/approval refuses « always » to anyone else) -->
        {#if may()}<button type="button" class="button" onclick={() => onanswer(true, "always")}>{t("approval.always")}</button>{/if}
      {/if}
      {#if suspended}<button type="button" class="button" onclick={() => onanswer(true, "once", true)}>{t("approval.restore")}</button>{/if}
      <button type="button" class="button danger" aria-keyshortcuts="N" onclick={() => onanswer(false)}>{t("approval.refuse")}</button>
    </div>
    <p class="keys" id="approval-keys">{t("approval.keys_label")} <kbd>{t("approval.key_yes")}</kbd> {t("approval.key_yes_does")} · <kbd>{t("approval.key_no")}</kbd> {t("approval.key_no_does")}</p>
  </div>
{/snippet}

{#if verify}
  <section class="verify card" aria-labelledby="verify-title">
    <p class="card-head" id="verify-title">{t("verify.title", verify.query)} <button type="button" class="link" onclick={onclose}>{t("verify.close")}</button></p>
    <p class="hint">{t("verify.help")}</p>
    {#if verify.removed.length}<p class="hint">{t("verify.removed", verify.removed.join(", "))}</p>{/if}
    {#if verify.results.length === 0}<p class="hint">{verify.reasons.join(" ; ") || t("olib.none")}</p>{/if}
    <ul>{#each verify.results as result (result.url)}<li><a href={result.url} target="_blank" rel="noopener noreferrer">{result.title}</a> <span class="hint">{result.domain}</span><br />{result.extract}</li>{/each}</ul>
  </section>
{/if}
{#if shownLive?.autoApprovalSuspended}<p class="hint">{t("approval.suspended", shownLive.autoApprovalSuspended)}</p>{/if}
{#if shownLive?.approval}
  {#key shownLive.approval.id}{@render approvalCard(shownLive.approval, !!shownLive.autoApprovalSuspended)}{/key}
{:else if elsewhere && waitingCards.length}
  {#key waitingCards[0].id}{@render approvalCard(waitingCards[0], !!waitingCards[0].suspended)}{/key}
{/if}

<style>
  .link {
    min-height: 2rem;
    padding: 0 var(--space-2);
    border: 0;
    background: transparent;
    color: var(--color-accent-text);
    font-weight: 650;
    text-decoration: underline;
    cursor: pointer;
  }

  .hint {
    max-width: var(--chat-width);
    margin: var(--space-3) auto 0;
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-warning-soft);
    font-size: var(--text-sm);
  }

  .hint {
    max-width: none;
    margin: 0;
  }

  .card {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-4);
    border: 1px solid var(--color-accent);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    box-shadow: var(--shadow-raised);
  }

  /* The approval rises from the field of the message, where the person is: a short spring, then still. */
  .approval {
    animation: rise-up var(--motion-slow) var(--ease-spring) both;
  }

  .approval:focus {
    outline: 2px solid var(--color-focus);
    outline-offset: 2px;
  }

  @keyframes rise-up {
    from {
      opacity: 0;
      transform: translateY(calc(2 * var(--motion-rise)));
    }
  }

  .keys {
    margin: 0;
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  kbd {
    display: inline-block;
    min-width: 1.5em;
    padding: 0 var(--space-1);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-sm);
    background: var(--color-surface-raised);
    color: var(--color-text);
    font-family: var(--font-mono);
    font-size: var(--text-xs);
    text-align: center;
  }

  .card-head {
    font-size: var(--text-xs);
    font-weight: 650;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    color: var(--color-accent-text);
  }

  .card-title {
    font-weight: 650;
  }

  .pre {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }

  .card pre {
    max-height: min(14rem, 20dvh); /* the card, its buttons and the field stay whole on a laptop: only the change scrolls */
    margin: 0;
    padding: var(--space-3);
    position: relative; /* the positioned texts inside (hidden for the eyes) scroll with it, never lengthen an outer area */
    overflow: auto;
    border-radius: var(--radius-md);
    background: var(--color-code-bg);
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    margin-top: var(--space-1);
  }

  .verify ul {
    margin: 0;
    padding-left: var(--space-4);
    max-height: 16rem;
    position: relative; /* the texts hidden for the eyes inside are placed here and scroll with it, never by <main> (which would scroll too) */
    overflow-y: auto;
    overflow-wrap: anywhere;
  }

  /* A phone: no keyboard to speak of, and the card, its buttons and the field stay whole above the thumb. */
  @media (hover: none) and (pointer: coarse) {
    .keys {
      display: none;
    }
  }

  @media (max-width: 600px) {
    .card pre {
      max-height: min(12rem, 16dvh);
    }
  }
</style>
