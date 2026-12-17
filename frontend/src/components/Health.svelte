<script lang="ts">
  // The health of this machine for the models (docs/modernization/PARITY.md, item 2), in the section « Health » of Settings: memory, graphics card
  // and disk with their advice, what is loaded and what occupies the machine, unloading, the self-test, what the models and tools did, and what
  // left this machine. Read again every 10 s while it is shown.
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { checkTone, decimal, itemTally, selfTestVerdict, outcomeSegments, summary, TONE_ORDER, type Tone } from "../lib/charts";
  import { sinceIso, textOr, type Metrics } from "../lib/diagnostics";
  import { formatBytes } from "../lib/format";
  import { language, t, type MessageKey } from "../lib/messages";
  import { may } from "../lib/rights.svelte";
  import BarList from "./BarList.svelte";
  import Gauge from "./Gauge.svelte";
  import HealthGit from "./HealthGit.svelte";
  import ShareBar from "./ShareBar.svelte";
  import Sparkline from "./Sparkline.svelte";
  import StatusStrip from "./StatusStrip.svelte";

  type Item = { id: string; name: string; level: "ok" | "warning" | "critical"; value: string; advice: string; numbers: { used: number; total: number } | null };
  type Loaded = { id: string; kind: string; engine: string; name: string; vram: number | null; ram: number | null; size: number | null; detail: string; unloadable: boolean };
  type Resources = { ram: { total: number | null; free: number | null }; vram: { name: string; total: number | null; used: number | null; free: number | null } | null; loaded: Loaded[];
    programs: { name: string; label: string; count: number; bytes: number; ai: boolean }[] };
  type Health = { level: Item["level"]; items: Item[]; resources: Resources };
  type Check = { name: string; ok: boolean; kind?: "ok" | "info" | "failed"; important: boolean; detail: string; seconds: number;
    git?: { state: "no_git" | "not_repo"; folder: string; refusal: string; platform: "windows" | "mac" | "linux" } };
  type Activity = { models: { model: string; machine: string; turns: number; tokens: number; tokens_per_s: number | null }[]; tools: { tool: string; calls: number; failures: number; duration_ms: number }[];
    recent?: { at: string; model: string; tokens: number; tokens_per_s: number | null; seconds: number | null }[] };
  type Outbound = { entries: { at: string; service: string; request: string; removed: string[]; ok: boolean }[] };

  const lang = language();
  let health = $state<Health | null>(null);
  let checks = $state<{ ok: boolean; deep: boolean; checks: Check[] } | null>(null);
  let activity = $state<Activity | null>(null);
  let outbound = $state<Outbound | null>(null);
  let metrics = $state<Metrics | null>(null);
  let problem = $state("");
  let notice = $state("");
  let busy = $state(false);
  let alive = true;

  const bytes = (value: number | null | undefined): string => (value ? formatBytes(value, lang) : "—");

  function explain(cause: unknown): string {
    if (cause instanceof ApiError) return cause.code === "configurator" ? t("health.not_here") : cause.message || t("error.generic", cause.code);
    return t("error.generic", String(cause));
  }

  async function load(): Promise<void> {
    // The turns of the week come from the stored events: a screen without them still shows everything else.
    const week = api<Metrics>("GET", "/metrics?since=" + encodeURIComponent(sinceIso(7, new Date()))).catch(() => null);
    // the measures are the page; the activity and what left the machine are parts of it: one of them failing keeps what was shown of it
    const [state, done, sent] = await Promise.all([
      api<Health>("GET", "/health"),
      api<Activity>("GET", "/health/activity").catch(() => null),
      api<Outbound>("GET", "/health/outbound").catch(() => null),
    ]);
    health = state;
    activity = done ?? activity;
    outbound = sent ?? outbound;
    metrics = await week;
  }

  const TONES: Record<string, Tone> = { ok: "ok", warning: "warning", critical: "critical" };
  const toneOfItem = (level: string): Tone => TONES[level] ?? "warning";
  const levelName = (tone: Tone): string => t(("health.level." + tone) as MessageKey);
  const OUTCOME_TONES: Record<string, Tone> = { completed: "ok", failed: "critical", stopped: "info", unfinished: "warning" };

  const tally = $derived(health ? itemTally(health.items) : { ok: 0, warning: 0, critical: 0 });
  const overview = $derived([
    { tone: "ok" as Tone, count: tally.ok, name: t("health.level.ok") },
    { tone: "warning" as Tone, count: tally.warning, name: t("health.level.warning") },
    { tone: "critical" as Tone, count: tally.critical, name: t("health.level.critical") },
  ]);
  const checkTally = $derived.by(() => {
    const counts: Record<Tone, number> = { ok: 0, info: 0, warning: 0, critical: 0 };
    for (const check of checks?.checks ?? []) counts[checkTone(check)] += 1;
    return counts;
  });
  const speeds = $derived((activity?.recent ?? []).map((answer) => answer.tokens_per_s));
  const speedStats = $derived(summary(speeds));
  const speedRows = $derived(
    (activity?.recent ?? []).map((answer) => ({ when: answer.at, name: answer.model, value: answer.tokens_per_s === null ? "–" : decimal(answer.tokens_per_s, lang) })),
  );
  const outcomes = $derived(metrics?.stored && metrics.turns.count > 0 ? outcomeSegments(metrics.turns.by_outcome) : []);
  const gaugeText = (item: Item): string => {
    const share = item.numbers ? Math.round((item.numbers.used / item.numbers.total) * 100) : 0;
    return t(item.id === "donnees" ? "health.gauge_ceiling" : "health.gauge", item.name, share, bytes(item.numbers?.used), bytes(item.numbers?.total));
  };

  async function act(action: () => Promise<string>): Promise<void> {
    if (busy) return;
    busy = true;
    problem = "";
    notice = "";
    try {
      notice = await action();
      await load();
    } catch (cause) {
      problem = explain(cause);
    }
    busy = false;
  }

  const unload = (entry: Loaded): Promise<void> => act(async () => (await api<{ message: string }>("POST", "/health/unload", { id: entry.id })).message);
  const freeAll = (): Promise<void> => act(async () => (await api<{ message: string }>("POST", "/health/free-graphics-memory")).message);
  const selfTest = (deep: boolean): Promise<void> =>
    act(async () => {
      checks = await api<{ ok: boolean; deep: boolean; checks: Check[] }>("POST", "/health/self-test", { deep });
      const verdict = selfTestVerdict(checks);
      return verdict.key === "all" ? t("health.selftest_ok") : verdict.key === "mostly" ? t("health.selftest_mostly", verdict.failed) : t("health.selftest_bad");
    });
  // `git init` in the work folder the check named, then the quick check again (never the complete one: it loads the model). Answers why it failed.
  async function enableGit(folder: string): Promise<string> {
    if (busy) return "";
    busy = true;
    problem = "";
    notice = "";
    try {
      await api("POST", "/health/git-init", { folder });
      checks = await api<{ ok: boolean; deep: boolean; checks: Check[] }>("POST", "/health/self-test", { deep: false });
      notice = t("health.git.done", folder);
      return "";
    } catch (cause) {
      return explain(cause);
    } finally {
      busy = false;
    }
  }
  let clearing = $state<"" | "activity" | "outbound">(""); // a log cleared is gone (the outbound one is an audit trail): asked once more
  const clearLog = (which: "activity" | "outbound"): Promise<void> => ((clearing = ""), act(async () => (await api("DELETE", "/health/" + which), t("health.cleared"))));

  onMount(() => {
    void load().catch((cause) => (problem = explain(cause)));
    const timer = setInterval(() => {
      if (alive && !busy) void load().catch(() => undefined);
    }, 10000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  });
</script>

<section class="health" aria-labelledby="health-title">
  <h2 id="health-title">{t("health.title")}</h2>
  <p class="muted">{t("health.intro")}</p>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  <p class="notice" role="status">{notice}</p>
  {#if !health}
    {#if !problem}<p class="muted">{t("health.loading")}</p>{/if}
  {:else}
    <StatusStrip tiles={overview} label={t("health.overview_label", health.items.length, tally.ok, tally.warning, tally.critical)} />
    <ul class="items">
      {#each health.items as item (item.id)}
        <li class={"item " + item.level}>
          <div class="line"><strong>{item.name}</strong><span class={"level " + item.level}>{levelName(toneOfItem(item.level))}</span></div>
          <p>{item.value}</p>
          {#if item.numbers}<Gauge used={item.numbers.used} total={item.numbers.total} tone={toneOfItem(item.level)} label={gaugeText(item)} />{/if}
          {#if item.advice}<p class="muted">{item.advice}</p>{/if}
        </li>
      {/each}
    </ul>

    <div class="part">
      <h3>{t("health.loaded")}</h3>
      <p class="muted">{t("health.memory", bytes(health.resources.ram.free), bytes(health.resources.ram.total))}{#if health.resources.vram}{" · " + t("health.vram", health.resources.vram.name, bytes(health.resources.vram.free), bytes(health.resources.vram.total))}{/if}</p>
      {#if health.resources.loaded.length === 0}
        <p class="muted">{t("health.nothing_loaded")}</p>
      {:else}
        <ul class="loaded">
          {#each health.resources.loaded as entry (entry.id)}
            <li>
              <span><strong>{entry.name}</strong> <span class="muted">{entry.engine}{entry.size ? " · " + bytes(entry.size) : ""}{entry.detail ? " · " + entry.detail : ""}</span></span>
              {#if entry.unloadable}<button type="button" class="button quiet" disabled={busy} onclick={() => unload(entry)}>{t("health.unload")}<span class="visually-hidden"> {entry.name}</span></button>{/if}
            </li>
          {/each}
        </ul>
      {/if}
      <div class="actions"><button type="button" class="button" disabled={busy} onclick={freeAll}>{t("health.free_all")}</button></div>
      {#if health.resources.programs.length}
        <details>
          <summary>{t("health.programs")}</summary>
          <ul class="programs">{#each health.resources.programs as program (program.name)}<li>{program.label} <span class="muted">{bytes(program.bytes)}{program.count > 1 ? " · ×" + program.count : ""}</span></li>{/each}</ul>
        </details>
      {/if}
    </div>

    <div class="part">
      <h3>{t("health.selftest")}</h3>
      <p class="muted">{t("health.selftest_help")}</p>
      <div class="actions">
        <button type="button" class="button primary" disabled={busy} onclick={() => selfTest(false)}>{t("health.selftest_quick")}</button>
        <button type="button" class="button" disabled={busy} onclick={() => selfTest(true)}>{t("health.selftest_deep")}</button>
      </div>
      {#if checks}
        <StatusStrip
          tiles={TONE_ORDER.filter((tone) => checkTally[tone] > 0).map((tone) => ({ tone, count: checkTally[tone], name: t(("health.check." + tone) as MessageKey) }))}
          label={t("health.check_summary", checks.checks.length, checkTally.ok, checkTally.info, checkTally.critical + checkTally.warning)} />
        <ul class="checks">
          {#each checks.checks as check (check.name)}
            {@const tone = checkTone(check)}
            <li class={tone}>
              <span class="mark" aria-hidden="true">{tone === "ok" ? "✓" : tone === "info" ? "i" : tone === "warning" ? "!" : "✕"}</span>
              <div class="what">
                <span><span class="visually-hidden">{t(("health.check." + tone) as MessageKey)} : </span><strong>{check.name}</strong> <span class="muted">{check.detail} · {check.seconds} s</span></span>
                {#if check.git}<HealthGit git={check.git} {busy} enable={enableGit} />{/if}
              </div>
            </li>
          {/each}
        </ul>
      {/if}
    </div>

    {#if activity}
      <div class="part">
        <h3>{t("health.activity")}</h3>
        {#if outcomes.length && metrics}
          <div class="chart">
            <h4>{t("health.outcomes_title")}</h4>
            <ShareBar
              segments={outcomes}
              tones={OUTCOME_TONES}
              labels={Object.fromEntries(outcomes.map((part) => [part.key, textOr("diag.turn.", part.key)]))}
              label={t("health.outcomes_label", metrics.turns.count, outcomes.map((part) => `${part.count} ${textOr("diag.turn.", part.key)}`).join(", "))} />
          </div>
        {/if}
        {#if speedStats}
          <div class="chart">
            <h4>{t("health.speed_title")}</h4>
            <p class="muted">{t("health.speed_help", speedStats.count)}</p>
            <Sparkline
              values={speeds}
              rows={speedRows}
              headers={[t("health.col_when"), t("health.col_model"), t("health.col_speed")]}
              label={t("health.speed_label", speedStats.count, decimal(speedStats.min, lang), decimal(speedStats.max, lang), decimal(speedStats.last, lang))} />
            <p class="muted">{t("health.speed_summary", decimal(speedStats.last, lang), decimal(speedStats.mean, lang), decimal(speedStats.min, lang), decimal(speedStats.max, lang))}</p>
          </div>
        {/if}
        {#if activity.models.length === 0 && activity.tools.length === 0}
          <p class="muted">{t("health.no_activity")}</p>
        {:else}
          {#each activity.models as model (model.model + model.machine)}<p>{t("health.model_line", model.model, model.turns, model.tokens)}</p>{/each}
          {#if activity.tools.length}
            <div class="chart">
              <h4>{t("health.tools_title")}</h4>
              <p class="muted">{t("health.tools_help")}</p>
              <BarList rows={activity.tools.slice(0, 8).map((tool) => ({ name: tool.tool, count: tool.calls, failed: tool.failures, text: t("health.tool_line", tool.tool, tool.calls, tool.failures) }))} />
            </div>
          {/if}
        {/if}
        <div class="actions">{#if clearing === "activity"}<span>{t("health.clear_confirm")}</span><button type="button" class="button danger" disabled={busy} onclick={() => clearLog("activity")}>{t("confirm.do_it")}</button><button type="button" class="button" onclick={() => (clearing = "")}>{t("chat.cancel")}</button>{:else}<button type="button" class="button quiet" disabled={busy || !may()} onclick={() => (clearing = "activity")}>{t("health.clear")}</button>{/if}</div>
      </div>
    {/if}

    {#if outbound}
      <div class="part">
        <h3>{t("health.outbound")}</h3>
        <p class="muted">{t("health.outbound_help")}</p>
        {#if outbound.entries.length === 0}
          <p class="muted">{t("health.nothing_sent")}</p>
        {:else}
          <ul class="sent">{#each outbound.entries as entry, index (index)}<li><span class="muted">{entry.at} · {entry.service}</span> {entry.request}</li>{/each}</ul>
          <div class="actions">{#if clearing === "outbound"}<span>{t("health.clear_confirm")}</span><button type="button" class="button danger" disabled={busy} onclick={() => clearLog("outbound")}>{t("confirm.do_it")}</button><button type="button" class="button" onclick={() => (clearing = "")}>{t("chat.cancel")}</button>{:else}<button type="button" class="button quiet" disabled={busy || !may()} onclick={() => (clearing = "outbound")}>{t("health.clear")}</button>{/if}</div>
        {/if}
      </div>
    {/if}
  {/if}
</section>

<style>
  .health {
    --tone-ok: var(--color-accent);
    --tone-info: var(--color-focus);
    --tone-warning: var(--color-warning);
    --tone-critical: var(--color-danger);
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

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .notice:empty {
    display: none;
  }

  .notice {
    color: var(--color-accent-text);
  }

  .problem {
    color: var(--color-danger);
  }

  .items {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 16rem), 1fr));
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .item {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    padding: var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
  }

  .item.warning {
    background: var(--color-warning-soft);
  }

  .item.critical {
    border-color: var(--color-danger);
  }

  .line {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-2);
  }

  .level {
    padding: 0 var(--space-2);
    border-radius: var(--radius-pill);
    font-size: var(--text-xs);
    font-weight: 600;
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
  }

  .level.warning {
    background: var(--color-warning-soft);
    color: var(--color-text);
  }

  .level.critical {
    background: var(--color-danger-soft);
    color: var(--color-text);
  }

  .part {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding-top: var(--space-3);
    border-top: 1px solid var(--color-border);
  }

  .loaded,
  .checks,
  .sent,
  .programs {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    margin: 0;
    padding: 0;
    list-style: none;
    font-size: var(--text-sm);
  }

  .loaded li {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-2);
  }

  .checks li {
    display: flex;
    gap: var(--space-2);
  }

  .what {
    min-width: 0;
  }

  .mark {
    flex: none;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 1.4em;
    height: 1.4em;
    border-radius: var(--radius-pill);
    font-size: var(--text-xs);
    font-weight: 700;
    color: var(--color-surface);
    background: var(--tone-ok);
  }

  .checks .info .mark {
    background: var(--tone-info);
  }

  .checks .warning .mark {
    background: var(--tone-warning);
  }

  .checks .critical .mark {
    background: var(--tone-critical);
  }

  .checks .critical strong {
    color: var(--color-danger);
  }

  h4 {
    margin: 0;
    font-size: var(--text-sm);
  }

  .chart {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
  }

  .sent li {
    overflow-wrap: anywhere;
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  details {
    font-size: var(--text-sm);
  }

  summary {
    min-height: var(--target);
    display: inline-flex;
    align-items: center;
    color: var(--color-accent-text);
    cursor: pointer;
  }
</style>
