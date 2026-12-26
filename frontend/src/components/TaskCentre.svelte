<script lang="ts">
  // The task centre (V2 UI-001), the first tab of the Agents screen: the missions (GET /missions), the scheduled tasks (GET /scheduled-tasks) and the
  // followed commands (the FollowedJobs component, reused) seen together, each with its state in words as the server gives it, its length, its
  // last error, and a link to its conversation. Starting, changing and deleting stay in their own tabs (nothing is duplicated here). Stopping is
  // offered where the API allows it: a mission by any session (a second click first), a task at work only by a session with the configurator
  // right (the button is not drawn otherwise). The page reads again every 3 s while something is at work, every 30 s otherwise.
  import { onDestroy, onMount } from "svelte";
  import { api } from "../lib/api";
  import { duration } from "../lib/diagnostics";
  import { language, t, type MessageKey } from "../lib/messages";
  import { loadRights, may } from "../lib/rights.svelte";
  import { explainError } from "../lib/session_rights";
  import { centreDelay, lastRun, missionEnded, missionSeconds, needsAttention, tally, type MissionSummary } from "../lib/task_centre";
  import { shownMoment, type ScheduledTask } from "../lib/tasks";
  import FollowedJobs from "./FollowedJobs.svelte";
  import StartHere from "./StartHere.svelte";
  import TaskTree from "./TaskTree.svelte";

  const lang = language();
  let missions = $state<MissionSummary[] | null>(null);
  let tasks = $state<ScheduledTask[] | null>(null);
  let now = $state(Date.now() / 1000);
  const allowed = $derived(may());
  let stopping = $state(""); // "mission:<id>" or "task:<id>": the stop waiting for its second click
  let busy = $state(false);
  let problem = $state(""); // why the last stop was refused: it stays until the next one
  let unread = $state(""); // why the tasks could not be read: gone with the next reading
  let left = false; // the screen was closed: a reading still on its way sets no new timer
  let timer: ReturnType<typeof setTimeout> | undefined;

  const counts = $derived(tally(missions ?? [], tasks ?? []));

  async function load(): Promise<void> {
    clearTimeout(timer);
    const [seenMissions, seenTasks] = await Promise.allSettled([api<{ missions: MissionSummary[] }>("GET", "/missions"), api<{ tasks: ScheduledTask[] }>("GET", "/scheduled-tasks")]);
    if (seenMissions.status === "fulfilled") missions = seenMissions.value.missions;
    if (seenTasks.status === "fulfilled") tasks = seenTasks.value.tasks;
    const failed = [seenMissions, seenTasks].find((answer) => answer.status === "rejected");
    unread = failed ? explainError((failed as PromiseRejectedResult).reason) : "";
    now = Date.now() / 1000;
    if (left) return;
    timer = setTimeout(() => void load(), centreDelay(missions ?? [], tasks ?? []));
  }

  async function act(action: () => Promise<void>): Promise<void> {
    if (busy) return;
    busy = true;
    problem = "";
    try {
      await action();
    } catch (cause) {
      problem = explainError(cause);
    }
    stopping = "";
    busy = false;
  }

  const stopMission = (mission: MissionSummary): Promise<void> =>
    act(async () => {
      missions = (await api<{ missions: MissionSummary[] }>("POST", `/missions/${encodeURIComponent(mission.id)}/stop`, {})).missions;
    });

  const stopTask = (task: ScheduledTask): Promise<void> =>
    act(async () => {
      await api("POST", `/scheduled-tasks/${encodeURIComponent(task.id)}/stop`, {});
      await load();
    });

  onMount(() => {
    void load();
    void loadRights();
  });
  onDestroy(() => {
    left = true;
    clearTimeout(timer);
  });
</script>

