<script lang="ts">
  // Team mode (V2 UI-004, ADR 0028): a planner proposes a plan, workers write in workspaces of their own, the project's checks judge, and nothing
  // reaches the project before the person merges. Off by default: the page then says so and, to the machine itself, offers the switch. Following a
  // run, answering a worker and stopping a run are open to any session; starting one, approving the plan, retrying a worker, changing the
  // budget, merging and discarding need the configurator right (lib/rights: the button is not drawn once the rights say no). The page reads
  // again every 3 s while a run is at work, every 30 s otherwise.
  import { onDestroy, onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { t, type MessageKey } from "../lib/messages";
  import { loadRights, may } from "../lib/rights.svelte";
  import { explainError } from "../lib/session_rights";
  import { canRetry, heldLines, mergeLines, needsPerson, parseChecks, share, teamDelay, type TeamRun } from "../lib/team";

  let runs = $state<TeamRun[] | null>(null);
  let off = $state(false);
  const allowed = $derived(may());
  let budgetOf = $state(""); // the run whose budget is being changed
  let newHours = $state(4);
  let newSteps = $state(300);
  let projects = $state<{ id: string; name: string }[]>([]);
  let project = $state("");
  let goal = $state("");
  let checksText = $state("");
  let hours = $state(4);
  let steps = $state(300);
  let answer = $state("");
  let confirming = $state(""); // "stop:<id>" or "discard:<id>": the action waiting for its second click
  let busy = $state(false);
  let problem = $state("");
  let timer: ReturnType<typeof setTimeout> | undefined;

  async function load(): Promise<void> {
    clearTimeout(timer);
    try {
      runs = (await api<{ teams: TeamRun[] }>("GET", "/team")).teams;
      off = false;
      problem = "";
    } catch (cause) {
      if (cause instanceof ApiError && cause.code === "team_mode_off") {
        off = true;
        runs = [];
      } else problem = explainError(cause);
    }
    timer = setTimeout(() => void load(), teamDelay(runs ?? []));
  }

  /** Runs one action, then reads the runs again; true when the server took it (a refusal keeps what the person typed). */
  async function act(action: () => Promise<unknown>): Promise<boolean> {
    if (busy) return false;
    busy = true;
    problem = "";
    let done = false;
    try {
      await action();
      done = true;
      await load();
    } catch (cause) {
      problem = explainError(cause);
    }
    confirming = "";
    busy = false;
    return done;
  }

  const post = (run: TeamRun, action: string, body: object = {}): Promise<boolean> => act(() => api("POST", `/team/${encodeURIComponent(run.id)}/${action}`, body));
  const turnOn = (): Promise<boolean> => act(() => api("PATCH", "/settings/tool-safety", { team_mode: true }));
  const start = (): Promise<boolean> =>
    act(async () => {
      await api("POST", "/team", { project, goal, checks: parseChecks(checksText), hours, steps });
      goal = "";
    });
  const open = (run: TeamRun): boolean => run.state === "running" || run.state === "waiting_approval" || run.state === "blocked";

  function editBudget(run: TeamRun): void {
    budgetOf = run.id;
    newHours = run.limits.hours ?? 4;
    newSteps = run.limits.steps ?? 300;
  }

  async function saveBudget(run: TeamRun): Promise<void> {
    if (await post(run, "limits", { hours: newHours, steps: newSteps })) budgetOf = "";
  }

  async function reply(run: TeamRun): Promise<void> {
    if (await post(run, "answer", { text: answer })) answer = "";
  }

  onMount(() => {
    void load();
    void loadRights();
    void api<{ projects: { id: string; name: string }[] }>("GET", "/projects")
      .then((answer) => {
        projects = answer.projects;
        project = project || (projects[0]?.id ?? "");
      })
      .catch(() => undefined);
  });
  onDestroy(() => clearTimeout(timer));
</script>

{#snippet confirm(key: string, question: string, yes: string, run: () => Promise<unknown>)}
  {#if confirming === key}
    <span class="confirm" role="group" aria-label={question}>
      <span>{question}</span>
      <button type="button" class="button danger" disabled={busy} onclick={run}>{yes}</button>
      <button type="button" class="button" onclick={() => (confirming = "")}>{t("chat.cancel")}</button>
    </span>
  {/if}
{/snippet}

<section class="team" aria-labelledby="team-title">
  <h2 id="team-title">{t("team.title")}</h2>
  <p class="muted">{t("team.intro")}</p>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}

  {#if runs === null}
    <p class="muted">{t("diag.loading")}</p>
  {:else if off}
    <p role="status">{t("team.off")}</p>
    {#if allowed}
      <button type="button" class="button primary" disabled={busy} onclick={turnOn}>{t("team.turn_on")}</button>
    {:else}
      <p class="muted">{t("diag.not_here")}</p>
    {/if}
  {:else}
    {#if allowed && !runs.some(open)}
      <form class="start" onsubmit={(event) => { event.preventDefault(); void start(); }}>
        <h3>{t("team.start")}</h3>
        <label>{t("team.project")}
          <select bind:value={project}>
            {#each projects as entry (entry.id)}<option value={entry.id}>{entry.name}</option>{/each}
          </select>
        </label>
        <label>{t("team.goal")}<textarea rows="3" bind:value={goal}></textarea></label>
        <label>{t("team.checks")}<textarea rows="2" bind:value={checksText} placeholder="tests: python -B tests.py"></textarea></label>
        <p class="muted">{t("team.checks_hint")}</p>
        <label>{t("team.hours")}<input type="number" min="1" max="72" bind:value={hours} /></label>
        <label>{t("team.steps")}<input type="number" min="1" max="5000" bind:value={steps} /></label>
        <button type="submit" class="button primary" disabled={busy || !project || !goal.trim()}>{t("team.start_button")}</button>
      </form>
    {/if}

    {#if runs.length === 0}
      <p class="empty">{t("team.none")}</p>
    {/if}
    <ul class="cards" aria-label={t("team.title")}>
      {#each runs as run (run.id)}
        <li class="card">
          <p class="line">
            <strong>{run.title}</strong>
            <span class={"tag " + run.state}>{t(("team.phase." + run.phase) as MessageKey)}</span>
          </p>
          <p class="muted">{run.goal}</p>
          {#if run.reason && run.state !== "completed" && !run.asks}<p class="muted">{run.reason}</p>{/if}
          <p class="muted" role="status">
            {t("team.budget_steps", run.usage.steps, run.limits.steps ?? 0)} ({share(run.usage.steps, run.limits.steps)} %) ·
            {t("team.budget_hours", run.usage.hours, run.limits.hours ?? 0)} ({share(run.usage.hours, run.limits.hours)} %)
          </p>
          {#if allowed && open(run)}
            {#if budgetOf === run.id}
              <form class="budget" aria-label={t("team.budget_change")} onsubmit={(event) => { event.preventDefault(); void saveBudget(run); }}>
                <p class="muted">{t("team.budget_hint")}</p>
                <label>{t("team.hours")}<input type="number" min="1" max="72" bind:value={newHours} /></label>
                <label>{t("team.steps")}<input type="number" min="1" max="5000" bind:value={newSteps} /></label>
                <span class="line">
                  <button type="submit" class="button primary" disabled={busy}>{t("team.budget_save")}</button>
                  <button type="button" class="button" onclick={() => (budgetOf = "")}>{t("chat.cancel")}</button>
                </span>
              </form>
            {:else}
              <p><button type="button" class="button" disabled={busy} onclick={() => editBudget(run)}>{t("team.budget_change")}</button></p>
            {/if}
          {/if}
          {#each run.notices as notice (notice)}<p class="warn">{notice}</p>{/each}

          {#if run.phase === "waiting_plan"}
            <h3>{t("team.plan")}</h3>
            <p class="muted">{t("team.plan_hint")}</p>
            <ul aria-label={t("team.checks")}>
              {#each run.plan_card as check (check.name)}
                <li><code>{check.name}</code>: <code>{check.command}</code> ({t(("team.verdict." + check.verdict) as MessageKey)})</li>
              {/each}
            </ul>
          {/if}

          {#if run.workers.length > 0}
            <ul class="workers" aria-label={t("team.workers")}>
              {#each run.workers as worker (worker.id)}
                <li>
                  <p class="line">
                    <strong>{worker.title}</strong>
                    <span class={"tag " + worker.state}>{t(("tstate." + worker.state) as MessageKey)}</span>
                    <span class="muted">{t("team.worker_steps", worker.steps, worker.attempts)}{#if worker.machine}{" "}· {worker.machine}{/if}</span>
                  </p>
                  <p class="muted">{t("team.writes", worker.write_set.join(", "))}</p>
                  {#each heldLines(worker) as line (line)}<p class="warn">{t("team.held", line)}</p>{/each}
                  {#if worker.error}<p class="warn">{worker.error}</p>{/if}
                  {#if allowed && canRetry(worker)}
                    <button type="button" class="button" disabled={busy} onclick={() => post(run, "retry", { worker: worker.id })}>{t("team.retry")}<span class="visually-hidden"> {worker.title}</span></button>
                    <button type="button" class="button" disabled={busy} onclick={() => post(run, "drop", { worker: worker.id })}>{t("team.drop")}<span class="visually-hidden"> {worker.title}</span></button>
                  {/if}
                </li>
              {/each}
            </ul>
          {/if}

          {#if run.checks.length > 0}
            <ul aria-label={t("team.check_results")}>
              {#each run.checks as check (check.name)}<li>{check.ok ? t("team.check_ok", check.name) : t("team.check_failed", check.name)}</li>{/each}
            </ul>
          {/if}

          {#if run.phase === "waiting_merge"}
            <h3>{t("team.merge_title")}</h3>
            <p class="muted">{t("team.merge_hint")}</p>
            <ul aria-label={t("team.merge_title")}>
              {#each mergeLines(run) as line (line.path)}<li><code>{line.path}</code> ({t(("team.how." + line.how) as MessageKey)})</li>{/each}
            </ul>
          {/if}

          {#if run.asks}
            <form onsubmit={(event) => { event.preventDefault(); void reply(run); }}>
              <p><strong>{t("team.asks")}</strong> {run.reason}</p>
              <label>{t("team.your_answer")}<input type="text" bind:value={answer} /></label>
              <button type="submit" class="button" disabled={busy || !answer.trim()}>{t("team.answer")}</button>
            </form>
          {/if}

          <div class="line">
            {#if allowed && run.phase === "waiting_plan"}
              <button type="button" class="button primary" disabled={busy} onclick={() => post(run, "approve")}>{t("team.approve")}</button>
              <button type="button" class="button" disabled={busy} onclick={() => post(run, "refuse")}>{t("team.refuse")}</button>
            {/if}
            {#if allowed && run.phase === "waiting_merge"}
              <button type="button" class="button primary" disabled={busy} onclick={() => post(run, "merge")}>{t("team.merge")}</button>
            {/if}
            {#if open(run)}
              {#if confirming === "stop:" + run.id}
                {@render confirm("stop:" + run.id, t("team.stop_confirm"), t("team.stop_yes"), () => post(run, "stop"))}
              {:else}
                <button type="button" class="button" disabled={busy} onclick={() => (confirming = "stop:" + run.id)}>{t("team.stop")}</button>
              {/if}
            {/if}
            {#if allowed}
              {#if confirming === "discard:" + run.id}
                {@render confirm("discard:" + run.id, t(run.project_changed ? "team.discard_confirm_merged" : "team.discard_confirm"), t("team.discard_yes"), () => post(run, "discard"))}
              {:else}
                <button type="button" class="button" disabled={busy} onclick={() => (confirming = "discard:" + run.id)}>{t("team.discard")}</button>
              {/if}
            {/if}
            {#if needsPerson(run)}<span class="tag attention">{t("team.waiting_you")}</span>{/if}
          </div>
        </li>
      {/each}
    </ul>
  {/if}
</section>

<style>
  .team {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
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

  .problem {
    color: var(--color-danger);
  }

  .cards,
  .workers {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .budget {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    max-width: 24rem;
  }

  .card,
  .start {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-surface);
  }

  .workers li {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    padding: var(--space-2) var(--space-3);
    border-left: 3px solid var(--color-border-strong);
    border-radius: var(--radius-sm);
    background: var(--color-bg);
  }

  .card ul:not(.workers) {
    margin: 0;
    padding-left: var(--space-5);
    font-size: var(--text-sm);
  }

  .line {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .tag {
    padding: 0 var(--space-2);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
    font-size: var(--text-xs);
    font-weight: 600;
  }

  .tag.running {
    border-color: var(--color-accent);
    color: var(--color-accent-text);
  }

  .tag.failed,
  .tag.blocked {
    border-color: var(--color-danger);
    color: var(--color-danger);
  }

  .tag.attention {
    border-color: var(--color-border-strong);
    background: var(--color-warning-soft);
  }

  .warn {
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-sm);
    background: var(--color-warning-soft);
    font-size: var(--text-sm);
  }

  form {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  label {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    font-weight: 600;
  }

  input[type="text"],
  input[type="number"],
  select,
  textarea {
    max-width: 28rem;
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    font-weight: 400;
  }

  textarea {
    width: 100%;
    max-width: 100%;
    resize: vertical;
  }

  .button {
    align-self: flex-start;
  }

  .line > .button,
  .confirm .button {
    align-self: auto;
  }
</style>
