<script lang="ts">
  // One line under an answer of this machine: an online model might do better, why, and about what it costs (roadmap D.2). It never blocks nor comes back
  // once closed; taking it asks the same request again, which the card, the policy of the project and the budget still judge.
  import { language, t } from "../lib/messages";
  import { dollars, type Advice } from "../lib/online";
  import Icon from "./Icon.svelte";

  // `local`: the other way round, a model of this machine for a request the provider did not answer (roadmap D.7).
  let { advice = null, local = "", onadvice, onprepare }: { advice?: Advice | null; local?: string; onadvice: (taken: boolean) => void; onprepare?: (() => void) | undefined } = $props();
</script>

<div class="advice" role="note">
  <Icon name={advice ? "cloud" : "models"} size={16} />
  {#if advice}
    <p>{t("online.advice", advice.reason)}</p>
    <button type="button" class="button quiet" onclick={() => onadvice(true)}>{t("online.advice_do", advice.model)} <span class="cost">{t("online.advice_cost", dollars(advice.cost, language()))}</span></button>
    {#if onprepare}<button type="button" class="button quiet" title={t("brief.prepare_help")} onclick={onprepare}>{t("brief.prepare")}</button>{/if}
  {:else}
    <p>{t("online.fallback")}</p>
    <button type="button" class="button quiet" onclick={() => onadvice(true)}>{t("online.fallback_do", local)}</button>
  {/if}
  <button type="button" class="close" onclick={() => onadvice(false)}><Icon name="close" size={16} /><span class="visually-hidden">{t("online.advice_close")}</span></button>
</div>

<style>
  .advice {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
    margin-top: var(--space-2);
    padding: var(--space-1) var(--space-1) var(--space-1) var(--space-3);
    border: 1px dashed var(--color-border-strong);
    border-radius: var(--radius-lg);
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    animation: advice-in var(--motion-slow) var(--ease-standard);
  }

  @keyframes advice-in {
    from {
      opacity: 0;
    }
  }

  p {
    flex: 1 1 16rem;
    margin: 0;
  }

  .cost {
    color: var(--color-text-muted);
    font-weight: normal;
  }

  .close {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: var(--target);
    min-height: var(--target);
    border: 0;
    border-radius: var(--radius-md);
    background: transparent;
    color: inherit;
    cursor: pointer;
  }

  .close:hover {
    background: var(--color-surface-raised);
  }
</style>
