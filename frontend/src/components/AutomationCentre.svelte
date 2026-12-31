<script lang="ts">
  // The automation centre (V2 UI-007), a part of the Agents screen (#/automations/automation): what Lutin starts by itself, put together from what the API
  // already gives: the scheduled tasks (with their weekly, interval or cron trigger and their recipe), the goals (with their budgets) and the heartbeats.
  // Each block is short and leads to the page where it is managed (nothing is duplicated). The one thing that was missing is here: a form that sets a
  // scheduled task off at an interval, by a cron rule or through a recipe, for a session with the configurator right. The checks of a recipe are
  // shown and approved before the task is created (the server answers 409 `checks_need_approval`). Read again every 15 s.
  import { seenInterval } from "../lib/seen_interval";
  import { onDestroy, onMount } from "svelte";
  import StartHere from "./StartHere.svelte";
  import { api, ApiError } from "../lib/api";
  import { beatCounts, cronLooksRight, INTERVAL_RANGE, RETRIES_MAX, scheduleBody, scheduleCounts, sendable, startValues, type Form, type RecipeSummary } from "../lib/automation";
  import type { Goal } from "../lib/goals";
  import type { Heartbeat } from "../lib/heartbeats";
  import { colon, language, t, type MessageKey } from "../lib/messages";
  import { loadRights, may } from "../lib/rights.svelte";
  import { explainError } from "../lib/session_rights";
  import { dayList, isEveryDay, shownMoment, type ScheduledTask } from "../lib/tasks";

  const lang = language();
  type Check = { name: string; command: string; reason: string };
  const SHOWN = 5;

  let tasks = $state<ScheduledTask[] | null>(null);
  let goals = $state<Goal[] | null>(null);
  let beats = $state<Heartbeat[] | null>(null);
  let recipes = $state<RecipeSummary[]>([]);
  let projects = $state<{ id: string; name: string }[]>([]);
  let channels = $state<{ id: string; name: string }[]>([]);
  const allowed = $derived(may());
  let busy = $state(false);
  let problem = $state(""); // why the last creation was refused: it stays until the next one
  let unread = $state(""); // what could not be read: gone with the next reading
  let notice = $state("");
  let waiting = $state<Check[]>([]);
  let timer: ReturnType<typeof setInterval> | undefined;

  let form = $state<Form>({ name: "", request: "", trigger: "interval", interval: INTERVAL_RANGE.start, cron: "", missed: "skip", retries: 0, project: "", notify: "", recipe: "", values: {}, autonomous: false });

  const recipe = $derived(recipes.find((entry) => entry.name === form.recipe));
  const parameters = $derived(recipe?.parameters ?? []);
  const schedule = $derived(scheduleCounts(tasks ?? []));
  const beatsOn = $derived(beatCounts(beats ?? []).on);
  const working = $derived((goals ?? []).filter((goal) => goal.state === "running" || goal.state === "planning").length);

  async function load(): Promise<void> {
    const [seenTasks, seenGoals, seenBeats] = await Promise.allSettled([api<{ tasks: ScheduledTask[] }>("GET", "/scheduled-tasks"), api<{ goals: Goal[] }>("GET", "/goals"), api<{ heartbeats: Heartbeat[] }>("GET", "/heartbeats")]);
    if (seenTasks.status === "fulfilled") tasks = seenTasks.value.tasks;
    if (seenGoals.status === "fulfilled") goals = seenGoals.value.goals;
    if (seenBeats.status === "fulfilled") beats = seenBeats.value.heartbeats;
    const failed = [seenTasks, seenGoals, seenBeats].find((answer) => answer.status === "rejected");
    unread = failed ? explainError((failed as PromiseRejectedResult).reason) : "";
  }

  function chooseRecipe(name: string): void {
    form.recipe = name;
    form.values = startValues(recipes.find((entry) => entry.name === name)?.parameters ?? []);
    waiting = [];
  }

  async function create(approve: boolean, event?: SubmitEvent): Promise<void> {
    event?.preventDefault();
    if (busy) return;
    busy = true;
    problem = "";
    notice = "";
    try {
      await api("POST", "/scheduled-tasks", scheduleBody(form, parameters, approve));
      notice = t("auto.created");
      waiting = [];
      form.name = form.request = form.cron = "";
      await load();
    } catch (cause) {
      if (cause instanceof ApiError && cause.code === "checks_need_approval") waiting = (cause.details.checks as Check[] | undefined) ?? [];
      else problem = explainError(cause);
    }
    busy = false;
  }

  const trigger = (task: ScheduledTask): string => (task.trigger === "cron" ? t("tasks.cron", task.cron) : task.trigger === "interval" ? t("tasks.interval", task.interval_minutes) : task.date ? t("tasks.once", task.date, task.time) : t("tasks.weekly", isEveryDay(task.days) ? t("tasks.every_day") : dayList(task.days, lang), task.time));
  const budget = (goal: Goal): string => t("goals.budget", goal.hours_worked, goal.budget.hours ?? 0, goal.cycles, goal.budget.cycles ?? 0);
  const beatState = (beat: Heartbeat): string => t(("hb.state." + (beat.state === "running" ? "running" : beat.enabled ? "armed" : "off")) as MessageKey);

  onMount(() => {
    void load();
    void loadRights();
    api<{ recipes: (RecipeSummary & { error?: string })[] }>("GET", "/recipes")
      .then((answer) => (recipes = answer.recipes.filter((entry) => !entry.error)))
      .catch(() => undefined);
    api<{ projects: { id: string; name: string; usable: boolean }[]; current: string }>("GET", "/projects")
      .then((answer) => {
        projects = answer.projects.filter((entry) => entry.usable);
        form.project = (answer.projects.find((entry) => entry.id === answer.current && entry.usable) ?? projects[0])?.id ?? "";
      })
      .catch(() => undefined);
    api<{ channels: { id: string; name: string }[] }>("GET", "/notification-channels")
      .then((answer) => (channels = answer.channels))
      .catch(() => undefined);
    timer = seenInterval(() => {
      if (!busy) void load();
    }, 15000);
  });
  onDestroy(() => clearInterval(timer));
