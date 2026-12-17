<script lang="ts">
  // What the check « Git » says when the work folder is not followed by git: not a failure, a choice. It says what git brings in Lutin, that it is
  // set per work folder, when it is worth it, and offers `git init` there after a confirmation that names the folder. Without git on the machine
  // it says how to install it instead. `enable` does the work and answers the reason it failed, or an empty text.
  import { t, type MessageKey } from "../lib/messages";
  import { may } from "../lib/rights.svelte";
  import RightsNote from "./RightsNote.svelte";

  type Git = { state: "no_git" | "not_repo"; folder: string; refusal: string; platform: "windows" | "mac" | "linux" };
  let { git, busy, enable }: { git: Git; busy: boolean; enable: (folder: string) => Promise<string> } = $props();

  let asking = $state(false);
  let working = $state(false);
  let failure = $state("");

  async function confirm(): Promise<void> {
    working = true;
    failure = await enable(git.folder);
    working = false;
    if (failure) asking = false;
  }
</script>

<div class="git" role="group" aria-labelledby="git-what">
  <h4 id="git-what">{t("health.git.what_title")}</h4>
  <p>{t("health.git.what")}</p>
  <p>{t("health.git.scope")}</p>
  <p>{t("health.git.when")}</p>

  {#if git.state === "no_git"}
    <p>{t("health.git.missing")}</p>
    <p><strong>{t("health.git.install_title")}</strong></p>
    <p>{t(("health.git.install." + git.platform) as MessageKey)} <a href="https://git-scm.com/downloads" target="_blank" rel="noopener noreferrer">{t("health.git.site")}</a></p>
    <p class="muted">{t("health.git.install_then")}</p>
  {:else}
    <p class="folder"><span class="muted">{t("health.git.folder", "")}</span><code>{git.folder}</code></p>
    {#if git.refusal}
      <p class="refusal">{git.refusal}</p>
    {:else if !asking}
      <RightsNote />
      <div class="actions"><button type="button" class="button primary" disabled={busy || !may()} onclick={() => { failure = ""; asking = true; }}>{t("health.git.enable")}</button></div>
    {:else}
      <div class="confirm" role="group" aria-label={t("health.git.confirm", git.folder)}>
        <p>{t("health.git.confirm", git.folder)}</p>
        <div class="actions">
          <button type="button" class="button primary" disabled={busy || working} onclick={confirm}>{t("health.git.confirm_yes")}</button>
          <button type="button" class="button" disabled={busy || working} onclick={() => (asking = false)}>{t("health.git.cancel")}</button>
        </div>
        {#if working}<p class="muted" role="status">{t("health.git.working")}</p>{/if}
      </div>
    {/if}
    {#if failure}<p class="problem" role="alert">{failure}</p>{/if}
  {/if}
</div>

<style>
  .git {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin-top: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--color-border);
    border-inline-start: 4px solid var(--color-focus);
    border-radius: var(--radius-md);
    font-size: var(--text-sm);
  }

  h4,
  p {
    margin: 0;
  }

  h4 {
    font-size: var(--text-sm);
  }

  .muted {
    color: var(--color-text-muted);
  }

  .problem {
    color: var(--color-danger);
  }

  .folder {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: var(--space-2);
  }

  code {
    overflow-wrap: anywhere;
  }

  .confirm {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-surface);
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }
</style>
