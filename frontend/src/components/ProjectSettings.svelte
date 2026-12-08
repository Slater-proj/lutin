<script lang="ts">
  // The settings of one project (ADR 0029), once the data update M-4 is done: its instructions (read by the model with the AGENTS.md of its folder, as
  // data that grant no right), the model and window its conversations use, and the names of the secrets it may use. Changed by whoever may configure.
  import { api, ApiError } from "../lib/api";
  import { t } from "../lib/messages";

  import type { Project, ProjectPreset as Preset, Projects } from "../lib/types";

  let { project, canConfigure, onchanged }: { project: Project; canConfigure: boolean; onchanged: (view: Projects) => void } = $props();

  let instructions = $state("");
  let model = $state("");
  let window = $state<number | string>(""); // a number once typed in (bind:value of type="number")
  let secrets = $state("");
  let busy = $state(false);
  let notice = $state("");
  let problem = $state("");

  $effect(() => {
    instructions = project.instructions ?? "";
    model = project.preset?.model ?? "";
    window = project.preset?.num_ctx ? String(project.preset.num_ctx) : "";
    secrets = (project.secret_ids ?? []).join(", ");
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
        secret_ids: secrets.split(",").map((name) => name.trim()).filter(Boolean),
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
  <details class="psettings">
    <summary>{t("psettings.title")}</summary>
    <form onsubmit={save}>
      {#if project.agents_md}<p class="muted">{t("psettings.agents_md")}</p>{/if}
      <label class="field" for={"psettings-instructions-" + project.id}>{t("psettings.instructions")}</label>
      <textarea id={"psettings-instructions-" + project.id} rows="4" maxlength="8000" bind:value={instructions} disabled={!canConfigure || busy}></textarea>
      <p class="muted">{t("psettings.instructions_help")}</p>
      <div class="row">
        <label class="field" for={"psettings-model-" + project.id}>{t("psettings.model")}</label>
        <input id={"psettings-model-" + project.id} type="text" bind:value={model} placeholder={t("psettings.model_default")} disabled={!canConfigure || busy} />
        <label class="field" for={"psettings-window-" + project.id}>{t("psettings.window")}</label>
        <input id={"psettings-window-" + project.id} type="number" min="512" step="512" bind:value={window} placeholder={t("psettings.model_default")} disabled={!canConfigure || busy} />
      </div>
      <label class="field" for={"psettings-secrets-" + project.id}>{t("psettings.secrets")}</label>
      <input id={"psettings-secrets-" + project.id} type="text" bind:value={secrets} placeholder="github, huggingface" disabled={!canConfigure || busy} />
      {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
      {#if notice}<p class="done" role="status">{notice}</p>{/if}
      {#if canConfigure}<button type="submit" class="button" disabled={busy}>{t("psettings.save")}</button>{:else}<p class="muted">{t("devices.only_here")}</p>{/if}
    </form>
  </details>
{/if}

<style>
  .psettings form {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin-top: var(--space-2);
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

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }
</style>
