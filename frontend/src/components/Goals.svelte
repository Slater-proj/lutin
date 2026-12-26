<script lang="ts">
  // The goals page (V2 RUNTIME-014), a part of the Agents screen (#/agents/goals): the persistent goals as GET /goals gives them, each with its state in
  // words, its criteria, the journal of the verdicts of the judge, how much evidence it keeps and what is left of its budget. Creating a goal, pausing,
  // continuing (with more budget), accepting and cancelling are for a session with the configurator right (the controls are not drawn otherwise). A goal
  // starts only here or through the API, never because the model decided it. Read again every 3 s while one is at work, every 15 s otherwise.
  import NewForm from "./NewForm.svelte";
  import EmptyGuide from "./EmptyGuide.svelte";
  import { onDestroy, onMount } from "svelte";
  import { api } from "../lib/api";
  import {
    actionsFor,
    continueBody,
    creatable,
    creationBody,
    CYCLES_RANGE,
    goalsDelay,
    HOURS_RANGE,
    needsPerson,
    type Goal,
    type GoalAction,
  } from "../lib/goals";
  import { t, type MessageKey } from "../lib/messages";
  import { loadRights, may } from "../lib/rights.svelte";
  import { explainError } from "../lib/session_rights";
  import { shownMoment } from "../lib/tasks";

  type Listing = { available: boolean; notice: string; goals: Goal[] };

  let data = $state<Listing | null>(null);
  const allowed = $derived(may());
  let busy = $state(false);
  let problem = $state(""); // why the last action was refused: it stays until the next one
  let unread = $state(""); // why the goals could not be read: gone with the next reading
  let left = false; // the screen was closed: a reading still on its way sets no new timer
  let notice = $state("");
  let asking = $state(""); // "<goal id>:<action>": the action waiting for its second click, or the form of « continue »
  let projects = $state<{ id: string; name: string }[]>([]);
  let timer: ReturnType<typeof setTimeout> | undefined;

  let title = $state("");
  let goalText = $state("");
  let criteria = $state("");
  let project = $state("");
  let hours = $state<number>(HOURS_RANGE.start);
  let cycles = $state<number>(CYCLES_RANGE.start);
  let autonomous = $state(false);
  let making = $state(false); // the form is open

  function start(key: "notes" | "guide"): void {
    title = t(`goals.start_${key}`);
    goalText = t(`goals.start_${key}_goal`);
    criteria = t(`goals.start_${key}_criteria`);
  }
  let note = $state("");
  let moreHours = $state<number | null>(null);
  let moreCycles = $state<number | null>(null);

  const form = $derived({ title, goal: goalText, criteria, project, hours, cycles, autonomous });
  const waiting = $derived((data?.goals ?? []).filter((goal) => needsPerson(goal)).length);
  const working = $derived((data?.goals ?? []).filter((goal) => goal.state === "running" || goal.state === "planning").length);

  async function load(): Promise<void> {
    clearTimeout(timer);
    try {
      data = await api<Listing>("GET", "/goals");
      unread = "";
    } catch (cause) {
      unread = explainError(cause);
    }
    if (left) return;
    timer = setTimeout(() => void load(), goalsDelay(data?.goals ?? []));
  }

  async function act(action: () => Promise<void>): Promise<void> {
    if (busy) return;
    busy = true;
    problem = "";
    notice = "";
    try {
      await action();
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }

  function resetAsking(): void {
    asking = "";
    note = "";
    moreHours = null;
    moreCycles = null;
  }

  const create = (event: SubmitEvent): Promise<void> => {
    event.preventDefault();
    return act(async () => {
      await api("POST", "/goals", creationBody(form));
      title = goalText = criteria = "";
      autonomous = false;
      notice = t("goals.created");
      await load();
    });
  };

  const steer = (goal: Goal, action: GoalAction): Promise<void> =>
    act(async () => {
      const path = "/goals/" + encodeURIComponent(goal.id);
      if (action === "delete") await api("DELETE", path);
      else if (action === "cancel") await api("POST", path + "/action", { action });
      else if (action === "accept") await api("POST", path + "/action", note.trim() ? { action, note: note.trim() } : { action });
      else if (action === "continue") await api("POST", path + "/action", continueBody({ note, hours: moreHours, cycles: moreCycles }));
      else await api("POST", path + "/action", { action });
      resetAsking();
      await load();
    });

  const budgetText = (goal: Goal): string => t("goals.budget", goal.hours_worked, goal.budget.hours ?? 0, goal.cycles, goal.budget.cycles ?? 0);

  onMount(() => {
    void load();
    void loadRights();
    api<{ projects: { id: string; name: string; usable: boolean }[]; current: string }>("GET", "/projects")
      .then((answer) => {
        projects = answer.projects.filter((entry) => entry.usable);
        project = (answer.projects.find((entry) => entry.id === answer.current && entry.usable) ?? projects[0])?.id ?? "";
      })
      .catch(() => undefined);
  });
  onDestroy(() => {
    left = true;
    clearTimeout(timer);
  });
</script>

<section class="goals" aria-labelledby="goals-title">
  <h2 id="goals-title">{t("goals.title")}</h2>
  <p class="muted">{t("goals.intro")}</p>
  {#if problem || unread}<p class="problem" role="alert">{problem || unread}</p>{/if}
  {#if notice}<p class="muted" role="status">{notice}</p>{/if}
  {#if data && !data.available && data.notice}<p class="muted" role="status">{data.notice}</p>{/if}

  {#if data === null}
    <p class="muted">{t("diag.loading")}</p>
  {:else}
    {#if working || waiting}<p class="summary" role="status">{t("goals.summary", working, waiting)}</p>{/if}
    {#if data.goals.length === 0}
      {#if !making}
        <EmptyGuide icon="agents" text={t("goals.none")} mark="goals-empty" action={allowed ? t("goals.new") : ""} onaction={() => (making = true)}
          starts={[{ label: t("goals.start_notes"), use: () => start("notes") }, { label: t("goals.start_guide"), use: () => start("guide") }]} />
      {/if}
    {:else}
      <ul class="cards" aria-label={t("goals.list")}>
        {#each data.goals as goal (goal.id)}
          {@const name = goal.title || goal.goal}
          <li class="card">
            <p class="line">
              <strong>{name}</strong>
              <span class="tag">{t(("tstate." + goal.state) as MessageKey)}</span>
              {#if goal.verdict}<span class="tag">{t(("verdict." + goal.verdict) as MessageKey)}</span>{/if}
              <span class="tag">{goal.autonomous ? t("goals.mode_write") : t("goals.mode_read")}</span>
            </p>
            {#if goal.title}<p>{goal.goal}</p>{/if}
            <h3>{t("goals.criteria")}</h3>
            <ul class="criteria">
              {#each goal.criteria as criterion, index (index)}<li>{criterion}</li>{/each}
            </ul>
            <p class="muted">{budgetText(goal)} · {t("goals.evidence", goal.evidence)}</p>
            {#if goal.question}<p><strong>{t("goals.asks")}</strong> {goal.question}</p>{/if}
            {#if goal.hint}<p><strong>{t("goals.hint")}</strong> {goal.hint}</p>{/if}
            {#if goal.reason}<p class="muted">{goal.reason}</p>{/if}
            {#if goal.wait_until}<p class="muted">{t("goals.wait_until", shownMoment(goal.wait_until))}</p>{/if}
            <details>
              <summary>{t("goals.journal")} ({goal.journal.length})</summary>
              {#if goal.journal.length === 0}
                <p class="empty">{t("goals.journal_none")}</p>
              {:else}
                <ol class="journal">
                  {#each [...goal.journal].reverse() as entry, index (index)}
                    <li>
                      <strong>{t("goals.cycle", entry.cycle)}</strong> · {t(("verdict." + entry.verdict) as MessageKey)} · {shownMoment(entry.time)}
                      <br />{entry.reason}{#if entry.claimed}<br /><span class="muted">{t("goals.claimed")}</span>{/if}
                    </li>
                  {/each}
                </ol>
              {/if}
            </details>
            <div class="line">
              {#if goal.conversation}<a class="button quiet" href={"#/chat/" + goal.conversation}>{t("goals.see_conversation")}<span class="visually-hidden"> : {name}</span></a>{/if}
              {#if allowed}
                {#each actionsFor(goal.state) as action (action)}
                  {#if action === "pause"}
                    <button type="button" class="button" disabled={busy} onclick={() => steer(goal, action)}>{t("goals.pause")}<span class="visually-hidden"> : {name}</span></button>
                  {:else if asking !== goal.id + ":" + action}
                    <button type="button" class={action === "cancel" || action === "delete" ? "button danger" : "button"} disabled={busy} onclick={() => { resetAsking(); asking = goal.id + ":" + action; }}
                      >{t(("goals." + action) as MessageKey)}<span class="visually-hidden"> : {name}</span></button
                    >
                  {/if}
                {/each}
              {/if}
            </div>
            {#if allowed && asking === goal.id + ":continue"}
              <form class="ask" onsubmit={(event) => { event.preventDefault(); void steer(goal, "continue"); }}>
                <label>{t("goals.continue_note")}<textarea rows="2" bind:value={note}></textarea></label>
                <label>{t("goals.add_hours")}<input type="number" min="1" max={HOURS_RANGE.max} bind:value={moreHours} /></label>
                <label>{t("goals.add_cycles")}<input type="number" min="1" max={CYCLES_RANGE.max} bind:value={moreCycles} /></label>
                <div class="line">
                  <button type="submit" class="button primary" disabled={busy}>{t("goals.continue")}</button>
                  <button type="button" class="button" onclick={resetAsking}>{t("chat.cancel")}</button>
                </div>
              </form>
            {:else if allowed && asking === goal.id + ":accept"}
              <div class="ask" role="group" aria-label={t("goals.accept_confirm")}>
                <p>{t("goals.accept_confirm")}</p>
                <label>{t("goals.accept_note")}<textarea rows="2" bind:value={note}></textarea></label>
                <div class="line">
                  <button type="button" class="button primary" disabled={busy} onclick={() => steer(goal, "accept")}>{t("goals.accept_yes")}</button>
                  <button type="button" class="button" onclick={resetAsking}>{t("chat.cancel")}</button>
                </div>
              </div>
            {:else if allowed && asking === goal.id + ":cancel"}
              <div class="ask" role="group" aria-label={t("goals.cancel_confirm")}>
                <p>{t("goals.cancel_confirm")}</p>
                <div class="line">
                  <button type="button" class="button danger" disabled={busy} onclick={() => steer(goal, "cancel")}>{t("goals.cancel_yes")}</button>
                  <button type="button" class="button" onclick={resetAsking}>{t("chat.cancel")}</button>
                </div>
              </div>
            {:else if allowed && asking === goal.id + ":delete"}
              <div class="ask" role="group" aria-label={t("goals.delete_confirm")}>
                <p>{t("goals.delete_confirm")}</p>
                <div class="line">
                  <button type="button" class="button danger" disabled={busy} onclick={() => steer(goal, "delete")}>{t("goals.delete_yes")}</button>
                  <button type="button" class="button" onclick={resetAsking}>{t("chat.cancel")}</button>
                </div>
              </div>
            {/if}
          </li>
        {/each}
      </ul>
    {/if}

    {#if allowed}
      <NewForm title={t("goals.new")} empty={data.goals.length === 0} bind:opened={making}>
      <form class="add" onsubmit={create}>
        <h3>{t("goals.new")}</h3>
        <label for="goal-title">{t("goals.f_title")}</label>
        <input id="goal-title" type="text" bind:value={title} maxlength="80" autocomplete="off" />
        <label for="goal-goal">{t("goals.f_goal")}</label>
        <textarea id="goal-goal" rows="3" bind:value={goalText} maxlength="4000" required></textarea>
        <label for="goal-criteria">{t("goals.f_criteria")}</label>
        <textarea id="goal-criteria" rows="4" bind:value={criteria} aria-describedby="goal-criteria-help" required></textarea>
        <p class="muted" id="goal-criteria-help">{t("goals.f_criteria_help")}</p>
        {#if projects.length}
          <label for="goal-project">{t("goals.f_project")}</label>
          <select id="goal-project" bind:value={project}>
            {#each projects as entry (entry.id)}<option value={entry.id}>{entry.name}</option>{/each}
          </select>
        {:else}
          <p class="empty">{t("goals.no_project")}</p>
        {/if}
        <label for="goal-hours">{t("goals.f_hours")}</label>
        <input id="goal-hours" type="number" min={HOURS_RANGE.min} max={HOURS_RANGE.max} bind:value={hours} />
        <label for="goal-cycles">{t("goals.f_cycles")}</label>
        <input id="goal-cycles" type="number" min={CYCLES_RANGE.min} max={CYCLES_RANGE.max} bind:value={cycles} />
        <label class="inline"><input type="checkbox" bind:checked={autonomous} aria-describedby="goal-auto-help" /> {t("goals.f_auto")}</label>
        <p class="muted" id="goal-auto-help">{t("goals.f_auto_help")}</p>
        <div class="line"><button type="submit" class="button primary" disabled={busy || !creatable(form)}>{t("goals.create")}</button></div>
      </form>
      </NewForm>
    {/if}
  {/if}
</section>

<style>
  .goals {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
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

  .problem {
    color: var(--color-danger);
  }

  .summary {
    font-weight: 600;
  }

  .empty {
    padding: var(--space-4);
    border: 1px dashed var(--color-border-strong);
    border-radius: var(--radius-lg);
    color: var(--color-text-muted);
  }

  .cards {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .card,
  .add {
    position: relative;
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-bg);
  }

  .add {
    background: var(--color-surface);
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

  .criteria,
  .journal {
    margin: 0;
    padding-left: var(--space-5);
  }

  .journal {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    font-size: var(--text-sm);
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

  .ask {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
  }

  label {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    font-weight: 600;
  }

  .add > label:not(.inline) {
    display: block;
  }

  label.inline {
    flex-direction: row;
    align-items: center;
    min-height: var(--target);
    font-weight: 400;
  }

  input[type="text"],
  input[type="number"],
  select,
  textarea {
    max-width: 28rem;
    min-height: var(--target);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    color: var(--color-text);
    font: inherit;
    font-weight: 400;
  }

  textarea {
    width: 100%;
    max-width: 100%;
    resize: vertical;
  }

  input[type="checkbox"] {
    accent-color: var(--color-accent);
  }

  .danger {
    background: var(--color-danger-soft);
    color: var(--color-danger);
  }
</style>
