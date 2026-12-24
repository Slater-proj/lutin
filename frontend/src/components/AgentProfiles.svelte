<script lang="ts">
  // The profiles of the agents (GET, PUT and DELETE /agent-profiles): what each one does, what it may use, the model it prefers. The ones of Lutin can
  // be changed and given back; the person adds others. Changing them needs the configurator right.
  import { onMount } from "svelte";
  import { api } from "../lib/api";
  import { t } from "../lib/messages";
  import { may } from "../lib/rights.svelte";
  import { explainError } from "../lib/session_rights";
  import type { Profile } from "../lib/team";
  import type { Models } from "../lib/types";
  import Icon from "./Icon.svelte";

  let { profiles, onchange }: { profiles: Profile[]; onchange: () => Promise<void> } = $props();

  const EMPTY: Profile = { id: "", name: "", instructions: "", model: "", tools: ["read", "files", "commands"], steps: 0, criteria: "", builtin: false, changed: false };
  let draft = $state<Profile | null>(null);
  let creating = $state(false);
  let models = $state<string[]>([]);
  let problem = $state("");
  let busy = $state(false);
  const allowed = $derived(may());

  onMount(() => {
    void api<Models>("GET", "/models")
      .then((answer) => (models = answer.models.map((model) => model.name)))
      .catch(() => undefined);
  });

  function edit(profile: Profile | null): void {
    creating = profile === null;
    draft = { ...EMPTY, ...(profile ?? {}), tools: [...(profile ?? EMPTY).tools] };
    problem = "";
  }

  function toggle(tool: string): void {
    if (draft) draft.tools = draft.tools.includes(tool) ? draft.tools.filter((one) => one !== tool) : [...draft.tools, tool];
  }

  async function run(action: () => Promise<unknown>): Promise<void> {
    if (busy) return;
    busy = true;
    problem = "";
    try {
      await action();
      await onchange();
      draft = null;
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }

  const save = (): Promise<void> =>
    run(async () => {
      if (!draft) return;
      const { name, instructions, model, tools, steps, criteria } = draft;
      await api("PUT", "/agent-profiles/" + encodeURIComponent(draft.id), { name, instructions, model, tools, steps: steps || 0, criteria });
    });
  const remove = (profile: Profile): Promise<void> => run(() => api("DELETE", "/agent-profiles/" + encodeURIComponent(profile.id)));
</script>

<section class="profiles" aria-labelledby="profiles-title">
  <h3 id="profiles-title">{t("team.profiles")}</h3>
  <p class="muted">{t("team.profiles_intro")}</p>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  <ul>
    {#each profiles as profile (profile.id)}
      <li>
        <p class="line">
          <span class="face"><Icon name="agents" size={18} /></span>
          <strong>{profile.name}</strong>
          {#if profile.changed || !profile.builtin}<span class="chip">{t(profile.builtin ? "team.profile_changed" : "team.profile_own")}</span>{/if}
        </p>
        <p class="muted">{profile.instructions}</p>
        <p class="uses">
          {#if !profile.tools.includes("files")}<span><Icon name="eye" size={14} />{t("team.profile_reads")}</span>{/if}
          {#if profile.tools.includes("files")}<span><Icon name="write" size={14} />{t("team.profile_files")}</span>{/if}
          {#if profile.tools.includes("commands")}<span><Icon name="terminal" size={14} />{t("team.profile_commands")}</span>{/if}
          {#if profile.model}<span><Icon name="models" size={14} />{profile.model}</span>{/if}
        </p>
        {#if allowed}
          <p class="line">
            <button type="button" class="button quiet" onclick={() => edit(profile)}>{t("team.profile_edit")}<span class="visually-hidden"> {profile.name}</span></button>
            {#if profile.changed || !profile.builtin}
              <button type="button" class="button quiet" disabled={busy} onclick={() => remove(profile)}>{t(profile.builtin ? "team.profile_reset" : "team.profile_remove")}<span class="visually-hidden"> {profile.name}</span></button>
            {/if}
          </p>
        {/if}
      </li>
    {/each}
  </ul>
  {#if allowed && !draft}
    <p><button type="button" class="button" onclick={() => edit(null)}>{t("team.profile_new")}</button></p>
  {/if}

  {#if draft}
    <form aria-label={creating ? t("team.profile_new") : draft.name} onsubmit={(event) => { event.preventDefault(); void save(); }}>
      {#if creating}<label>{t("team.profile_id")}<input type="text" required pattern="[a-z0-9][a-z0-9_\-]*" maxlength="20" bind:value={draft.id} /></label>{/if}
      <label>{t("team.profile_name")}<input type="text" required maxlength="60" bind:value={draft.name} /></label>
      <label>{t("team.profile_instructions")}<textarea rows="3" bind:value={draft.instructions}></textarea></label>
      <label>{t("team.profile_criteria")}<textarea rows="2" bind:value={draft.criteria}></textarea></label>
      <span class="checks">
        <label class="check"><input type="checkbox" checked={draft.tools.includes("files")} onchange={() => toggle("files")} />{t("team.profile_files")}</label>
        <label class="check"><input type="checkbox" checked={draft.tools.includes("commands")} onchange={() => toggle("commands")} />{t("team.profile_commands")}</label>
      </span>
      <label>{t("team.profile_model")}
        <select bind:value={draft.model}>
          <option value="">{t("team.profile_model_team")}</option>
          {#each [...new Set([...models, ...(draft.model ? [draft.model] : [])])] as model (model)}<option value={model}>{model}</option>{/each}
        </select>
      </label>
      <p class="muted">{t("team.profile_model_hint")}</p>
      <label>{t("team.profile_steps")}<input type="number" min="0" max="200" bind:value={draft.steps} /></label>
      <span class="line">
        <button type="submit" class="button primary" disabled={busy}>{t("team.profile_save")}</button>
        <button type="button" class="button" onclick={() => (draft = null)}>{t("chat.cancel")}</button>
      </span>
    </form>
  {/if}
</section>

<style>
  .profiles,
  form {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  h3 {
    font-size: var(--text-md);
  }

  p {
    margin: 0;
  }

  ul {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 17rem), 1fr));
    gap: var(--space-3);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  li,
  form {
    padding: var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-surface);
  }

  li {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  li > .line:last-child {
    margin-top: auto;
  }

  .line,
  .uses,
  .checks {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2) var(--space-3);
  }

  .face {
    display: inline-flex;
    padding: var(--space-1);
    border-radius: var(--radius-sm);
    background: var(--color-surface-raised);
    color: var(--color-agent);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .problem {
    color: var(--color-danger);
  }

  .chip {
    padding: 0 var(--space-2);
    border-radius: var(--radius-pill);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    font-size: var(--text-xs);
  }

  .uses span {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  label {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    font-weight: 600;
  }

  .check {
    flex-direction: row;
    align-items: center;
    min-height: var(--target);
    font-weight: 400;
  }

  input[type="text"],
  input[type="number"],
  select,
  textarea {
    max-width: 32rem;
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    font-weight: 400;
  }

  textarea {
    width: 100%;
    resize: vertical;
  }
</style>
