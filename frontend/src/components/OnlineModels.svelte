<script lang="ts">
  // Models › Online (#/models/online): the providers a person may add with a key of theirs, what each brings, and the month's budget without which nothing
  // is sent (ADR 0047, ADR 0050). The three rules that hold for every one of them come first.
  import { onMount } from "svelte";
  import { api } from "../lib/api";
  import { formatDay } from "../lib/format";
  import { language, t } from "../lib/messages";
  import { PRESETS, type Budget, type OnlineProvider, type OnlineView, type Preset } from "../lib/online";
  import { may } from "../lib/rights.svelte";
  import { explainError } from "../lib/session_rights";
  import Box from "./Box.svelte";
  import AnswerPlace from "./AnswerPlace.svelte";
  import BudgetForm from "./BudgetForm.svelte";
  import BudgetGauge from "./BudgetGauge.svelte";
  import Icon from "./Icon.svelte";
  import OnlineProviderCard from "./OnlineProviderCard.svelte";
  import RightsNote from "./RightsNote.svelte";

  let { offline = false }: { offline?: boolean } = $props();

  let view = $state<OnlineView | null>(null);
  let problem = $state("");
  let refreshing = $state(false);
  let reading = $state(0); // bumped when the prices were read again: an open list shows the new ones
  let preset = $state<Preset | null>(null); // when Lutin offers one of these models under an answer
  let rereads = $state(false); // the model of this machine rereads its hard answers
  const pays = $derived(view?.providers.some((provider) => provider.key && !provider.free) ?? false); // a free key needs no budget
  const hasKey = $derived(view?.providers.some((provider) => provider.key) ?? false);

  onMount(() => {
    api<OnlineView>("GET", "/online/providers").then((answer) => (view = answer), (cause: unknown) => (problem = explainError(cause)));
    api<{ online_advice: Preset; self_check: boolean }>("GET", "/settings").then((settings) => ((preset = settings.online_advice), (rereads = settings.self_check)), () => undefined);
  });

  async function chooseReread(event: Event & { currentTarget: HTMLInputElement }): Promise<void> {
    const wanted = event.currentTarget.checked;
    rereads = wanted;
    problem = "";
    try {
      await api("PATCH", "/settings", { self_check: wanted });
    } catch (cause) {
      rereads = !wanted;
      problem = explainError(cause);
    }
  }

  async function choosePreset(wanted: Preset): Promise<void> {
    const before = preset;
    preset = wanted;
    problem = "";
    try {
      await api("PATCH", "/settings", { online_advice: wanted });
    } catch (cause) {
      preset = before;
      problem = explainError(cause);
    }
  }

  function changed(provider: OnlineProvider): void {
    if (view) view = { ...view, providers: view.providers.map((entry) => (entry.id === provider.id ? provider : entry)) };
    dispatchEvent(new Event("lutin-models-changed"));
  }

  const budgeted = (budget: Budget): void => {
    if (view) view = { ...view, budget };
  };

  async function refresh(): Promise<void> {
    refreshing = true;
    problem = "";
    try {
      const { prices_date } = await api<{ prices_date: string }>("POST", "/online/prices/refresh", {});
      if (view) view = { ...view, prices_date };
      reading += 1;
    } catch (cause) {
      problem = explainError(cause);
    }
    refreshing = false;
  }
</script>

<div class="online">
  <header>
    <h2>{t("online.title")}</h2>
    <p>{t("online.intro")}</p>
    <ul class="rules">
      <li><Icon name="shield" size={18} />{t("online.rule_ask")}</li>
      <li><Icon name="eye" size={18} />{t("online.rule_log")}</li>
      <li><Icon name="flag" size={18} />{t("online.rule_budget")}</li>
    </ul>
  </header>
  {#if offline}<p class="note" role="note">{t("online.offline")} <a href="#/settings/safety">{t("thread.see_offline")}</a></p>{/if}
  <RightsNote />
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if !view}
    {#if !problem}<p class="muted" role="status">{t("online.loading")}</p>{/if}
  {:else}
    <Box><AnswerPlace {view} /></Box>
    {#if pays || view.budget.budget !== null}
      <Box>
        {#if view.budget.budget === null && may()}
          <h3>{t("budget.first")}</h3>
          <p class="muted">{t("budget.first_help")}</p>
          <BudgetForm budget={view.budget} onchanged={budgeted} />
        {:else}
          <BudgetGauge budget={view.budget} level={3} />
          <p class="muted">{t("budget.whose")}</p>
          <p><a href="#/journal/budget">{t("budget.see")}</a></p>
        {/if}
      </Box>
    {/if}
    {#if hasKey && preset}
      <Box>
        <fieldset aria-describedby="online-when-help">
          <legend>{t("online.when")}</legend>
          <p id="online-when-help" class="muted">{t("online.when_help")}</p>
          {#each PRESETS as value (value)}
            <label><input type="radio" name="online-when" {value} checked={preset === value} onchange={() => choosePreset(value)} />{t(`online.when.${value}`)}</label>
          {/each}
        </fieldset>
        <label class="reread"><input type="checkbox" checked={rereads} disabled={preset === "off"} aria-describedby="online-reread-help" onchange={chooseReread} />{t("online.reread")}</label>
        <p id="online-reread-help" class="muted">{t("online.reread_help")}</p>
      </Box>
    {/if}
    {#each view.providers as provider (provider.id)}
      {#key reading}<OnlineProviderCard {provider} canConfigure={may()} {offline} onchanged={changed} />{/key}
    {/each}
    <div class="prices">
      <p class="muted">{view.prices_date ? t("online.prices", formatDay(view.prices_date, language())) : t("online.prices_never")}</p>
      {#if may()}<button type="button" class="button quiet" disabled={refreshing || offline} onclick={refresh}>{t(refreshing ? "online.prices_refreshing" : "online.prices_refresh")}</button>{/if}
    </div>
  {/if}
</div>

<style>
  .online {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
  }

  header {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  h2,
  h3,
  p {
    margin: 0;
  }

  h2 {
    font-size: var(--text-lg);
  }

  h3 {
    font-size: var(--text-md);
  }

  header p {
    max-width: 70ch;
  }

  .rules {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 15rem), 1fr));
    gap: var(--space-3);
    margin: 0;
    padding: 0;
    list-style: none;
    font-size: var(--text-sm);
  }

  .rules li {
    display: flex;
    align-items: flex-start;
    gap: var(--space-2);
    padding: var(--space-3);
    border-radius: var(--radius-lg);
    background: var(--color-accent-soft);
  }

  .rules :global(svg) {
    flex: none;
    color: var(--color-accent-text);
  }

  .note {
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-warning-soft);
  }

  fieldset {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    margin: 0;
    padding: 0;
    border: 0;
  }

  legend {
    padding: 0;
    font-weight: var(--weight-strong);
  }

  fieldset label,
  .reread {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target);
  }

  .prices {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-2) var(--space-4);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .problem {
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-danger);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }
</style>
