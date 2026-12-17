<script lang="ts">
  // The timing of a cron or interval task, edited in the tasks tab (LEARNING-010): its name, its request, the trigger with its moment, what to do with the
  // runs that fell while Lutin was off and the retries. The recipe of a task is not changed here (its checks were approved at creation): it is changed by
  // creating the task again. The fields are the ones of the Automation tab's form, built by lib/automation.ts.
  import { api } from "../lib/api";
  import { cronLooksRight, INTERVAL_RANGE, RETRIES_MAX, timingBody, timingForm, timingSendable, type Form } from "../lib/automation";
  import { t } from "../lib/messages";
  import { may } from "../lib/rights.svelte";
  import { explainError } from "../lib/session_rights";
  import type { ScheduledTask } from "../lib/tasks";

  let { task, onsaved, oncancel }: { task: ScheduledTask; onsaved: () => Promise<void> | void; oncancel: () => void } = $props();

  // The form starts from the task it was opened for (the parent draws one form per task, keyed by its id).
  // svelte-ignore state_referenced_locally
  let form = $state<Form>(timingForm(task));
  let busy = $state(false);
  let problem = $state("");
  // svelte-ignore state_referenced_locally
  const id = "timing-" + task.id;

  async function save(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    if (busy) return;
    busy = true;
    problem = "";
    try {
      await api("PATCH", `/scheduled-tasks/${encodeURIComponent(task.id)}`, timingBody(form));
      await onsaved();
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }
</script>

<form class="timing" onsubmit={save} aria-label={t("tasks.timing_title", task.name)}>
  <h4>{t("tasks.timing_title", task.name)}</h4>
  {#if task.recipe}<p class="muted">{t("tasks.timing_recipe_note")}</p>{/if}
  <label for={id + "-name"}>{t("auto.f_name")}</label>
  <input id={id + "-name"} type="text" bind:value={form.name} maxlength="60" autocomplete="off" required />
  <label for={id + "-request"}>{t("auto.f_request")}</label>
  <textarea id={id + "-request"} rows="3" bind:value={form.request} maxlength="4000" required={!task.recipe}></textarea>
  <fieldset>
    <legend>{t("auto.f_when")}</legend>
    <label class="inline"><input type="radio" name={id + "-when"} checked={form.trigger === "interval"} onchange={() => (form.trigger = "interval")} /> {t("auto.when_interval")}</label>
    <label class="inline"><input type="radio" name={id + "-when"} checked={form.trigger === "cron"} onchange={() => (form.trigger = "cron")} /> {t("auto.when_cron")}</label>
  </fieldset>
  {#if form.trigger === "interval"}
    <label for={id + "-interval"}>{t("auto.f_interval")}</label>
    <input id={id + "-interval"} type="number" min={INTERVAL_RANGE.min} max={INTERVAL_RANGE.max} bind:value={form.interval} />
  {:else}
    <label for={id + "-cron"}>{t("auto.f_cron")}</label>
    <input id={id + "-cron"} type="text" bind:value={form.cron} autocomplete="off" spellcheck="false" aria-describedby={id + "-cron-help"} aria-invalid={form.cron !== "" && !cronLooksRight(form.cron)} />
    <p class="muted" id={id + "-cron-help"}>{t("auto.cron_help")}</p>
  {/if}
  <label for={id + "-missed"}>{t("auto.f_missed")}</label>
  <select id={id + "-missed"} bind:value={form.missed}>
    <option value="skip">{t("auto.missed_skip")}</option>
    <option value="once">{t("auto.missed_once")}</option>
  </select>
  <label for={id + "-retries"}>{t("auto.f_retries")}</label>
  <input id={id + "-retries"} type="number" min="0" max={RETRIES_MAX} bind:value={form.retries} />
  {#if problem}<p class="warn" role="alert">{problem}</p>{/if}
  <div class="actions">
    <button type="submit" class="button primary" disabled={busy || !may() || !timingSendable(form, task.recipe !== null)}>{t("tasks.save")}</button>
    <button type="button" class="button" disabled={busy} onclick={oncancel}>{t("chat.cancel")}</button>
  </div>
</form>

<style>
  .timing { display: grid; gap: var(--space-2); margin-top: var(--space-3); padding: var(--space-3); border: 1px solid var(--color-border); border-radius: var(--radius-sm); }
  .timing h4 { margin: 0; }
  .timing fieldset { border: 0; padding: 0; margin: 0; }
  .timing .inline { display: inline-flex; gap: var(--space-2); margin-right: var(--space-4); align-items: center; }
  .timing .actions { display: flex; gap: var(--space-2); flex-wrap: wrap; }
</style>
