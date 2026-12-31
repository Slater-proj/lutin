<script lang="ts">
  // Team mode (V2 UI-004, ADR 0028): a planner proposes a plan, workers write in workspaces of their own, the project's checks judge, and nothing
  // reaches the project before the person merges. Off by default: the page then says so and, to the machine itself, offers the switch. Following a
  // run, answering a worker and stopping a run are open to any session; starting one, approving the plan, retrying a worker, changing the
  // budget, merging and discarding need the configurator right (lib/rights: the button is not drawn once the rights say no). How many agents work at
  // once is asked here and bounded by the machine (TeamRoomBar, ADR 0051); each agent is a card (TeamAgent). The page reads
  // again every 3 s while a run is at work, every 30 s otherwise.
  import { onDestroy, onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { language, t, type MessageKey } from "../lib/messages";
  import { loadRights, may } from "../lib/rights.svelte";
  import { explainError } from "../lib/session_rights";
  import { goesOnline, mergeLines, needsPerson, parseChecks, planOfOne, share, teamDelay, type PlanWorker, type Profile, type TeamRun } from "../lib/team";
  import AgentProfiles from "./AgentProfiles.svelte";
  import FileChanges from "./FileChanges.svelte";
  import Icon from "./Icon.svelte";
  import TeamAgent from "./TeamAgent.svelte";
  import TeamFlow from "./TeamFlow.svelte";
  import TeamRoomBar from "./TeamRoomBar.svelte";

  let runs = $state<TeamRun[] | null>(null);
  let off = $state(false);
  const allowed = $derived(may());
  let budgetOf = $state(""); // the run whose budget is being changed
  let newHours = $state(4);
  let newSteps = $state(300);
  let newAgents = $state(1);
  let projects = $state<{ id: string; name: string }[]>([]);
  let project = $state("");
  let goal = $state("");
  let checksText = $state("");
  let hours = $state(4);
  let steps = $state(300);
  let agents = $state(1);
  let helpers = $state(0);
  let review = $state(false);
  let who = $state(""); // the profile of the one agent that does it all; "": a planner shares the work
  let profiles = $state<Profile[]>([]);
  let showProfiles = $state(false);
  let drafts = $state<Record<string, PlanWorker[]>>({}); // the plan of a run as the person changed it, before approving it
  let answer = $state("");
  let confirming = $state(""); // "stop:<id>" or "discard:<id>": the action waiting for its second click
  let busy = $state(false);
  // the run whose plan was just approved: its workspace is a copy of the project, which takes a while for a big one
  let preparing = $state("");
  let problem = $state(""); // why the last action was refused: it stays until the next one
  let unread = $state(""); // why the runs could not be read: gone with the next reading
  let left = false;
  let timer: ReturnType<typeof setTimeout> | undefined;

  async function load(): Promise<void> {
    clearTimeout(timer);
    try {
      // asked first while the mode is off: its routes then answer 404, which a browser writes in its console at each visit
      if (off || runs === null) {
        const settings = await api<{ team_mode?: boolean }>("GET", "/settings").catch(() => null);
        off = settings?.team_mode === false;
      }
      runs = off ? [] : (await api<{ teams: TeamRun[] }>("GET", "/team")).teams;
      unread = "";
    } catch (cause) {
      if (cause instanceof ApiError && cause.code === "team_mode_off") {
        off = true;
        runs = [];
      } else unread = explainError(cause);
    }
    if (left) return; // the screen was closed while the runs were read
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
      const checks = parseChecks(checksText);
      const chosen = profiles.find((profile) => profile.id === who);
      const plan = chosen ? { plan: planOfOne(goal, chosen.name, chosen.id, checks) } : {};
      await api("POST", "/team", { project, goal, checks, hours, steps, agents: chosen ? 1 : agents, helpers, review, ...plan });
      goal = "";
    });
  const open = (run: TeamRun): boolean => run.state === "running" || run.state === "waiting_approval" || run.state === "blocked" || run.state === "paused";

  const money = (value: number): string => new Intl.NumberFormat(language(), { style: "currency", currency: "USD" }).format(value);
  const hoursText = (hours: number): string => new Intl.NumberFormat(language(), { maximumFractionDigits: 1 }).format(hours);

  function editBudget(run: TeamRun): void {
    budgetOf = run.id;
    newHours = run.limits.hours ?? 4;
    newSteps = run.limits.steps ?? 300;
    newAgents = run.limits.agents ?? 1;
  }

  async function loadProfiles(): Promise<void> {
    profiles = (await api<{ profiles: Profile[] }>("GET", "/agent-profiles")).profiles;
  }

  /** The agents of a plan to approve: the person's version once something was changed. */
  const planned = (run: TeamRun): PlanWorker[] => drafts[run.id] ?? run.plan.workers ?? [];

  function change(run: TeamRun, id: string, part: Partial<PlanWorker>): void {
    drafts[run.id] = planned(run).map((worker) => (worker.id === id ? { ...worker, ...part } : worker));
  }

  function takeOut(run: TeamRun, id: string): void {
    drafts[run.id] = planned(run)
      .filter((worker) => worker.id !== id)
      .map((worker) => ({ ...worker, depends_on: worker.depends_on.filter((other) => other !== id) }));
  }

  async function approve(run: TeamRun): Promise<void> {
    const changed = drafts[run.id];
    preparing = run.id;
    if (await post(run, "approve", changed ? { plan: { ...run.plan, workers: changed } } : {})) delete drafts[run.id];
    preparing = "";
  }

  async function saveBudget(run: TeamRun): Promise<void> {
    if (await post(run, "limits", { hours: newHours, steps: newSteps, agents: newAgents })) budgetOf = "";
  }

  async function reply(run: TeamRun): Promise<void> {
    if (await post(run, "answer", { text: answer })) answer = "";
  }

  onMount(() => {
    void load();
    void loadRights();
    void loadProfiles().catch(() => undefined);
    void api<{ projects: { id: string; name: string }[] }>("GET", "/projects")
      .then((answer) => {
        projects = answer.projects;
        project = project || (projects[0]?.id ?? "");
      })
      .catch(() => undefined);
  });
  onDestroy(() => {
    left = true;
    clearTimeout(timer);
  });
