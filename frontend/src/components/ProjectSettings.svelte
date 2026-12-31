<script lang="ts">
  // The settings of one project (ADR 0029), once the data update M-4 is done: its instructions (read by the model with the AGENTS.md of its folder, as
  // data that grant no right), the model and window its conversations use, and the secrets of the store its commands get as environment variables
  // (ADR 0046: names only here; the store is read with the page, and a name the store lacks stays listed as missing). Changed by whoever may configure.
  import { onMount, untrack } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { t } from "../lib/messages";

  import type { Project, ProjectPreset as Preset, Projects } from "../lib/types";

  let { project, canConfigure, onchanged }: { project: Project; canConfigure: boolean; onchanged: (view: Projects) => void } = $props();

  let instructions = $state("");
  let model = $state("");
  let window = $state<number | string>(""); // a number once typed in (bind:value of type="number")
  let busy = $state(false);
  let notice = $state("");
  let problem = $state("");
  let vaultNames = $state<string[] | null>(null); // the names in the store
  let chosen = $state<string[]>([]);
  const secretChoices = $derived(vaultNames === null ? [] : [...new Set([...vaultNames, ...chosen])].sort());

  async function readVault(): Promise<void> {
    try {
      vaultNames = (await api<{ secrets: { name: string }[] }>("GET", "/secrets")).secrets.map((secret) => secret.name);
    } catch {
      vaultNames = null; // the secrets are then neither shown nor sent: the rest of the settings still saves
    }
  }

  onMount(() => void readVault());

  function toggle(name: string, on: boolean): void {
    chosen = on ? [...chosen, name] : chosen.filter((other) => other !== name);
  }

  // What the server holds, as last shown: the boxes follow it, unless the person changed them and has not saved yet (the list of projects is read
  // again after « Use », a move or an import: what is being typed must not disappear).
  let shownFor = { id: "", instructions: "", model: "", window: "", secrets: "" };
  $effect(() => {
    const incoming = { id: project.id, instructions: project.instructions ?? "", model: project.preset?.model ?? "", window: project.preset?.num_ctx ? String(project.preset.num_ctx) : "", secrets: [...(project.secret_ids ?? [])].sort().join(",") };
    const untouched = instructions === shownFor.instructions && model === shownFor.model && String(window) === shownFor.window && untrack(() => [...chosen].sort().join(",")) === shownFor.secrets;
    if (incoming.id !== shownFor.id || untouched) {
      instructions = incoming.instructions;
      model = incoming.model;
      window = incoming.window;
      chosen = incoming.secrets ? incoming.secrets.split(",") : [];
    }
    shownFor = incoming;
  });

  async function save(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    busy = true;
    problem = notice = "";
    try {
      const preset: Preset = { ...(project.preset ?? {}) };
      delete preset.model;
      delete preset.num_ctx;
      if (model.trim()) preset.model = model.trim();
      if (String(window).trim()) preset.num_ctx = Number(String(window).trim());
      const view = await api<Projects>("PATCH", `/projects/${encodeURIComponent(project.id)}`, {
        instructions,
        preset,
        // sent only when a box was ticked or unticked: saving the instructions never undoes a change made elsewhere since
        ...(vaultNames === null || [...chosen].sort().join(",") === shownFor.secrets ? {} : { secret_ids: [...chosen].sort() }),
      });
      notice = t("psettings.saved");
      onchanged(view);
    } catch (cause) {
      problem = cause instanceof ApiError && cause.message ? cause.message : t("error.generic", String(cause));
    } finally {
      busy = false;
    }
  }
</script>

{#if project.instructions !== null}
  <section class="psettings" aria-labelledby="psettings-title">
    <h3 id="psettings-title">{t("psettings.title")}</h3>
    <form onsubmit={save}>
      {#if project.agents_md}<p class="muted">{t("psettings.agents_md")}</p>{/if}
      <label class="field" for={"psettings-instructions-" + project.id}>{t("psettings.instructions")}</label>
      <textarea id={"psettings-instructions-" + project.id} rows="6" maxlength="8000" bind:value={instructions} disabled={!canConfigure || busy}></textarea>
      <p class="muted">{t("psettings.instructions_help")}</p>
      <div class="row">
        <label class="field" for={"psettings-model-" + project.id}>{t("psettings.model")}</label>
        <input id={"psettings-model-" + project.id} type="text" bind:value={model} placeholder={t("psettings.model_default")} disabled={!canConfigure || busy} />
        <label class="field" for={"psettings-window-" + project.id}>{t("psettings.window")}</label>
        <input id={"psettings-window-" + project.id} type="number" min="512" step="512" bind:value={window} placeholder={t("psettings.model_default")} disabled={!canConfigure || busy} />
      </div>
      {#if vaultNames !== null}
        <fieldset class="secrets">
          <legend class="field">{t("psettings.secrets")}</legend>
          {#if secretChoices.length === 0}<p class="muted">{t("psettings.secrets_none")}</p>{/if}
          {#each secretChoices as name (name)}
            <label class="check">
              <input type="checkbox" value={name} checked={chosen.includes(name)} disabled={!canConfigure || busy} onchange={(event) => toggle(name, event.currentTarget.checked)} />
              <code>{name}</code>{#if !vaultNames.includes(name)}<span class="warn">{" " + t("psettings.secret_missing")}</span>{/if}
            </label>
          {/each}
          <p class="muted">{t("psettings.secrets_help")}</p>
        </fieldset>
      {/if}
      {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
      {#if notice}<p class="done" role="status">{notice}</p>{/if}
      {#if canConfigure}<button type="submit" class="button" disabled={busy}>{t("psettings.save")}</button>{:else}<p class="muted">{t("devices.only_here")}</p>{/if}
    </form>
  </section>
{/if}

<style>
  .psettings {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  h3 {
    margin: 0;
    font-size: var(--text-md);
  }

  .psettings form {
    display: flex;
    flex-direction: column;
    align-items: stretch;
    gap: var(--space-2);
  }

  form > .button {
    align-self: flex-start;
  }

  .row {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: center;
  }

  p {
    margin: 0;
  }

  .secrets {
    border: none;
    padding: 0;
    margin: 0;
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
  }

  .check {
    display: flex;
    gap: var(--space-2);
    align-items: center;
  }

  .warn {
    color: var(--color-warning);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }
</style>