</script>

<section class="automation" aria-labelledby="auto-title">
  <h2 id="auto-title">{t("auto.title")}</h2>
  <p class="muted">{t("auto.intro")}</p>
  {#if problem || unread}<p class="problem" role="alert">{problem || unread}</p>{/if}
  {#if notice}<p class="muted" role="status">{notice}</p>{/if}
  {#if tasks === null && goals === null && beats === null}
    <p class="muted">{t("diag.loading")}</p>
  {:else}
    {#if schedule.active || working || beatsOn}<p class="summary" role="status">{t("auto.summary", schedule.active, working, beatsOn)}</p>{/if}

    {#if tasks?.length}
    <div class="block">
      <h3>{t("auto.tasks")}</h3>
        <p class="muted">{t("auto.tasks_detail", schedule.automatic, schedule.recipes)}</p>
        <ul class="items" aria-label={t("auto.tasks")}>
          {#each tasks.slice(0, SHOWN) as task (task.id)}
            <li>
              <strong>{task.name}</strong>
              <span class="tag">{t(("tasks.state." + task.last_state) as MessageKey)}</span>
              {#if !task.active}<span class="tag">{t("tasks.paused")}</span>{/if}
              <span class="muted">{trigger(task)}{#if task.next_run && task.active}{" "}· {t("tasks.next", shownMoment(task.next_run))}{/if}{#if task.recipe}{" "}· {t("tasks.recipe", task.recipe.name, task.recipe.version)}{/if}</span>
            </li>
          {/each}
        </ul>
        {#if tasks.length > SHOWN}<p class="muted">{t("auto.more", tasks.length - SHOWN)}</p>{/if}
      <p><a href="#/automations/tasks">{colon(t("centre.manage"), t("auto.tasks"))}</a></p>
    </div>
    {/if}

    {#if goals?.length}
    <div class="block">
      <h3>{t("auto.goals")}</h3>
        <ul class="items" aria-label={t("auto.goals")}>
          {#each goals.slice(0, SHOWN) as goal (goal.id)}
            <li>
              <strong>{goal.title || goal.goal}</strong>
              <span class="tag">{t(("tstate." + goal.state) as MessageKey)}</span>
              <span class="muted">{budget(goal)}</span>
            </li>
          {/each}
        </ul>
        {#if goals.length > SHOWN}<p class="muted">{t("auto.more", goals.length - SHOWN)}</p>{/if}
      <p><a href="#/agents/goals">{colon(t("centre.manage"), t("auto.goals"))}</a></p>
    </div>
    {/if}

    {#if beats?.length}
    <div class="block">
      <h3>{t("auto.beats")}</h3>
        <ul class="items" aria-label={t("auto.beats")}>
          {#each beats.slice(0, SHOWN) as beat (beat.id)}
            <li>
              <strong>{beat.title || beat.conversation}</strong>
              <span class="tag">{beatState(beat)}</span>
              <span class="muted">{t("hb.every", beat.every_minutes, beat.idle_minutes)}{#if beat.next_tick}{" "}· {t("hb.next", shownMoment(beat.next_tick))}{/if}</span>
              <a href={"#/chat/" + beat.conversation}>{t("goals.see_conversation")}<span class="visually-hidden"> : {beat.title || beat.conversation}</span></a>
            </li>
          {/each}
        </ul>
        {#if beats.length > SHOWN}<p class="muted">{t("auto.more", beats.length - SHOWN)}</p>{/if}
    </div>
    {/if}
    {#if !tasks?.length && !goals?.length && !beats?.length}<p class="empty">{t("auto.nothing")}</p>{/if}
  {/if}

  {#if allowed}
    <details class="new">
      <summary>{t("auto.new")}</summary>
      <form class="add" onsubmit={(event) => create(false, event)}>
        <p class="muted">{t("auto.new_help")}</p>
        <label for="auto-name">{t("auto.f_name")}</label>
        <input id="auto-name" type="text" bind:value={form.name} maxlength="60" autocomplete="off" required />

        <fieldset>
          <legend>{t("auto.f_what")}</legend>
          <label class="inline"><input type="radio" name="auto-what" checked={form.recipe === ""} onchange={() => chooseRecipe("")} /> {t("auto.what_request")}</label>
          <label class="inline"><input type="radio" name="auto-what" checked={form.recipe !== ""} disabled={recipes.length === 0} onchange={() => chooseRecipe(recipes[0]?.name ?? "")} /> {t("auto.what_recipe")}</label>
        </fieldset>
        {#if recipes.length === 0}<p class="empty">{t("auto.no_recipe")}</p>{/if}
        {#if form.recipe}
          <label for="auto-recipe">{t("auto.f_recipe")}</label>
          <select id="auto-recipe" value={form.recipe} onchange={(event) => chooseRecipe(event.currentTarget.value)}>
            {#each recipes as entry (entry.name)}<option value={entry.name}>{entry.title}</option>{/each}
          </select>
          {#each parameters as parameter (parameter.name)}
            {#if parameter.type === "boolean"}
              <label class="inline"><input type="checkbox" checked={form.values[parameter.name] === true} onchange={(event) => (form.values[parameter.name] = event.currentTarget.checked)} /> {parameter.name}{parameter.description ? " : " + parameter.description : ""}</label>
            {:else if parameter.type === "choice"}
              <label for={"auto-p-" + parameter.name}>{parameter.name}{parameter.description ? " : " + parameter.description : ""}</label>
              <select id={"auto-p-" + parameter.name} value={String(form.values[parameter.name] ?? "")} onchange={(event) => (form.values[parameter.name] = event.currentTarget.value)}>
                {#each parameter.choices ?? [] as choice (choice)}<option value={choice}>{choice}</option>{/each}
              </select>
            {:else}
              <label for={"auto-p-" + parameter.name}>{parameter.name}{parameter.description ? " : " + parameter.description : ""}</label>
              <input id={"auto-p-" + parameter.name} type="text" value={String(form.values[parameter.name] ?? "")} oninput={(event) => (form.values[parameter.name] = event.currentTarget.value)} />
            {/if}
          {/each}
        {/if}
        <label for="auto-request">{form.recipe ? t("auto.f_request_extra") : t("auto.f_request")}</label>
        <textarea id="auto-request" rows="3" bind:value={form.request} maxlength="4000" required={!form.recipe}></textarea>
        {#if projects.length}
          <label for="auto-project">{t("auto.f_project")}</label>
          <select id="auto-project" bind:value={form.project}>
            {#each projects as entry (entry.id)}<option value={entry.id}>{entry.name}</option>{/each}
          </select>
        {/if}
        {#if form.recipe}
          <label class="inline"><input type="checkbox" bind:checked={form.autonomous} aria-describedby="auto-auto-help" /> {t("auto.f_auto")}</label>
          <p class="muted" id="auto-auto-help">{t("auto.f_auto_help")}</p>
        {/if}

        <fieldset>
          <legend>{t("auto.f_when")}</legend>
          <label class="inline"><input type="radio" name="auto-when" checked={form.trigger === "interval"} onchange={() => (form.trigger = "interval")} /> {t("auto.when_interval")}</label>
          <label class="inline"><input type="radio" name="auto-when" checked={form.trigger === "cron"} onchange={() => (form.trigger = "cron")} /> {t("auto.when_cron")}</label>
        </fieldset>
        {#if form.trigger === "interval"}
          <label for="auto-interval">{t("auto.f_interval")}</label>
          <input id="auto-interval" type="number" min={INTERVAL_RANGE.min} max={INTERVAL_RANGE.max} bind:value={form.interval} />
        {:else}
          <label for="auto-cron">{t("auto.f_cron")}</label>
          <input id="auto-cron" type="text" bind:value={form.cron} autocomplete="off" spellcheck="false" aria-describedby="auto-cron-help" aria-invalid={form.cron !== "" && !cronLooksRight(form.cron)} />
          <p class="muted" id="auto-cron-help">{t("auto.cron_help")}</p>
        {/if}

        <details class="more">
          <summary>{t("auto.advanced")}</summary>
          <label for="auto-missed">{t("auto.f_missed")}</label>
          <select id="auto-missed" bind:value={form.missed}>
            <option value="skip">{t("auto.missed_skip")}</option>
            <option value="once">{t("auto.missed_once")}</option>
          </select>
          <label for="auto-retries">{t("auto.f_retries")}</label>
          <input id="auto-retries" type="number" min="0" max={RETRIES_MAX} bind:value={form.retries} />
          {#if channels.length}
            <label for="auto-notify">{t("tasks.notify")}</label>
            <select id="auto-notify" bind:value={form.notify}>
              <option value="">{t("tasks.notify_none")}</option>
              {#each channels as channel (channel.id)}<option value={channel.id}>{channel.name}</option>{/each}
            </select>
          {/if}
        </details>

        {#if waiting.length}
          <div class="approval" role="group" aria-label={t("recipes.approve_title")}>
            <p><strong>{t("recipes.approve_title")}</strong></p>
            <ul>
              {#each waiting as check (check.name)}<li><span>{check.name}</span> <code>{check.command}</code>{#if check.reason}{" "}<span class="muted">({check.reason})</span>{/if}</li>{/each}
            </ul>
            <div class="actions">
              <button type="button" class="button primary" disabled={busy || !sendable(form)} onclick={() => create(true)}>{t("auto.approve")}</button>
              <button type="button" class="button" onclick={() => (waiting = [])}>{t("chat.cancel")}</button>
            </div>
          </div>
        {:else}
          <div class="actions"><button type="submit" class="button primary" disabled={busy || !sendable(form)}>{t("auto.create")}</button></div>
        {/if}
      </form>
    </details>
  {/if}

  <StartHere
    title={t("start.automations")}
    items={[
      { icon: "automations", name: t("agents.tab.tasks"), help: t("start.at_time"), href: "#/automations/tasks" },
      { icon: "book", name: t("recipes.title"), help: t("start.recipe"), href: "#/automations/recipes" },
      { icon: "waiting", name: t("notifications.title"), help: t("start.notify"), href: "#/automations/notifications" },
    ]}
  />
</section>

<style>
  .automation {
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

  .block,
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

  .items {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .items li {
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

  .new > summary,
  .more > summary {
    min-height: var(--target);
    display: inline-flex;
    align-items: center;
    color: var(--color-accent-text);
    cursor: pointer;
  }

  .add {
    margin-top: var(--space-2);
    background: var(--color-surface);
  }

  label {
    font-weight: 600;
  }

  label.inline {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target);
    padding: 0 var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
    background: var(--color-surface);
    font-weight: 400;
    cursor: pointer;
  }

  fieldset {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    border: 0;
  }

  legend {
    margin-bottom: var(--space-2);
    padding: 0;
    font-weight: 600;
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
  }

  textarea {
    width: 100%;
    max-width: 100%;
    resize: vertical;
  }

  .more {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .more > :not(summary) {
    display: block;
    margin-top: var(--space-2);
  }

  .approval {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--color-warning, var(--color-border-strong));
    border-radius: var(--radius-md);
  }

  .approval ul {
    margin: 0;
    padding-left: var(--space-5);
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  input[type="radio"],
  input[type="checkbox"] {
    accent-color: var(--color-accent);
  }
</style>
