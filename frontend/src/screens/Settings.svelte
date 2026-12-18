<script lang="ts">
  // The Settings screen: every setting of /api/v1/settings in groups, each kept as soon as it is changed. What the person typed is checked here first
  // (a number, its range); the server checks again and has the last word, and what it answers is what is shown.
  // One section is shown at a time, named in the address (#/settings/<section>); on a phone #/settings is the list of sections.
  import { onMount } from "svelte";
  import ApprovalRules from "../components/ApprovalRules.svelte";
  import Devices from "../components/Devices.svelte";
  import LendMachine from "../components/LendMachine.svelte";
  import Health from "../components/Health.svelte";
  import Backup from "../components/Backup.svelte";
  import LutinVersion from "../components/LutinVersion.svelte";
  import Offline from "../components/Offline.svelte";
  import Access from "../components/Access.svelte";
  import GithubAccount from "../components/GithubAccount.svelte";
  import MachineTuning from "../components/MachineTuning.svelte";
  import Documents from "../components/Documents.svelte";
  import Storage from "../components/Storage.svelte";
  import HelperPrograms from "../components/HelperPrograms.svelte";
  import WebSearch from "../components/WebSearch.svelte";
  import Sections from "../components/Sections.svelte";
  import DisplayChoice from "../components/DisplayChoice.svelte";
  import { SETTINGS_GROUPS, flatten, visibleGroups } from "../lib/menu_groups";
  import Memory from "../components/Memory.svelte";
  import LearningCentre from "../components/LearningCentre.svelte";
  import Skills from "../components/Skills.svelte";
  import SavedPrompts from "../components/SavedPrompts.svelte";
  import ThirdPartySkills from "../components/ThirdPartySkills.svelte";
  import Notifications from "../components/Notifications.svelte";
  import LanguageChoice from "../components/LanguageChoice.svelte";
  import FollowedJobs from "../components/FollowedJobs.svelte";
  import Workspaces from "../components/Workspaces.svelte";
  import LocalMetrics from "../components/LocalMetrics.svelte";
  import Replay from "../components/Replay.svelte";
  import SecurityCentre from "../components/SecurityCentre.svelte";
  import SecretVault from "../components/SecretVault.svelte";
  import TrajectoryExports from "../components/TrajectoryExports.svelte";
  import AuxiliaryModels from "../components/AuxiliaryModels.svelte";
  import ApiCentre from "../components/ApiCentre.svelte";
  import { api, ApiError } from "../lib/api";
  import { t, type MessageKey } from "../lib/messages";
  import { fieldsOf, parseTyped, SECTION_IDS, SECTIONS, sectionOf, settingsPath, shown, type Field, type GroupId, type Part, type SectionId, type Value } from "../lib/settings";

  let section = $state<SectionId | null>(sectionOf(location.hash));
  const current = $derived<SectionId>(section ?? SECTION_IDS[0]);
  let values = $state<Record<string, Value> | null>(null);
  let problem = $state("");
  let errors = $state<Record<string, string>>({});
  let saved = $state("");
  let timer: ReturnType<typeof setTimeout> | undefined;

  const label = (field: Field): string => t(("settings.f." + field.name) as MessageKey);
  const help = (field: Field): string => t(("settings.h." + field.name) as MessageKey);

  function explain(cause: unknown): string {
    if (cause instanceof ApiError) return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
    return t("error.generic", String(cause));
  }

  async function load(): Promise<void> {
    try {
      problem = "";
      values = await api<Record<string, Value>>("GET", "/settings");
    } catch (cause) {
      problem = explain(cause);
    }
  }

  // A field drawn again after a refusal or a value the server kept within its bounds: the control shows what the server holds (a value that did not
  // change would not redraw it, and the box would go on showing what was typed).
  let redraw = $state<Record<string, number>>({});
  const again = (name: string): void => void (redraw = { ...redraw, [name]: (redraw[name] ?? 0) + 1 });
  // Who may change what: a field of /settings/tool-safety is for whoever may configure; a read-only device changes nothing.
  let access = $state<{ can_configure: boolean; read_only?: boolean } | null>(null);
  const locked = (field: Field): boolean => !!access && (!!access.read_only || (settingsPath(field.name) !== "/settings" && !access.can_configure));

  async function save(field: Field, value: Value): Promise<void> {
    try {
      problem = "";
      errors = { ...errors, [field.name]: "" };
      values = await api<Record<string, Value>>("PATCH", settingsPath(field.name), { [field.name]: value });
      if (values[field.name] !== value && !(Array.isArray(value) && JSON.stringify(values[field.name]) === JSON.stringify(value))) {
        again(field.name);
        errors = { ...errors, [field.name]: t("settings.kept_within", shown(field, values[field.name]) || "—") };
      }
      saved = label(field);
      clearTimeout(timer);
      timer = setTimeout(() => (saved = ""), 2500);
    } catch (cause) {
      errors = { ...errors, [field.name]: explain(cause) };
      await load(); // what the server holds is what is shown again
      again(field.name);
    }
  }

  function typed(field: Field, event: Event): void {
    const box = event.currentTarget as HTMLInputElement | HTMLTextAreaElement;
    const result = parseTyped(field, box.value);
    if (!result.ok) {
      errors = { ...errors, [field.name]: t(("settings.error_" + result.error) as MessageKey) };
      return;
    }
    void save(field, result.value);
  }

  onMount(() => {
    const onHash = (): void => void (section = sectionOf(location.hash));
    addEventListener("hashchange", onHash);
    void load();
    api<{ access: { can_configure: boolean; read_only?: boolean } }>("GET", "/status").then((answer) => (access = answer.access), () => undefined);
    return () => {
      removeEventListener("hashchange", onHash);
      clearTimeout(timer);
    };
  });
