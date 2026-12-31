<script lang="ts">
  // The month so far: what was spent, of how much, and what that means. The words carry it; the gauge repeats them.
  import { language, t } from "../lib/messages";
  import { dollars, monthName, TONES, type Budget } from "../lib/online";
  import Gauge from "./Gauge.svelte";

  let { budget, level = 2 }: { budget: Budget; level?: 2 | 3 } = $props();
  const lang = language();
  const money = (value: number): string => dollars(value, lang);
  const left = $derived(money(Math.max(0, (budget.budget ?? 0) - budget.spent)));
</script>

<div class="month" data-state={budget.state}>
  <svelte:element this={"h" + level}>{t("budget.title", monthName(budget.month, lang))}</svelte:element>
  <p class="amount"><strong>{money(budget.spent)}</strong> <span>{budget.budget === null ? t("budget.none") : t("budget.of", money(budget.budget))}</span></p>
  {#if budget.budget !== null}
    <Gauge used={budget.spent} total={budget.budget} tone={TONES[budget.state]} label={t("budget.gauge", money(budget.spent), money(budget.budget))} />
  {/if}
  <p class="said">
    {budget.state === "missing" ? t("budget.none_help") : budget.state === "reached" ? t("budget.reached") : t(budget.state === "alert" ? "budget.alert" : "budget.left", left)}
    {#if budget.waiting}{" " + t("budget.waiting", budget.waiting)}{/if}
  </p>
</div>

<style>
  .month {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  h2,
  h3,
  p {
    margin: 0;
  }

  h2,
  h3 {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    font-weight: var(--weight-strong);
  }

  .amount {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: var(--space-2);
    color: var(--color-text-muted);
  }

  .amount strong {
    color: var(--color-text);
    font-size: var(--text-2xl);
    font-variant-numeric: tabular-nums;
    letter-spacing: var(--tracking-tight);
    line-height: 1.1;
  }

  .said {
    font-size: var(--text-sm);
  }

  [data-state="alert"] .said,
  [data-state="missing"] .said {
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-warning-soft);
  }

  [data-state="reached"] .said {
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }
</style>
