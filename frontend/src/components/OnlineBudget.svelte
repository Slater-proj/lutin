<script lang="ts">
  // Log › Budget (#/journal/budget): what the online services cost this month, the limit that stops them, and where the money went.
  import { onMount } from "svelte";
  import { api } from "../lib/api";
  import { colon, language, t } from "../lib/messages";
  import { amount, dollars, monthName, ranked, type Budget, type OnlineProvider, type OnlineView } from "../lib/online";
  import type { Policies } from "../lib/outbound";
  import { may } from "../lib/rights.svelte";
  import { explainError } from "../lib/session_rights";
  import BarList from "./BarList.svelte";
  import Box from "./Box.svelte";
  import BudgetForm from "./BudgetForm.svelte";
  import BudgetGauge from "./BudgetGauge.svelte";
  import RightsNote from "./RightsNote.svelte";

  const lang = language();
  let budget = $state<Budget | null>(null);
  let providers = $state<OnlineProvider[]>([]);
  let names = $state<Record<string, string>>({}); // of the projects
  let limits = $state<Record<string, string>>({});
  let task = $state("");
  let changing = $state(false);
  let stopping = $state(false);
  let busy = $state(false);
  let problem = $state("");
  let done = $state("");

  const nameOf = (id: string): string => providers.find((provider) => provider.id === id)?.name ?? id;
  const byProvider = $derived(ranked(budget?.providers ?? {}));
  const byProject = $derived(ranked(budget?.projects ?? {}));
  const limited = $derived(providers.filter((provider) => provider.key || budget?.provider_budgets[provider.id]));
  const rows = (lines: ReturnType<typeof ranked>, name: (id: string) => string) =>
    lines.map((line) => ({ name: line.id, count: line.cost, failed: 0, text: colon(name(line.id), t("budget.line", dollars(line.cost, lang), line.sends, line.tokens_in.toLocaleString(language()), line.tokens_out.toLocaleString(language()))) }));

  function show(next: Budget): void {
    budget = next;
    limits = Object.fromEntries(Object.entries(next.provider_budgets).map(([id, value]) => [id, value ? String(value) : ""]));
    task = next.task_budget ? String(next.task_budget) : "";
    changing = stopping = false;
  }

  onMount(() => {
    api<OnlineView>("GET", "/online/providers").then(
      (view) => {
        providers = view.providers;
        show(view.budget);
      },
      (cause: unknown) => (problem = explainError(cause)),
    );
    api<Policies>("GET", "/outbound/policies").then(({ policies }) => (names = Object.fromEntries(policies.map((policy) => [policy.project, policy.name]))), () => undefined);
  });

  async function put(body: { month: number | null; providers?: Record<string, number | null>; task?: number | null }): Promise<void> {
    busy = true;
    problem = done = "";
    try {
      show(await api<Budget>("PUT", "/online/budget", body));
      done = t("budget.saved");
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }

  function saveLimits(event: SubmitEvent): void {
    event.preventDefault();
    const wanted: Record<string, number | null> = {};
    for (const { id } of limited) {
      const typed = (limits[id] ?? "").trim();
      wanted[id] = typed ? amount(typed) : null;
      if (typed && wanted[id] === null) return void (problem = t("budget.wrong"));
    }
    const most = task.trim() ? amount(task) : null;
    if (task.trim() && most === null) return void (problem = t("budget.wrong"));
    void put({ month: budget?.budget ?? null, providers: wanted, task: most });
  }
</script>

<div class="budget">
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if budget}
    <RightsNote />
    <Box>
      <BudgetGauge {budget} />
      {#if may()}
        {#if budget.budget === null || changing}
          <BudgetForm {budget} onchanged={(next) => (show(next), (done = t("budget.saved")))} oncancel={budget.budget === null ? undefined : () => (changing = false)} />
        {:else if stopping}
          <div class="confirm" role="group" aria-label={t("budget.stop")}>
            <p>{t("budget.stop_confirm")}</p>
            <button type="button" class="button danger" disabled={busy} onclick={() => put({ month: null })}>{t("budget.stop")}</button>
            <button type="button" class="button" onclick={() => (stopping = false)}>{t("chat.cancel")}</button>
          </div>
        {:else}
          <div class="row">
            <button type="button" class="button primary" onclick={() => ((changing = true), (done = ""))}>{t("budget.change")}</button>
            <button type="button" class="button quiet danger" onclick={() => ((stopping = true), (done = ""))}>{t("budget.stop")}</button>
          </div>
        {/if}
      {/if}
      <p class="done" role="status">{done}</p>
    </Box>
    {#if byProvider.length}
      <div class="two">
        <Box><h2>{t("budget.providers")}</h2><BarList rows={rows(byProvider, nameOf)} /></Box>
        <Box><h2>{t("budget.projects")}</h2><BarList rows={rows(byProject, (id) => (id && id !== "-" ? names[id] || id : t("journal.no_project")))} /></Box>
      </div>
    {:else}
      <p class="empty">{t("budget.nothing")} <a href="#/models/online">{t("budget.see_models")}</a></p>
    {/if}
    {#if may() && budget.budget !== null}
      <Box>
        <form onsubmit={saveLimits}>
          <p class="muted">{t("budget.limits_help")}</p>
          <div class="row">
            {#each limited as provider (provider.id)}
              <label>{t("budget.limit_of", provider.name)}<input type="text" inputmode="decimal" autocomplete="off" placeholder={t("budget.limit_none")} bind:value={limits[provider.id]} /></label>
            {/each}
            <label>{t("budget.limit_task")}<input id="budget-task" type="text" inputmode="decimal" autocomplete="off" placeholder={t("budget.limit_none_task")} bind:value={task} /></label>
            <button type="submit" class="button" disabled={busy}>{t("budget.limits_save")}</button>
          </div>
        </form>
      </Box>
    {/if}
    {#if budget.months.length}
      <Box>
        <h2>{t("budget.months")}</h2>
        <BarList rows={[...budget.months].reverse().map((entry) => ({ name: entry.month, count: entry.spent, failed: 0, text: colon(monthName(entry.month, lang), dollars(entry.spent, lang)) }))} />
      </Box>
    {/if}
    <p class="muted">{t("budget.estimate_note")}</p>
  {:else if !problem}
    <p class="muted" role="status">{t("journal.loading")}</p>
  {/if}
</div>

<style>
  .budget {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
  }

  .two {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 20rem), 1fr));
    gap: var(--space-4);
    align-items: start;
  }

  .row {
    display: flex;
    flex-wrap: wrap;
    align-items: flex-end;
    gap: var(--space-2) var(--space-3);
  }

  h2,
  p {
    margin: 0;
  }

  h2 {
    font-size: var(--text-md);
  }

  form,
  label {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  label {
    gap: var(--space-1);
    font-size: var(--text-sm);
  }

  label input {
    width: 11rem;
    min-height: var(--target);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .done:empty {
    display: none;
  }

  .done {
    color: var(--color-accent-text);
    font-size: var(--text-sm);
  }

  .problem {
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-danger);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }
</style>