</script>

{#snippet control(field: Field)}
  {@const id = "setting-" + field.name}
  {#key redraw[field.name] ?? 0}
  <fieldset class="plain" disabled={locked(field)}>
  {#if field.kind === "boolean"}
    <input {id} type="checkbox" role="switch" checked={values?.[field.name] === true} onchange={(event) => save(field, event.currentTarget.checked)} aria-describedby={id + "-help"} />
  {:else if field.kind === "select"}
    <select {id} onchange={(event) => save(field, event.currentTarget.value)} aria-describedby={id + "-help"}>
      {#each field.options ?? [] as option (option)}
        <option value={option} selected={values?.[field.name] === option}>{t(("settings.o." + field.name + "." + option) as MessageKey)}</option>
      {/each}
    </select>
  {:else if field.kind === "strings"}
    <textarea {id} rows="3" value={shown(field, values?.[field.name])} onchange={(event) => typed(field, event)} aria-describedby={id + "-help"}></textarea>
  {:else if field.kind === "text"}
    <input {id} type="text" value={shown(field, values?.[field.name])} onchange={(event) => typed(field, event)} aria-describedby={id + "-help"} />
  {:else}
    <input
      {id}
      type="number"
      inputmode="decimal"
      min={field.min}
      max={field.max}
      step={field.step ?? 1}
      placeholder={field.nullable ? t("settings.empty_auto") : undefined}
      value={shown(field, values?.[field.name])}
      onchange={(event) => typed(field, event)}
      aria-describedby={id + "-help"}
    />
  {/if}
  </fieldset>
  {/key}
{/snippet}

{#snippet row(field: Field)}
  <div class="row" class:risky={field.risky} class:switch={field.kind === "boolean"}>
    <label for={"setting-" + field.name}>{label(field)}{#if field.risky}<span class="care">{t("settings.risky")}</span>{/if}</label>
    {@render control(field)}
    <p class="help" id={"setting-" + field.name + "-help"}>
      {help(field)}{#if field.min !== undefined && field.max !== undefined && (field.kind === "number" || field.kind === "integer")}{" " + t("settings.range", field.min, field.max)}.{/if}
    </p>
    {#if locked(field)}<p class="muted">{access?.read_only ? t("settings.read_only") : t("settings.only_configurator")}</p>{/if}
    {#if errors[field.name]}<p class="error" role="alert">{errors[field.name]}</p>{/if}
  </div>
{/snippet}

{#snippet part(name: Part)}
  {#if name === "language"}
    <section class="group" aria-labelledby="g-language">
      <h2 id="g-language">{t("settings.language")}</h2>
      <LanguageChoice />
    </section>
  {:else if name === "display"}
    <section class="group" aria-labelledby="g-display">
      <h2 id="g-display">{t("settings.display")}</h2>
      <DisplayChoice />
    </section>
  {:else if name === "devices"}
    <div class="group"><Devices /></div>
  {:else if name === "lending"}
    <div class="group"><LendMachine /></div>
  {:else if name === "health"}
    <div class="group"><Health /></div>
  {:else if name === "backup"}
    <div class="group"><Backup /></div>
  {:else if name === "lutin_version"}
    <div class="group"><LutinVersion /></div>
  {:else if name === "helpers"}
    <div class="group"><HelperPrograms /></div>
  {:else if name === "storage"}
    <div class="group"><Storage /></div>
  {:else if name === "documents"}
    <div class="group"><Documents /></div>
  {:else if name === "tuning"}
    <div class="group"><MachineTuning /></div>
  {:else if name === "github"}
    <div class="group"><GithubAccount /></div>
  {:else if name === "access"}
    <div class="group"><Access /></div>
  {:else if name === "offline"}
    <div class="group"><Offline /></div>
  {:else if name === "web_search"}
    <div class="group"><WebSearch /></div>
  {:else if name === "approval_rules"}
    <div class="group"><ApprovalRules /></div>
  {:else if name === "notifications"}
    <div class="group"><Notifications /></div>
  {:else if name === "memory"}
    <div class="group"><Memory /></div>
  {:else if name === "skills"}
    <div class="group"><LearningCentre /></div>
    <div class="group"><Skills /></div>
  {:else if name === "saved_prompts"}
    <div class="group"><SavedPrompts /></div>
  {:else if name === "third_party_skills"}
    <div class="group"><ThirdPartySkills /></div>
  {:else if name === "trajectory_exports"}
    <div class="group"><TrajectoryExports /></div>
  {:else if name === "auxiliary_models"}
    <div class="group"><AuxiliaryModels /></div>
  {:else if name === "api_centre"}
    <div class="group"><ApiCentre /></div>
  {:else if name === "security_overview"}
    <div class="group"><SecurityCentre /></div>
    <div class="group"><SecretVault /></div>
  {:else if name === "followed_jobs"}
    <div class="group"><FollowedJobs /></div>
  {:else if name === "workspaces"}
    <div class="group"><Workspaces /></div>
  {:else if name === "metrics"}
    <div class="group"><LocalMetrics /></div>
  {:else if name === "replay"}
    <div class="group"><Replay /></div>
  {:else}
    <section class="group" aria-labelledby={"g-" + name}>
      <h2 id={"g-" + name}>{t(("settings.g." + name) as MessageKey)}</h2>
      <p class="muted">{t(("settings.gh." + name) as MessageKey)}</p>
      {#if values}
        <div class="fields">
          {#each fieldsOf(name as GroupId) as field (field.name)}{@render row(field)}{/each}
        </div>
      {:else}
        <p class="muted">{t("settings.fields_unread")}</p>
      {/if}
    </section>
  {/if}
{/snippet}

<div class="settings">
  <header>
    <h1>{t("settings.title")}</h1>
    <p class="muted">{t("settings.intro")}</p>
    <p class="saved" role="status">{#if saved}✓ {t("settings.saved")} · {saved}{/if}</p>
  </header>

  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}

  {#if !values && !problem}
    <p class="muted">{t("settings.loading")}</p>
  {:else}
    <!-- the settings could not be read: the other parts (health, backup, diagnostics…) stay reachable, the fields wait for « Try again » -->
    {#if !values}<p><button type="button" class="button" onclick={load}>{t("setup.retry")}</button></p>{/if}
    <Sections ids={flatten(SETTINGS_GROUPS)} groups={visibleGroups(SETTINGS_GROUPS, values?.advanced === true, section)} groupLabel={(id) => t(("settings.group." + id) as MessageKey)} label={(id) => t(("settings.s." + id) as MessageKey)} base="#/settings" navLabel={t("settings.sections")} backLabel={t("settings.back")} chosen={section}>
      {#each SECTIONS[current] as name (name)}{@render part(name)}{/each}
    </Sections>
  {/if}
</div>

<style>
  .plain {
    display: contents;
    border: 0;
    margin: 0;
    padding: 0;
    min-width: 0;
  }

  .settings {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
    width: 100%;
    max-width: var(--page-max);
    margin: 0 auto;
    padding: var(--space-5) var(--space-4) var(--space-6);
  }

  /* The fields of a group in columns as soon as there is room for two. */
  .fields {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 22rem), 1fr));
    column-gap: var(--space-5);
  }

  .group > p,
  .help {
    max-width: var(--measure);
  }

  h1 {
    margin: 0;
    font-size: var(--text-xl);
  }

  h2 {
    margin: 0;
    font-size: var(--text-lg);
  }

  header p,
  .group > p {
    margin: 0;
  }

  .muted,
  .help {
    color: var(--color-text-muted);
  }

  .saved {
    min-height: 1.5em;
    color: var(--color-accent-text);
    font-size: var(--text-sm);
  }

  .group {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  .row {
    display: grid;
    grid-template-columns: 1fr;
    gap: var(--space-1);
    padding-top: var(--space-3);
    border-top: 1px solid var(--color-border);
  }

  .row.switch {
    grid-template-columns: 1fr auto;
    align-items: center;
    column-gap: var(--space-3);
  }

  .row.switch .help,
  .row.switch .error {
    grid-column: 1 / -1;
  }

  label {
    font-weight: 600;
  }

  .care {
    margin-left: var(--space-2);
    padding: 0 var(--space-2);
    border-radius: var(--radius-pill);
    background: var(--color-warning-soft);
    color: var(--color-text);
    font-size: var(--text-xs);
    font-weight: 600;
  }

  input[type="number"],
  input[type="text"],
  select,
  textarea {
    width: 100%;
    max-width: 24rem;
    min-height: var(--target);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    color: var(--color-text);
    font: inherit;
  }

  textarea {
    max-width: 100%;
    font-family: var(--font-mono);
    font-size: var(--text-sm);
  }

  .help,
  .error {
    margin: 0;
    font-size: var(--text-sm);
  }

  .error,
  .problem {
    color: var(--color-danger);
  }
</style>
