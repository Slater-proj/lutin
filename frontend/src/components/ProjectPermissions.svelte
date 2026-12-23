<script lang="ts">
  // The Permissions section of a project (2.2, ADR 0044): the exact commands that run without asking in its main folder,
  // proposed from its files and ticked by the person, and whether edits there are allowed. Kept in Lutin's data, never in
  // the project; valid until revoked; each use is shown in the conversation as « Allowed by the project ».
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { t } from "../lib/messages";
  import { body, choices, cleanCommand, type Choice, type PermissionsView } from "../lib/project_permissions";

  import OutboundPermissions from "./OutboundPermissions.svelte";

  let { id, name, canConfigure }: { id: string; name: string; canConfigure: boolean } = $props();

  let view = $state<PermissionsView | null>(null);
  let list = $state<Choice[]>([]);
  let edits = $state(false);
  let typed = $state("");
  let problem = $state("");
  let saved = $state("");
  let busy = $state(false);
  let revoking = $state(false); // « revoke everything » takes back commands typed by hand too: asked once more

  const url = () => `/projects/${encodeURIComponent(id)}/permissions`;

  function show(answer: PermissionsView): void {
    view = answer;
    list = choices(answer);
    edits = answer.edits;
  }

  function fail(cause: unknown): void {
    problem = cause instanceof ApiError ? cause.message || t("error.generic", cause.code) : t("error.generic", String(cause));
  }

  async function load(): Promise<void> {
    problem = "";
    try {
      show(await api<PermissionsView>("GET", url()));
    } catch (cause) {
      view = null;
      fail(cause);
    }
  }

  onMount(() => void load());

  function add(): void {
    if (!typed.trim()) return; // nothing typed: nothing to add, and nothing wrong
    const command = cleanCommand(typed);
    if (!command) {
      problem = t("permissions.exact_only");
      return;
    }
    problem = "";
    saved = ""; // a change not saved yet: « saved » would no longer be true
    if (!list.some((choice) => choice.command === command)) list = [...list, { command, ticked: true }];
    typed = "";
  }

  async function send(method: "PUT" | "DELETE"): Promise<void> {
    busy = true;
    problem = "";
    saved = "";
    try {
      show(await api<PermissionsView>(method, url(), method === "PUT" ? body(list, edits) : undefined));
      saved = t(method === "PUT" ? "permissions.saved" : "permissions.revoked");
    } catch (cause) {
      fail(cause);
    } finally {
      busy = false;
    }
  }
</script>

<section class="permissions" aria-labelledby="permissions-title">
  <h3 id="permissions-title">{t("permissions.title")}<span class="visually-hidden"> {name}</span></h3>
  <p class="muted">{t("permissions.intro")}</p>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if view === null && !problem}
    <p class="muted" role="status">{t("permissions.loading")}</p>
  {:else if view}
    {#if (view.commands.length || view.edits) && !view.applies}<p class="problem" role="status">{t("permissions.moved")}</p>{/if}
    <fieldset>
      <legend>{t("permissions.commands")}</legend>
      {#if !list.length}<p class="muted">{t("permissions.none_proposed")}</p>{/if}
      {#each list as choice (choice.command)}
        <label><input type="checkbox" bind:checked={choice.ticked} disabled={!canConfigure} onchange={() => (saved = "")} /><code>{choice.command}</code></label>
      {/each}
      {#if canConfigure}
        <form class="add" onsubmit={(event) => { event.preventDefault(); add(); }}>
          <label class="visually-hidden" for={"permission-" + id}>{t("permissions.add_label")}</label>
          <input id={"permission-" + id} type="text" maxlength="300" placeholder={t("permissions.add_placeholder")} bind:value={typed} />
          <button type="submit" class="button quiet">{t("permissions.add")}</button>
        </form>
      {/if}
    </fieldset>
    <label class="edits"><input type="checkbox" bind:checked={edits} disabled={!canConfigure} onchange={() => (saved = "")} />{t("permissions.edits")}</label>
    <p class="muted">{t("permissions.still_asked")}</p>
    {#if canConfigure}
      <div class="actions">
        <button type="button" class="button primary" disabled={busy} onclick={() => send("PUT")}>{t("permissions.save")}</button>
        {#if revoking}
          <span>{t("permissions.revoke_confirm")}</span>
          <button type="button" class="button danger" disabled={busy} onclick={() => ((revoking = false), send("DELETE"))}>{t("confirm.do_it")}</button>
          <button type="button" class="button" onclick={() => (revoking = false)}>{t("chat.cancel")}</button>
        {:else}
          <button type="button" class="button danger" disabled={busy || (!view.commands.length && !view.edits)} onclick={() => (revoking = true)}>{t("permissions.revoke")}</button>
        {/if}
      </div>
    {/if}
    {#if saved}<p class="muted" role="status">{saved}</p>{/if}
  {/if}
</section>
<OutboundPermissions only={id} />

<style>
  .permissions {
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

  p {
    margin: 0;
  }

  fieldset {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    margin: 0;
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
  }

  label {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target);
  }

  .add,
  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  .add input {
    flex: 1 1 14rem;
    min-height: var(--target);
  }

  .muted {
    color: var(--color-text-muted);
  }

  .problem {
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-danger);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }
</style>
