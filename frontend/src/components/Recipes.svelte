<script lang="ts">
  // Recipes (V2 E-3): saved tasks with typed parameters and checks. Starting one creates a mission; a check that runs a command is shown here and
  // approved once before the mission starts (the server answers 409 `checks_need_approval` with the commands). A recipe is shared as its JSON: pasting
  // one from another Lutin saves it, and its checks are approved again here. Saving, deleting and starting are for the machine itself.
  import NewForm from "./NewForm.svelte";
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { t } from "../lib/messages";
  import { may } from "../lib/rights.svelte";
  import RightsNote from "./RightsNote.svelte";

  type Parameter = { name: string; type: "string" | "integer" | "number" | "boolean" | "choice"; description: string; required: boolean; default?: unknown; choices?: string[] };
  type Check = { name: string; command: string; timeout: number };
  type Recipe = { name: string; title: string; version: number; goal: string; parameters: Parameter[]; checks: Check[]; skills: string[]; tools: string[]; attempts: number; hours: number; steps?: { recipe: string }[]; error?: string };
  type Waiting = { name: string; command: string; reason: string };
  type Projects = { projects: { id: string; name: string; usable: boolean }[]; current: string };

  const EXAMPLE = {
    name: "fix-tests",
    title: "Réparer les tests",
    goal: "Fais passer les tests du module {{module}} sans les affaiblir.",
    instructions: "Lis d'abord les tests qui échouent, corrige le code, relance-les.",
    criteria: "Tous les tests passent.",
    parameters: [{ name: "module", type: "string", description: "Le module à réparer" }],
    checks: [{ name: "tests", command: "python -m unittest", timeout: 600 }],
    attempts: 3,
  };

  let view = $state<Recipe[] | null>(null);
  let projects = $state<{ id: string; name: string }[]>([]);
  let project = $state("");
  let problem = $state("");
  let notice = $state("");
  let started = $state(false); // the notice is about a mission: it says where to follow it
  let busy = $state(false);
  let using = $state("");
  let values = $state<Record<string, string | boolean>>({});
  let autonomous = $state(true);
  let waiting = $state<Waiting[]>([]);
  let shown = $state<Record<string, string>>({});
  let deleting = $state("");
  let draft = $state("");
  let editing = $state(false); // Edit filled the form: it opens by itself until the recipe is saved

  function explain(cause: unknown): string {
    if (cause instanceof ApiError) {
      if (cause.code === "configurator") return t("recipes.only_here");
      return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
    }
    return t("error.generic", String(cause));
  }

  async function act(action: () => Promise<void>): Promise<void> {
    if (busy) return;
    busy = true;
    try {
      problem = "";
      notice = "";
      started = false;
      await action();
    } catch (cause) {
      problem = explain(cause);
    }
    busy = false;
  }

  const load = async (): Promise<void> => {
    view = (await api<{ recipes: Recipe[] }>("GET", "/recipes")).recipes;
  };

  function open(recipe: Recipe): void {
    using = using === recipe.name ? "" : recipe.name;
    waiting = [];
    values = Object.fromEntries(
      recipe.parameters.map((parameter) => [
        parameter.name,
        parameter.type === "boolean" ? parameter.default === true : parameter.default === undefined ? (parameter.type === "choice" ? (parameter.choices?.[0] ?? "") : "") : String(parameter.default),
      ]),
    );
  }

  /** The values as the server reads them: a field left empty is not sent, so that the recipe's default (or its refusal) applies. */
  function filled(recipe: Recipe): Record<string, unknown> {
    const out: Record<string, unknown> = {};
    for (const parameter of recipe.parameters) {
      const value = values[parameter.name];
      if (parameter.type === "boolean") out[parameter.name] = value === true;
      else if (typeof value === "string" && value !== "") out[parameter.name] = value;
    }
    return out;
  }

  const begin = (recipe: Recipe, approve: boolean, event?: SubmitEvent): Promise<void> => {
    event?.preventDefault();
    return act(async () => {
      try {
        const mission = await api<{ name: string }>("POST", `/recipes/${encodeURIComponent(recipe.name)}/tasks`, { project, values: filled(recipe), autonomous, approve_checks: approve });
        notice = t("recipes.started", mission.name);
        started = true;
        using = "";
        waiting = [];
      } catch (cause) {
        if (cause instanceof ApiError && cause.code === "checks_need_approval") {
          waiting = (cause.details.checks as Waiting[] | undefined) ?? [];
          return;
        }
        throw cause;
      }
    });
  };

  const show = (recipe: Recipe): Promise<void> =>
    act(async () => {
      if (shown[recipe.name] !== undefined) {
        delete shown[recipe.name];
        return;
      }
      shown[recipe.name] = JSON.stringify(await api<unknown>("GET", `/recipes/${encodeURIComponent(recipe.name)}`), null, 2);
    });

  const edit = (recipe: Recipe): Promise<void> =>
    act(async () => {
      const whole = await api<Record<string, unknown>>("GET", `/recipes/${encodeURIComponent(recipe.name)}`);
      delete whole.version;
      draft = JSON.stringify(whole, null, 2);
      editing = true;
      requestAnimationFrame(() => document.getElementById("recipe-json")?.focus());
    });

  const remove = (recipe: Recipe): Promise<void> =>
    act(async () => {
      view = (await api<{ recipes: Recipe[] }>("DELETE", `/recipes/${encodeURIComponent(recipe.name)}`)).recipes;
      deleting = "";
    });

  const save = (event: SubmitEvent): Promise<void> => {
    event.preventDefault();
    return act(async () => {
      let body: unknown;
      try {
        body = JSON.parse(draft);
      } catch (cause) {
        problem = t("recipes.not_json", cause instanceof Error ? cause.message : String(cause));
        return;
      }
      const saved = await api<Recipe>("POST", "/recipes", body);
      draft = "";
      editing = false;
      await load();
      notice = t("recipes.saved", saved.title, saved.version);
    });
  };

  onMount(() => {
    void act(load);
    void api<Projects>("GET", "/projects")
      .then((answer) => {
        projects = answer.projects.filter((entry) => entry.usable);
        project = (answer.projects.find((entry) => entry.id === answer.current && entry.usable) ?? projects[0])?.id ?? "";
      })
      .catch(() => {
        /* without the list, no task can start: the form says so */
      });
  });
