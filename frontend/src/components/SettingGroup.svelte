<script lang="ts">
  // A group of settings (lib/settings.ts): its name, what it is for, one line per setting, each kept as soon as it is changed. It is drawn where what it
  // rules is: most of them in Settings, those of the memory in Memory, those of the machine in Machines.
  import { onMount } from "svelte";
  import Box from "./Box.svelte";
  import { t, type MessageKey } from "../lib/messages";
  import { createSettings, type SettingValues } from "../lib/setting_values.svelte";
  import { fieldsOf, shown, type Field, type GroupId } from "../lib/settings";

  let { group, from }: {
    /** `essentials`: the few of the first launch, taken from the others. */
    group: GroupId | "essentials";
    /** The settings the screen already holds; without them, this group reads its own and says itself what was kept. */
    from?: SettingValues;
  } = $props();

  // svelte-ignore state_referenced_locally (a screen gives its settings once, or never)
  const settings = from ?? createSettings();
  const label = (field: Field): string => t(("settings.f." + field.name) as MessageKey);
  const help = (field: Field): string => t(("settings.h." + field.name) as MessageKey);

  onMount(() => (from ? undefined : settings.start()));
</script>

{#snippet control(field: Field)}
  {@const id = "setting-" + field.name}
  {#key settings.redraw[field.name] ?? 0}
  <fieldset class="plain" disabled={settings.locked(field)}>
  {#if field.kind === "boolean"}
    <input {id} type="checkbox" role="switch" checked={settings.values?.[field.name] === true} onchange={(event) => settings.save(field, event.currentTarget.checked)} aria-describedby={id + "-help"} />
  {:else if field.kind === "select"}
    <select {id} onchange={(event) => settings.save(field, event.currentTarget.value)} aria-describedby={id + "-help"}>
      {#each field.options ?? [] as option (option)}
        <option value={option} selected={settings.values?.[field.name] === option}>{t(("settings.o." + field.name + "." + option) as MessageKey)}</option>
      {/each}
    </select>
  {:else if field.kind === "strings"}
    <textarea {id} rows="3" value={shown(field, settings.values?.[field.name])} onchange={(event) => settings.typed(field, event.currentTarget.value)} aria-describedby={id + "-help"}></textarea>
  {:else if field.kind === "text"}
    <input {id} type="text" value={shown(field, settings.values?.[field.name])} onchange={(event) => settings.typed(field, event.currentTarget.value)} aria-describedby={id + "-help"} />
  {:else}
    <input
      {id}
      type="number"
      inputmode="decimal"
      min={field.min}
      max={field.max}
      step={field.step ?? 1}
      placeholder={field.nullable ? t("settings.empty_auto") : undefined}
      value={shown(field, settings.values?.[field.name])}
      onchange={(event) => settings.typed(field, event.currentTarget.value)}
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
    {#if settings.locked(field)}<p class="muted">{settings.readOnly ? t("settings.read_only") : t("settings.only_configurator")}</p>{/if}
    {#if settings.errors[field.name]}<p class="error" role="alert">{settings.errors[field.name]}</p>{/if}
  </div>
{/snippet}

<Box>
  <section class="group" aria-labelledby={"g-" + group}>
    <div class="head">
      <h2 id={"g-" + group}>{t(("settings.g." + group) as MessageKey)}</h2>
      {#if !from}<p class="saved" role="status">{#if settings.saved}✓ {t("settings.saved")} · {settings.saved}{/if}</p>{/if}
    </div>
    <p class="muted">{t(("settings.gh." + group) as MessageKey)}</p>
    {#if !from && settings.problem}<p class="problem" role="alert">{settings.problem}</p>{/if}
    {#if settings.values}
      <div class="fields">
        {#each fieldsOf(group) as field (field.name)}{@render row(field)}{/each}
      </div>
    {:else if from}
      <p class="muted">{t("settings.fields_unread")}</p>
    {:else if settings.problem}
      <p><button type="button" class="button" onclick={settings.load}>{t("setup.retry")}</button></p>
    {/if}
  </section>
</Box>

<style>
  .plain {
    display: contents;
    border: 0;
    margin: 0;
    padding: 0;
    min-width: 0;
  }

  .group {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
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

  .group > p {
    margin: 0;
  }

  h2 {
    margin: 0;
    font-size: var(--text-lg);
  }

  .muted,
  .help {
    color: var(--color-text-muted);
  }

  /* what was kept is said at the end of the title's line: a line of its own left a hole under the title while there is nothing to say */
  .head {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    justify-content: space-between;
    gap: 0 var(--space-3);
  }

  .saved {
    margin: 0;
    color: var(--color-accent-text);
    font-size: var(--text-sm);
  }

  .row {
    display: grid;
    grid-template-columns: 1fr;
    align-content: start; /* beside a taller row, its label, its field and its help stay together */
    gap: var(--space-1);
    padding-block: var(--space-3);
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
