<script lang="ts">
  // A passage selected in a creation: what one may ask about it, then the proposal as a change to keep or to leave (ADR 0062). The model of this
  // machine works on it; nothing is written until the person keeps it.
  import { api } from "../lib/api";
  import { unified } from "../lib/creations";
  import { t } from "../lib/messages";
  import { explainError } from "../lib/session_rights";
  import Diff from "./Diff.svelte";
  import Icon from "./Icon.svelte";

  type Passage = { from: number; to: number; text: string };
  let { creation, passage, onkeep, onclose }: { creation: string; passage: Passage; onkeep: (passage: Passage, text: string) => Promise<void>; onclose: () => void } = $props();

  const ACTIONS = ["rewrite", "shorten", "longer", "fix", "explain"] as const;
  type Action = (typeof ACTIONS)[number] | "ask";
  let request = $state("");
  let busy = $state(false);
  let problem = $state("");
  let answer = $state<{ action: Action; text: string } | null>(null);
  let asked = 0;

  $effect(() => {
    void passage; // another passage: the proposal for the one before is gone
    asked += 1;
    answer = null;
    problem = "";
    busy = false;
  });

  async function ask(action: Action): Promise<void> {
    const mine = ++asked;
    busy = true;
    problem = "";
    answer = null;
    try {
      const { text } = await api<{ text: string }>("POST", `/creations/${creation}/passage`, { ...passage, action, ...(action === "ask" ? { request } : {}) });
      if (mine === asked) answer = { action, text };
    } catch (cause) {
      if (mine === asked) problem = explainError(cause);
    }
    if (mine === asked) busy = false;
  }

  function stop(): void {
    asked += 1;
    busy = false;
  }

  const again = $derived(answer?.action ?? "rewrite");
</script>

<section class="passage-bar" aria-label={t("creation.passage")}>
  <div class="top">
    <p class="chosen"><Icon name="spark" size={16} /><span>{passage.text.replace(/[*`~]+/g, "").replace(/\s+/g, " ").trim()}</span></p>
    <button type="button" class="quiet" onclick={onclose}><Icon name="close" size={16} /><span class="visually-hidden">{t("creation.passage_close")}</span></button>
  </div>
  {#if busy}
    <p class="working" role="status">{t("creation.passage_working")} <button type="button" class="chip" onclick={stop}>{t("chat.stop")}</button></p>
  {:else if answer}
    {#if answer.action === "explain"}
      <p class="said">{answer.text}</p>
      <div class="actions"><button type="button" class="chip" onclick={() => (answer = null)}>{t("creation.passage_back")}</button></div>
    {:else}
      <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
      <pre class="change" tabindex="0"><Diff text={unified(passage.text, answer.text, 0).replace(/^@@.*\n/gm, "")} /></pre>
      <div class="actions">
        <button type="button" class="button primary" onclick={() => void onkeep(passage, answer!.text)}><Icon name="check" size={16} />{t("creation.keep")}</button>
        <button type="button" class="button" onclick={() => (answer = null)}><Icon name="undo" size={16} />{t("creation.leave")}</button>
        <button type="button" class="button" onclick={() => void ask(again)}><Icon name="redo" size={16} />{t("creation.again")}</button>
      </div>
    {/if}
  {:else}
    <div class="actions">
      {#each ACTIONS as action (action)}<button type="button" class="chip" onclick={() => void ask(action)}>{t(`creation.do_${action}`)}</button>{/each}
    </div>
    <form class="own" onsubmit={(event) => { event.preventDefault(); if (request.trim()) void ask("ask"); }}>
      <input type="text" bind:value={request} maxlength="1000" aria-label={t("creation.ask_label")} placeholder={t("creation.ask_label")} />
      <button type="submit" class="chip" disabled={!request.trim()}><Icon name="send" size={16} /><span class="visually-hidden">{t("creation.ask_send")}</span></button>
    </form>
  {/if}
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
</section>

<style>
  .passage-bar {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--color-accent);
    border-radius: var(--radius-lg);
    background: var(--color-surface-raised);
    box-shadow: var(--shadow-2);
    animation: rise var(--motion-base) var(--ease-standard);
  }

  @keyframes rise {
    from {
      opacity: 0;
      transform: translateY(var(--motion-rise));
    }
  }

  p {
    margin: 0;
  }

  .top,
  .actions,
  .own {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .top {
    flex-wrap: nowrap;
    justify-content: space-between;
  }

  .chosen {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-width: 0;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .chosen span {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .chosen :global(svg) {
    color: var(--color-accent-text);
  }

  .own {
    flex-wrap: nowrap;
  }

  .own input {
    flex: 1;
    min-width: 0;
    min-height: 2.25rem;
    padding: 0 var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
    background: var(--color-surface);
    color: var(--color-text);
    font: inherit;
    font-size: var(--text-sm);
  }

  .chip,
  .quiet {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    min-height: 2.25rem;
    padding: 0 var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-pill);
    background: var(--color-surface);
    color: var(--color-text);
    font: inherit;
    font-size: var(--text-sm);
    cursor: pointer;
  }

  .quiet {
    border-color: transparent;
    background: none;
  }

  .chip:hover:not(:disabled) {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
  }

  .chip:disabled {
    opacity: 0.55;
    cursor: default;
  }

  .change {
    max-height: 16rem;
    margin: 0;
    padding: var(--space-2) var(--space-3);
    overflow: auto;
    border-radius: var(--radius-md);
    background: var(--color-code-bg);
    font-size: var(--text-sm);
    line-height: var(--line);
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }

  .said {
    max-height: 16rem;
    overflow: auto;
    white-space: pre-line;
  }

  .problem {
    color: var(--color-danger);
    font-size: var(--text-sm);
  }
</style>