</script>

<section class="recipes" aria-labelledby="recipes-title">
  <h2 id="recipes-title">{t("recipes.title")}</h2>
  <p class="muted">{t("recipes.intro")}</p>
  <RightsNote />
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if notice}<p class="notice" role="status">{notice}{#if started}{" "}<a href="#/agents/missions">{t("recipes.follow")}</a>{/if}</p>{/if}

  {#if view}
    {#if view.length === 0}
      <p class="empty">{t("recipes.none")}</p>
    {:else}
      <ul class="list" aria-label={t("recipes.title")}>
        {#each view as recipe (recipe.name)}
          <li class="card recipe">
            {#if recipe.error}
              <strong>{recipe.name}</strong>
              <p class="problem">{t("recipes.unreadable", recipe.error)}</p>
            {:else}
              <div class="line">
                <strong>{recipe.title}</strong>
                <span class="badge">{t("recipes.version", recipe.version)}</span>
                <span class="badge">{t("recipes.attempts", recipe.attempts)}</span>
              </div>
              <p class="muted">{recipe.goal}</p>
              {#if recipe.steps?.length}
                <p class="muted">{t("recipes.steps", recipe.steps.map((step) => step.recipe).join(", "))}</p>
              {/if}
              {#if recipe.checks.length}
                <div class="checks">
                  <span class="label">{t("recipes.checks")}</span>
                  <ul>
                    {#each recipe.checks as check (check.name)}<li><code>{t("recipes.check_line", check.name, check.command, check.timeout)}</code></li>{/each}
                  </ul>
                </div>
              {/if}
              <div class="actions">
                <button type="button" class="button" disabled={busy || !may()} aria-expanded={using === recipe.name} onclick={() => open(recipe)}>{t("recipes.use")}</button>
                <button type="button" class="button" disabled={busy} aria-expanded={shown[recipe.name] !== undefined} onclick={() => show(recipe)}>{t("recipes.show")}</button>
                <button type="button" class="button" disabled={busy || !may()} onclick={() => edit(recipe)}>{t("recipes.edit")}</button>
                {#if deleting === recipe.name}
                  <span class="confirm" role="group" aria-label={t("recipes.delete_confirm", recipe.title)}>
                    <span>{t("recipes.delete_confirm", recipe.title)}</span>
                    <button type="button" class="button danger" disabled={busy} onclick={() => remove(recipe)}>{t("recipes.delete_yes")}</button>
                    <button type="button" class="button" onclick={() => (deleting = "")}>{t("chat.cancel")}</button>
                  </span>
                {:else}
                  <button type="button" class="button" disabled={busy || !may()} onclick={() => (deleting = recipe.name)}>{t("recipes.delete")}</button>
                {/if}
              </div>
              {#if shown[recipe.name] !== undefined}<pre class="json">{shown[recipe.name]}</pre>{/if}
              {#if using === recipe.name}
                <form class="use" onsubmit={(event) => begin(recipe, false, event)}>
                  {#each recipe.parameters as parameter (parameter.name)}
                    {#if parameter.type === "boolean"}
                      <label class="inline"><input type="checkbox" bind:checked={values[parameter.name] as boolean} /> {parameter.description || parameter.name}</label>
                    {:else}
                      <label for={`recipe-${recipe.name}-${parameter.name}`}>{parameter.description || parameter.name}{parameter.required && parameter.default === undefined ? " *" : ""}</label>
                      {#if parameter.type === "choice"}
                        <select id={`recipe-${recipe.name}-${parameter.name}`} bind:value={values[parameter.name]}>
                          {#each parameter.choices ?? [] as choice (choice)}<option value={choice}>{choice}</option>{/each}
                        </select>
                      {:else}
                        <input
                          id={`recipe-${recipe.name}-${parameter.name}`}
                          type="text"
                          inputmode={parameter.type === "string" ? "text" : "decimal"}
                          bind:value={values[parameter.name]}
                          autocomplete="off"
                          required={parameter.required && parameter.default === undefined}
                        />
                      {/if}
                    {/if}
                  {/each}
                  <label for={`recipe-${recipe.name}-project`}>{t("recipes.project")}</label>
                  <select id={`recipe-${recipe.name}-project`} bind:value={project} required>
                    {#each projects as entry (entry.id)}<option value={entry.id}>{entry.name}</option>{/each}
                  </select>
                  {#if projects.length === 0}<p class="empty">{t("missions.no_project")}</p>{/if}
                  <label class="inline"><input type="checkbox" bind:checked={autonomous} /> {t("recipes.autonomous")}</label>
                  {#if waiting.length}
                    <div class="approval" role="group" aria-label={t("recipes.approve_title")}>
                      <p><strong>{t("recipes.approve_title")}</strong></p>
                      <ul>
                        {#each waiting as check (check.name)}<li><span>{check.name}</span> <code>{check.command}</code>{#if check.reason}{" "}<span class="muted">({check.reason})</span>{/if}</li>{/each}
                      </ul>
                      <div class="actions">
                        <button type="button" class="button primary" disabled={busy || !project} onclick={() => begin(recipe, true)}>{t("recipes.approve")}</button>
                        <button type="button" class="button" onclick={() => (waiting = [])}>{t("chat.cancel")}</button>
                      </div>
                    </div>
                  {:else}
                    <div class="actions"><button type="submit" class="button primary" disabled={busy || !project}>{t("recipes.start")}</button></div>
                  {/if}
                </form>
              {/if}
            {/if}
          </li>
        {/each}
      </ul>
    {/if}

    {#if may()}
    <NewForm title={t("recipes.import_title")} empty={(view ?? []).length === 0} forceOpen={editing}>
    <form class="card add" onsubmit={save}>
      <h3>{t("recipes.import_title")}</h3>
      <label for="recipe-json">{t("recipes.json")}</label>
      <textarea id="recipe-json" rows="10" bind:value={draft} spellcheck="false" autocomplete="off" aria-describedby="recipe-json-help"></textarea>
      <p class="muted" id="recipe-json-help">{t("recipes.import_help")}</p>
      <div class="actions">
        <button type="submit" class="button primary" disabled={busy || !draft.trim()}>{t("recipes.save")}</button>
        <button type="button" class="button" disabled={busy} onclick={() => (draft = JSON.stringify(EXAMPLE, null, 2))}>{t("recipes.example")}</button>
      </div>
    </form>
    </NewForm>
    {/if}
  {/if}
</section>

<style>
  .recipes,
  .card,
  .use,
  .approval {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .recipes {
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

  .list {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .card {
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  .line,
  .actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .badge {
    padding: 0 var(--space-2);
    border-radius: var(--radius-pill);
    background: var(--color-surface-raised);
    color: var(--color-text);
    font-size: var(--text-xs);
    font-weight: 600;
  }

  .label,
  label {
    font-weight: 600;
  }

  .checks ul,
  .approval ul {
    margin: 0;
    padding-left: var(--space-4);
  }

  code {
    overflow-wrap: anywhere;
    font-size: var(--text-sm);
  }

  .approval {
    padding: var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-surface-raised);
  }

  .empty {
    padding: var(--space-4);
    border: 1px dashed var(--color-border-strong);
    border-radius: var(--radius-lg);
    color: var(--color-text-muted);
  }

  pre {
    max-height: 16rem;
    margin: 0;
    position: relative;
    overflow: auto;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    font-size: var(--text-sm);
  }

  input[type="text"],
  textarea,
  select {
    max-width: 32rem;
    min-height: var(--target);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    color: var(--color-text);
    font: inherit;
  }

  textarea {
    max-width: 48rem;
    font-family: var(--font-mono, monospace);
    font-size: var(--text-sm);
  }

  label.inline {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target);
    font-weight: 400;
    cursor: pointer;
  }

  input[type="checkbox"] {
    accent-color: var(--color-accent);
  }

  .danger {
    background: var(--color-danger-soft);
    color: var(--color-danger);
  }

  .problem {
    color: var(--color-danger);
    font-size: var(--text-sm);
  }

  .notice {
    color: var(--color-success, var(--color-text));
    font-size: var(--text-sm);
  }
</style>
