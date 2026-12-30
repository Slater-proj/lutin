<script lang="ts">
  // The local metrics (V2 UI-006, OBS-003): GET /local-figures counts the turns, tools, models and failures from the events this machine stored; nothing
  // else is collected and nothing is sent. A few figures first; the tables are folded, for whoever wants them. Before the data migration M-2 the
  // server says the traces wait for it, and that is what is shown (never a zero that would look like a measure).
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { duration, ranked, sinceIso, textOr, type Metrics } from "../lib/diagnostics";
  import { language, t } from "../lib/messages";

  const lang = language();
  const PERIODS = [0, 1, 7, 30] as const;
  let period = $state<(typeof PERIODS)[number]>(7);
  let metrics = $state<Metrics | null>(null);
  let problem = $state("");

  async function load(): Promise<void> {
    const since = sinceIso(period, new Date());
    try {
      problem = "";
      metrics = await api<Metrics>("GET", "/local-figures" + (since ? "?since=" + encodeURIComponent(since) : ""));
    } catch (cause) {
      metrics = null;
      problem = cause instanceof ApiError ? cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code)) : t("error.generic", String(cause));
    }
  }

  const mean = (seconds: { mean?: number } | undefined): string => (seconds?.mean === undefined ? "–" : duration(seconds.mean, lang));

  onMount(() => void load());
</script>

<section class="metrics" aria-labelledby="metrics-title">
  <h2 id="metrics-title">{t("diag.metrics_title")}</h2>
  <p class="muted">{t("diag.metrics_intro")}</p>
  <div class="line">
    <label for="metrics-period">{t("diag.period")}</label>
    <select id="metrics-period" bind:value={period} onchange={() => void load()}>
      {#each PERIODS as days (days)}<option value={days}>{days === 0 ? t("diag.period_all") : t("diag.period_days", days)}</option>{/each}
    </select>
  </div>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}

  {#if metrics}
    {#if !metrics.stored}
      <p class="muted">{metrics.notice}</p>
    {:else if metrics.turns.count === 0}
      <p class="muted">{t("diag.metrics_none")}</p>
    {:else}
      <ul class="figures" aria-label={t("diag.metrics_title")}>
        <li><strong>{metrics.turns.count}</strong> {t("diag.m_turns")}</li>
        {#each Object.entries(metrics.turns.by_outcome) as [outcome, count] (outcome)}<li><strong>{count}</strong> {textOr("diag.turn.", outcome)}</li>{/each}
        <li>{t("diag.m_mean", mean(metrics.turns.seconds))}</li>
        {#if metrics.tokens.generated}<li><strong>{metrics.tokens.generated}</strong> {t("diag.m_tokens")}</li>{/if}
      </ul>

      {@const tools = ranked(metrics.tools, (entry) => entry.calls)}
      {#if tools.length}
        <details>
          <summary>{t("diag.m_tools", tools.length)}</summary>
          <div class="scroll">
            <table>
              <caption class="visually-hidden">{t("diag.m_tools", tools.length)}</caption>
              <thead><tr><th scope="col">{t("diag.c_tool")}</th><th scope="col">{t("diag.c_calls")}</th><th scope="col">{t("diag.c_failed")}</th><th scope="col">{t("diag.c_never")}</th><th scope="col">{t("diag.c_mean")}</th></tr></thead>
              <tbody>
                {#each tools as tool (tool.name)}
                  <tr><th scope="row"><code>{tool.name}</code></th><td>{tool.calls}</td><td>{tool.failed}</td><td>{tool.never_completed}</td><td>{mean(tool.seconds)}</td></tr>
                {/each}
              </tbody>
            </table>
          </div>
        </details>
      {/if}

      {@const models = ranked(metrics.models, (entry) => entry.turns)}
      {#if models.length}
        <details>
          <summary>{t("diag.m_models", models.length)}</summary>
          <div class="scroll">
            <table>
              <caption class="visually-hidden">{t("diag.m_models", models.length)}</caption>
              <thead><tr><th scope="col">{t("diag.c_model")}</th><th scope="col">{t("diag.c_turns")}</th><th scope="col">{t("diag.c_calls")}</th><th scope="col">{t("diag.c_tokens")}</th><th scope="col">{t("diag.c_mean")}</th></tr></thead>
              <tbody>
                {#each models as model (model.name)}
                  <tr><th scope="row">{model.name}</th><td>{model.turns}</td><td>{model.model_calls}</td><td>{model.generated_tokens || "–"}</td><td>{mean(model.seconds)}</td></tr>
                {/each}
              </tbody>
            </table>
          </div>
        </details>
      {/if}

      {@const failures = ranked(metrics.failures, (entry) => entry.count)}
      {#if failures.length}
        <details>
          <summary>{t("diag.m_failures", failures.reduce((sum, entry) => sum + entry.count, 0))}</summary>
          <ul class="plain">{#each failures as failure (failure.name)}<li><code>{failure.name}</code> · {failure.count}</li>{/each}</ul>
        </details>
      {/if}
    {/if}
  {:else if !problem}
    <p class="muted">{t("diag.loading")}</p>
  {/if}
</section>

<style>
  .metrics {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  h2,
  p {
    margin: 0;
  }

  h2 {
    font-size: var(--text-lg);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .problem {
    color: var(--color-danger);
  }

  .line {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  select {
    min-height: var(--target);
    padding: var(--space-1) var(--space-2);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    color: var(--color-text);
    font: inherit;
  }

  .figures,
  .plain {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2) var(--space-4);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .plain {
    flex-direction: column;
  }

  .scroll {
    position: relative; /* the positioned texts inside (hidden for the eyes) scroll with it, never lengthen an outer area */
    overflow-x: auto;
  }

  table {
    border-collapse: collapse;
    font-size: var(--text-sm);
  }

  th,
  td {
    padding: var(--space-1) var(--space-3) var(--space-1) 0;
    text-align: left;
    vertical-align: top;
  }

  thead th {
    color: var(--color-text-muted);
    font-weight: 600;
  }
</style>