{#snippet confirm(question: string, yes: string, run: () => Promise<void>)}
  <span class="confirm" role="group" aria-label={question}>
    <span>{question}</span>
    <button type="button" class="button danger" disabled={busy} onclick={run}>{yes}</button>
    <button type="button" class="button" onclick={() => (stopping = "")}>{t("chat.cancel")}</button>
  </span>
{/snippet}

<section class="centre" aria-labelledby="centre-title">
  <h2 id="centre-title">{t("centre.title")}</h2>
  <p class="muted">{t("centre.intro")}</p>
  {#if problem || unread}<p class="problem" role="alert">{problem || unread}</p>{/if}
  {#if missions === null && tasks === null}<p class="summary" role="status">{t("diag.loading")}</p>
  {:else if counts.working || counts.waiting}<p class="summary" role="status">{t("centre.summary", counts.working, counts.waiting)}</p>{/if}

  {#if missions?.length === 0 && tasks?.length === 0}<p class="empty">{t("centre.nothing")}</p>{/if}

  {#if missions?.length}
    <h3>{t("centre.missions")}</h3>
    <ul class="cards" aria-label={t("centre.missions")}>
      {#each missions as mission (mission.id)}
        {@const seconds = missionSeconds(mission, now)}
        <li class="card">
          <p class="line">
            <strong>{mission.name}</strong>
            <span class={"tag " + mission.state}>{t(("missions.state." + mission.state) as MessageKey)}</span>
          </p>
          <p class="muted">
            {t("missions.progress", mission.turns, mission.actions, t("opt.hours", mission.hours))}{#if seconds !== null}{" "}· {missionEnded(mission) ? t("centre.lasted", duration(seconds, lang)) : t("centre.for", duration(seconds, lang))}{/if}{#if mission.report}{" "}· {t("centre.report_ready")}{/if}
          </p>
          {#if mission.message && !missionEnded(mission)}<p class="muted">{mission.message}</p>{/if}
          {#if needsAttention(mission)}
            <p><strong>{t("missions.asks")}</strong> {mission.question} <a href="#/agents/missions">{t("centre.answer")}</a></p>
          {/if}
          <div class="line">
            {#if mission.conversation}<a class="button quiet" href={"#/chat/" + mission.conversation}>{t("centre.see_conversation")}<span class="visually-hidden"> {mission.name}</span></a>{/if}
            {#if !missionEnded(mission)}
              {#if stopping === "mission:" + mission.id}
                {@render confirm(t("missions.stop_confirm"), t("missions.stop_yes"), () => stopMission(mission))}
              {:else}
                <button type="button" class="button" disabled={busy} onclick={() => (stopping = "mission:" + mission.id)}>{t("missions.stop")}<span class="visually-hidden"> {mission.name}</span></button>
              {/if}
            {/if}
          </div>
        </li>
      {/each}
    </ul>
  {/if}

  {#if tasks?.length}
    <h3>{t("centre.tasks")}</h3>
    <ul class="cards" aria-label={t("centre.tasks")}>
      {#each tasks as task (task.id)}
        {@const run = lastRun(task)}
        <li class="card">
          <p class="line">
            <strong>{task.name}</strong>
            <span class={"tag " + (task.running ? "running" : task.last_state)}>{t(("tasks.state." + (task.running ? "running" : task.last_state)) as MessageKey)}</span>
            {#if !task.active}<span class="tag">{t("centre.paused")}</span>{/if}
          </p>
          <p class="muted">
            {[
              task.next_run && task.active ? t("centre.next", shownMoment(task.next_run)) : "",
              task.last_run_at ? t("centre.last_run", shownMoment(task.last_run_at)) : "",
              run && run.seconds && !task.running ? t("centre.last_took", duration(run.seconds, lang)) : "",
            ].filter(Boolean).join(" · ")}
          </p>
          {#if task.last_error && needsAttention(task)}<p class="problem">{t("centre.error", task.last_error)}</p>{/if}
          <div class="line">
            {#if task.conversation}<a class="button quiet" href={"#/chat/" + task.conversation}>{t("centre.see_conversation")}<span class="visually-hidden"> {task.name}</span></a>{/if}
            {#if task.running && allowed}
              {#if stopping === "task:" + task.id}
                {@render confirm(t("centre.stop_task_confirm"), t("centre.stop_yes"), () => stopTask(task))}
              {:else}
                <button type="button" class="button" disabled={busy} onclick={() => (stopping = "task:" + task.id)}>{t("centre.stop")}<span class="visually-hidden"> {task.name}</span></button>
              {/if}
            {/if}
          </div>
        </li>
      {/each}
    </ul>
  {/if}

  <TaskTree />

  <FollowedJobs compact />

  <StartHere
    title={t("start.agents")}
    items={[
      { icon: "flag", name: t("agents.tab.missions"), help: t("start.mission"), href: "#/agents/missions" },
      { icon: "focus", name: t("agents.tab.goals"), help: t("start.goal"), href: "#/agents/goals" },
      { icon: "agents", name: t("agents.tab.team"), help: t("start.team"), href: "#/agents/team" },
      { icon: "automations", name: t("agents.tab.tasks"), help: t("start.task"), href: "#/automations/tasks" },
    ]}
  />
</section>

<style>
  .centre {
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
    margin-top: var(--space-3);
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

  .cards {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .card {
    position: relative; /* the positioned texts inside (hidden for the eyes) scroll with it, never lengthen an outer area */
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-bg);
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
    background: var(--color-accent-soft);
  }

  .tag.blocked,
  .tag.failed,
  .tag.interrupted {
    background: var(--color-warning-soft);
  }
</style>
