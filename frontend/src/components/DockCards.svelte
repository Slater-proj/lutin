<script lang="ts">
  // What the dock shows above the field when Lutin waits for the person: the check of an answer against the web, and the approval it asks before it acts.
  import Diff from "./Diff.svelte";
  import { t } from "../lib/messages";
  import type { Approval, LiveTurn } from "../lib/turn";
  import type { SourceCheck } from "../lib/types";

  let {
    verify,
    shownLive,
    elsewhere,
    waitingCards,
    where,
    onclose,
    onanswer,
  }: {
    verify: SourceCheck | null;
    shownLive: LiveTurn | null;
    elsewhere: boolean; // an answer is written by another page of this conversation
    waitingCards: Approval[]; // the cards that answer waits for, read again from the server
    where: string; // the machine that holds the conversation: "" for this one
    onclose: () => void;
    onanswer: (approved: boolean, remember?: "once" | "chat" | "always", restore?: boolean) => Promise<void>;
  } = $props();
</script>

{#snippet approvalCard(approval: Approval, suspended: boolean)}
  <div class="card" role="group" aria-label={t("approval.heading")}>
    <p class="card-head">{t("approval.heading")}</p>
    <p class="card-title">{approval.title}</p>
    {#if approval.detail}<p class="pre">{approval.detail}</p>{/if}
    {#if approval.diff}<pre><Diff text={approval.diff} /></pre>{/if}
    {#if approval.reason}<p class="hint">{approval.reason}</p>{/if}
    <div class="actions">
      <button type="button" class="button primary" onclick={() => onanswer(true)}>{approval.canRemember && !where ? t("approval.once") : t("approval.approve")}</button>
      {#if approval.canRemember && !where}
        <button type="button" class="button" onclick={() => onanswer(true, "chat")}>{t("approval.chat")}</button>
        <button type="button" class="button" onclick={() => onanswer(true, "always")}>{t("approval.always")}</button>
      {/if}
      {#if suspended}<button type="button" class="button" onclick={() => onanswer(true, "once", true)}>{t("approval.restore")}</button>{/if}
      <button type="button" class="button danger" onclick={() => onanswer(false)}>{t("approval.refuse")}</button>
    </div>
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
  {@render approvalCard(shownLive.approval, !!shownLive.autoApprovalSuspended)}
{:else if elsewhere && waitingCards.length}
  {@render approvalCard(waitingCards[0], !!waitingCards[0].suspended)}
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
    max-width: var(--measure);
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
    max-height: 14rem;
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
</style>
