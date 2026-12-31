<script lang="ts">
  // The month's limit in dollars, set or raised. Nothing is sent to a paid service without it (ADR 0050).
  import { api } from "../lib/api";
  import { t } from "../lib/messages";
  import { amount, type Budget } from "../lib/online";
  import { explainError } from "../lib/session_rights";

  let { budget, onchanged, oncancel }: { budget: Budget; onchanged: (budget: Budget) => void; oncancel?: () => void } = $props();

  // svelte-ignore state_referenced_locally (the field starts with what is set, then belongs to the person)
  let typed = $state(String(budget.budget ?? budget.proposed));
  let busy = $state(false);
  let problem = $state("");

  async function save(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    const month = amount(typed);
    if (month === null) return void (problem = t("budget.wrong"));
    busy = true;
    problem = "";
    try {
      onchanged(await api<Budget>("PUT", "/online/budget", { month }));
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }
</script>

<form class="budget-form" onsubmit={save}>
  <label for="budget-month">{t("budget.month")}</label>
  <div class="row">
    <input id="budget-month" type="text" inputmode="decimal" autocomplete="off" bind:value={typed} aria-describedby="budget-month-help" aria-invalid={problem ? "true" : undefined} />
    <button type="submit" class="button primary" disabled={busy}>{t(budget.budget === null ? "budget.set" : "online.save")}</button>
    {#if oncancel}<button type="button" class="button" onclick={oncancel}>{t("chat.cancel")}</button>{/if}
  </div>
  <p id="budget-month-help" class="muted">{t("budget.month_help")}</p>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
</form>

<style>
  .budget-form {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  label {
    font-weight: var(--weight-strong);
  }

  .row {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  input {
    width: 8rem;
    min-height: var(--target);
    font-variant-numeric: tabular-nums;
  }

  p {
    margin: 0;
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .problem {
    color: var(--color-danger);
    font-size: var(--text-sm);
  }
</style>