</script>

{#snippet leaves(id: string)}
  {@const profile = profiles.find((one) => one.id === id)}
  {#if profile && goesOnline(profile)}<p class="warn"><Icon name="info" size={16} />{" "}{t("team.program_sends", profile.name, money(profile.budget))}</p>{/if}
{/snippet}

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
  <p class="unmeasured"><Icon name="info" size={16} />{t("team.not_measured")}</p>
  {#if problem || unread}<p class="problem" role="alert">{problem || unread}</p>{/if}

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
        <label>{t("team.who")}
          <select bind:value={who}>
            <option value="">{t("team.who_planner")}</option>
            {#each profiles as profile (profile.id)}<option value={profile.id}>{t("team.who_alone", profile.name)}</option>{/each}
          </select>
        </label>
        {#if who === ""}
          <fieldset class="howmany">
            <legend>{t("team.agents_at_once")}</legend>
            {#each [1, 2, 3, 4] as number (number)}
              <label class:on={agents === number}><input type="radio" name="team-agents" value={number} bind:group={agents} /><span>{number}</span></label>
            {/each}
          </fieldset>
          <p class="muted">{t("team.agents_at_once_hint")}</p>
          <TeamRoomBar {agents} />
        {/if}
        <details>
          <summary>{t("team.more_options")}</summary>
          <div class="options">
            <label>{t("team.hours")}<input type="number" min="1" max="72" bind:value={hours} /></label>
            <label>{t("team.steps")}<input type="number" min="1" max="5000" bind:value={steps} /></label>
            <label>{t("team.helpers")}<input type="number" min="0" max="4" bind:value={helpers} /></label>
          </div>
          <p class="muted">{t("team.helpers_hint")}</p>
        </details>
        <label class="check"><input type="checkbox" bind:checked={review} />{t("team.review")}</label>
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
          {#if run.goal !== run.title}<p class="muted">{run.goal}</p>{/if}
          {#if run.reason && run.state !== "completed" && !run.asks}<p class="muted">{run.reason}</p>{/if}
          {#if run.phase !== "waiting_plan"}<TeamFlow {run} />{/if}
          {#if run.waiting_for_room}<p class="room-wait" role="status"><Icon name="info" size={16} />{run.waiting_for_room}</p>{/if}
          <p class="muted" role="status">
            {t("team.budget_steps", run.usage.steps, run.limits.steps ?? 0)} ({t("percent", share(run.usage.steps, run.limits.steps))}) ·
            {t("team.budget_hours", hoursText(run.usage.hours), run.limits.hours ?? 0)} ({t("percent", share(run.usage.hours, run.limits.hours))})
          </p>
          {#if allowed && open(run)}
            {#if budgetOf === run.id}
              <form class="budget" aria-label={t("team.budget_change")} onsubmit={(event) => { event.preventDefault(); void saveBudget(run); }}>
                <p class="muted">{t("team.budget_hint")}</p>
                <label>{t("team.hours")}<input type="number" min="1" max="72" bind:value={newHours} /></label>
                <label>{t("team.steps")}<input type="number" min="1" max="5000" bind:value={newSteps} /></label>
                <label>{t("team.agents_at_once")}<input type="number" min="1" max="4" bind:value={newAgents} /></label>
                <TeamRoomBar agents={newAgents} />
                <span class="line">
                  <button type="submit" class="button primary" disabled={busy}>{t("team.budget_save")}</button>
                  <button type="button" class="button" onclick={() => (budgetOf = "")}>{t("chat.cancel")}</button>
                </span>
              </form>
            {:else}
              <p><button type="button" class="button" disabled={busy} onclick={() => editBudget(run)}>{t("team.budget_change")}</button></p>
            {/if}
          {/if}
          {#each run.notices as notice, index (index)}<p class="warn">{notice}</p>{/each}

          {#if run.phase === "waiting_plan"}
            <h3>{t("team.plan")}</h3>
            <p class="muted">{t("team.plan_hint")}</p>
            <ul aria-label={t("team.checks")}>
              {#each run.plan_card as check (check.name)}
                <li><code>{check.name}</code>: <code>{check.command}</code> ({t(("team.verdict." + check.verdict) as MessageKey)})</li>
              {/each}
            </ul>
          {/if}

          {#if run.phase === "waiting_plan"}
            {#if drafts[run.id]}<p class="muted" role="status">{t("team.plan_changed")}</p>{/if}
            <ul class="workers" aria-label={t("team.workers")}>
              {#each planned(run) as worker (worker.id)}
                <li class="planned">
                  <p class="line">
                    <span class="face"><Icon name="agents" size={18} /></span>
                    <strong>{worker.title}</strong>
                    <span class="muted">{worker.write_set.includes(".") ? t("team.writes_all") : worker.write_set.length > 0 ? t("team.writes", worker.write_set.join(", ")) : t("team.profile_reads")}{#if worker.depends_on.length > 0}{" "}· {t("team.after", worker.depends_on.join(", "))}{/if}</span>
                  </p>
                  {#if allowed}
                    <label>{t("team.plan_brief")}<textarea rows="2" value={worker.brief} oninput={(event) => change(run, worker.id, { brief: event.currentTarget.value })}></textarea></label>
                    <span class="line">
                      <label class="inline">{t("team.profile")}
                        <select value={worker.profile} onchange={(event) => change(run, worker.id, { profile: event.currentTarget.value })}>
                          {#each profiles as profile (profile.id)}<option value={profile.id}>{profile.name}</option>{/each}
                        </select>
                      </label>
                      {#if planned(run).length > 1}<button type="button" class="button quiet" onclick={() => takeOut(run, worker.id)}>{t("team.plan_remove")}<span class="visually-hidden"> {worker.title}</span></button>{/if}
                    </span>
                  {:else}<p class="muted">{worker.brief}</p>{/if}
                  {@render leaves(worker.profile)}
                </li>
              {/each}
            </ul>
          {:else if run.workers.length > 0}
            <ul class="workers" aria-label={t("team.workers")}>
              {#each run.workers as worker (worker.id)}
                <TeamAgent {run} {worker} {allowed} {busy} act={(action, body) => post(run, action, body)} />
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
            <ul class="result" aria-label={t("team.merge_title")}>
              {#each mergeLines(run) as line (line.path)}<li><FileChanges workspace={run.integration} files={[line.path]} note={t(("team.how." + line.how) as MessageKey)} /></li>{/each}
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
              <button type="button" class="button primary" disabled={busy} onclick={() => approve(run)}>{t("team.approve")}</button>
              <button type="button" class="button" disabled={busy} onclick={() => post(run, "refuse")}>{t("team.refuse")}</button>
            {/if}
            {#if allowed && run.phase === "waiting_merge"}
              <button type="button" class="button primary" disabled={busy} onclick={() => post(run, "merge")}>{t("team.merge")}</button>
            {/if}
            {#if run.phase === "working" && run.state === "paused"}
              {#if allowed}<button type="button" class="button primary" disabled={busy} onclick={() => post(run, "resume")}>{t("team.resume_all")}</button>{/if}
            {:else if run.phase === "working" && run.state === "running"}
              <button type="button" class="button" disabled={busy} onclick={() => post(run, "pause")}>{t("team.pause_all")}</button>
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
            {#if preparing === run.id}
              <span class="muted" role="status"><span class="dots" aria-hidden="true"><i></i><i></i><i></i></span> {t("team.preparing")}</span>
            {:else if needsPerson(run)}<span class="tag attention">{t("team.waiting_you")}</span>{/if}
          </div>
        </li>
      {/each}
    </ul>
    <p>
      <button type="button" class="button quiet" aria-expanded={showProfiles} onclick={() => (showProfiles = !showProfiles)}><Icon name="team" size={16} /> {t("team.profiles")}</button>
    </p>
    {#if showProfiles}<AgentProfiles {profiles} onchange={loadProfiles} />{/if}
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

  .unmeasured,
  .room-wait {
    display: flex;
    align-items: flex-start;
    gap: var(--space-2);
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-sm);
    background: var(--color-waiting-soft);
    font-size: var(--text-sm);
  }

  .howmany {
    display: flex;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    border: 0;
  }

  .howmany legend {
    padding: 0 0 var(--space-1);
    font-weight: 600;
  }

  .howmany label {
    position: relative;
    align-items: center;
    justify-content: center;
    width: 3rem;
    min-height: var(--target);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    cursor: pointer;
  }

  .howmany label.on {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
  }

  .howmany input {
    position: absolute;
    inset: 0;
    margin: 0;
    opacity: 0;
    cursor: pointer;
  }

  .howmany label:has(:focus-visible) {
    outline: 2px solid var(--color-focus);
    outline-offset: 2px;
  }

  .options {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(12rem, 1fr));
    gap: var(--space-3);
    padding: var(--space-2) 0;
  }

  summary {
    color: var(--color-accent-text);
    cursor: pointer;
  }

  .check,
  .inline {
    flex-direction: row;
    align-items: center;
    font-weight: 400;
  }

  .face {
    display: inline-flex;
    padding: var(--space-1);
    border-radius: var(--radius-sm);
    background: var(--color-surface-raised);
    color: var(--color-agent);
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

  .planned {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    padding: var(--space-2) var(--space-3);
    border-left: 3px solid var(--color-border-strong);
    border-radius: var(--radius-sm);
    background: var(--color-bg);
  }

  .card .result {
    padding: 0;
    list-style: none;
  }

  .card ul:not(.workers, .result) {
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
