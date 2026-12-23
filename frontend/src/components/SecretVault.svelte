<script lang="ts">
  // The secrets of the projects (ADR 0046) and the encrypted store behind them (SecretStore, ADR 0061), in the section « Safety » of Settings, below the security overview: the names, their date and, for whoever
  // may configure, the last four characters of each value (GET /secrets, GET /secrets/ends). A value is typed in once (PUT /secrets/{name}) and never shown again;
  // deleting asks first (DELETE /secrets/{name}). The names projects list that the store lacks (after a restore, on another machine) are said, to
  // be typed again: the backup and the project export never carry a value. A project chooses its secrets in its own settings (Projects).
  import { onMount } from "svelte";
  import { api } from "../lib/api";
  import { language, t } from "../lib/messages";
  import { loadRights, may } from "../lib/rights.svelte";
  import { explainError } from "../lib/session_rights";
  import SecretStore, { type Migration, type Store } from "./SecretStore.svelte";

  type Secret = { name: string; updated: number; protection: string; readable: boolean };
  type Vault = { secrets: Secret[]; missing: { name: string; projects: string[] }[]; store: Store; migration: Migration };

  let vault = $state<Vault | null>(null);
  let ends = $state<Record<string, string>>({}); // the last four characters of each value, read by whoever may configure (GET /secrets/ends)
  const configure = $derived(may());
  let name = $state("");
  let value = $state("");
  let asking = $state<string | null>(null);
  let busy = $state(false);
  let notice = $state("");
  let problem = $state("");

  const lang = language();
  const moment = (seconds: number): string => new Date(seconds * 1000).toLocaleString(lang, { dateStyle: "medium", timeStyle: "short" });

  async function readEnds(): Promise<void> {
    if (!configure) return;
    try {
      ends = (await api<{ ends: Record<string, string> }>("GET", "/secrets/ends")).ends;
    } catch {
      ends = {}; // the names still show without them
    }
  }

  async function load(): Promise<void> {
    try {
      vault = await api<Vault>("GET", "/secrets");
      await readEnds();
    } catch (cause) {
      problem = explainError(cause);
    }
  }

  async function save(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    busy = true;
    problem = notice = "";
    const saved = name.trim();
    try {
      vault = await api<Vault>("PUT", `/secrets/${encodeURIComponent(saved)}`, { value });
      await readEnds();
      notice = t("vault.saved", saved);
      name = value = ""; // the value leaves the page as soon as it is kept
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }

  async function remove(secret: string): Promise<void> {
    busy = true;
    problem = notice = "";
    try {
      vault = await api<Vault>("DELETE", `/secrets/${encodeURIComponent(secret)}`);
      notice = t("vault.deleted", secret);
      asking = null;
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }

  function changed(answer: unknown): void {
    vault = answer as Vault;
    void readEnds();
  }

  function retype(secret: string): void {
    name = secret;
    value = "";
    document.getElementById("vault-value")?.focus();
  }

  onMount(() => {
    void loadRights().then(load);
  });
</script>

<section class="vault" aria-labelledby="vault-title">
  <h2 id="vault-title">{t("vault.title")}</h2>
  <p class="muted">{t("vault.intro")}</p>
  {#if vault}
    <SecretStore store={vault.store} migration={vault.migration} {configure} onchange={changed} />
    {#if vault.secrets.length === 0}
      <p class="muted">{t("vault.none")}</p>
    {:else}
      <ul class="secrets">
        {#each vault.secrets as secret (secret.name)}
          <li>
            <code>{secret.name}</code>
            <span class="muted">{ends[secret.name] ? t("vault.end", ends[secret.name]) + " · " : ""}{t("vault.updated", moment(secret.updated))}</span>
            {#if !secret.readable}<span class="warn">{t("vault.unreadable")}</span>{/if}
            {#if configure}
              {#if asking === secret.name}
                <span class="confirm" role="group" aria-label={t("vault.delete_confirm", secret.name)}>
                  {t("vault.delete_confirm", secret.name)}
                  <button type="button" class="button danger" disabled={busy} onclick={() => remove(secret.name)}>{t("vault.delete_yes")}</button>
                  <button type="button" class="button" disabled={busy} onclick={() => (asking = null)}>{t("vault.cancel")}</button>
                </span>
              {:else}
                <button type="button" class="button" disabled={busy} onclick={() => retype(secret.name)}>{t("vault.replace")}</button>
                <button type="button" class="button" disabled={busy} onclick={() => (asking = secret.name)}>{t("vault.delete")}</button>
              {/if}
            {/if}
          </li>
        {/each}
      </ul>
    {/if}
    {#if vault.missing.length > 0}
      <div class="missing" role="note">
        <p>{t("vault.missing")}</p>
        <ul>
          {#each vault.missing as lack (lack.name)}
            <li>
              <code>{lack.name}</code>
              <span class="muted">{t("vault.missing_for", lack.projects.join(", "))}</span>
              {#if configure}<button type="button" class="button" disabled={busy} onclick={() => retype(lack.name)}>{t("vault.type_again")}</button>{/if}
            </li>
          {/each}
        </ul>
      </div>
    {/if}
    {#if configure}
      <form onsubmit={save}>
        <label class="field" for="vault-name">{t("vault.name")}</label>
        <input id="vault-name" type="text" maxlength="60" autocomplete="off" spellcheck="false" placeholder="GITHUB_TOKEN" bind:value={name} disabled={busy} />
        <label class="field" for="vault-value">{t("vault.value")}</label>
        <input id="vault-value" type="password" maxlength="8000" autocomplete="new-password" bind:value disabled={busy} />
        <button type="submit" class="button" disabled={busy || !name.trim() || !value}>{t("vault.save")}</button>
      </form>
      <p class="muted">{t("vault.warning")}</p>
    {:else}
      <p class="muted">{t("devices.only_here")}</p>
    {/if}
  {/if}
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if notice}<p class="done" role="status">{notice}</p>{/if}
</section>

<style>
  .secrets,
  .missing ul {
    list-style: none;
    padding: 0;
    margin: 0.5rem 0;
    display: flex;
    flex-direction: column;
    gap: 0.4rem;
  }
  .secrets li,
  .missing li {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.5rem;
  }
  .missing {
    border-left: 3px solid var(--color-warning);
    padding-left: 0.6rem;
    margin: 0.5rem 0;
  }
  form {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.5rem;
    margin-top: 0.6rem;
  }
  .warn {
    color: var(--color-warning);
  }
</style>
