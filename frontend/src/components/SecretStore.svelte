<script lang="ts" module>
  export type StoreState = "absent" | "ready" | "locked" | "unreadable" | "damaged" | "unavailable";
  export type Store = { state: StoreState; kind: string; protected: boolean; in_use: boolean; text: string };
  export type Migration = { needed: boolean; secrets: number; files: { file: string; secrets: number }[]; unreadable: string[] };
</script>

<script lang="ts">
  // The encrypted store behind every secret of Lutin (ADR 0061), at the top of « Store of secrets »: whether it is open and who holds its key, the
  // secrets of the version before that wait to be encrypted (POST /secret-store/migrate, always asked for), the password to type (…/unlock) or to
  // choose (…/password), and a new store when this one does not open here (…/reset). `onchange` receives the whole answer of GET /secrets.
  import { api } from "../lib/api";
  import { t, type MessageKey } from "../lib/messages";
  import { explainError } from "../lib/session_rights";
  import Icon from "./Icon.svelte";

  let { store, migration, configure, onchange }: { store: Store; migration: Migration; configure: boolean; onchange: (answer: unknown) => void } = $props();

  const uid = $props.id();
  let busy = $state(false);
  let asking = $state<"migrate" | "reset" | null>(null);
  let password = $state("");
  let again = $state("");
  let problem = $state("");
  let notice = $state("");

  const FILES: Record<string, MessageKey> = {
    "secret_vault.json": "store.file.vault",
    "addons/secrets.json": "store.file.addons",
    "mcp.json": "store.file.mcp",
    "github.json": "store.file.github",
    "recherche.json": "store.file.web_search",
    "moteurs.json": "store.file.engines",
    "notifications.json": "store.file.notifications",
    "machines.json": "store.file.machines",
  };
  const closed = $derived(store.state === "locked" || store.state === "unreadable" || store.state === "damaged" || store.state === "unavailable");
  const tone = $derived(closed ? "danger" : migration.needed || !store.protected ? "warning" : "good");
  const title = $derived<MessageKey>(
    closed ? (`store.title.${store.state}` as MessageKey) : migration.needed ? "store.title.waiting" : store.protected ? "store.title.ready" : "store.title.file",
  );
  const differ = $derived(again !== "" && again !== password);

  async function send(method: "POST" | "PUT", path: string, body: unknown, done: MessageKey): Promise<void> {
    busy = true;
    problem = notice = "";
    try {
      onchange(await api(method, path, body));
      notice = t(done);
      asking = null;
      password = again = ""; // a password leaves the page as soon as it is used
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }
</script>

<div class="store {tone}">
  <div class="state">
    <span class="mark"><Icon name={closed ? "flag" : "shield"} size={22} /></span>
    <div>
      <h3>{t(title)}</h3>
      <p>{closed ? store.text : migration.needed ? migration.secrets === 1 ? t("store.waiting_one") : t("store.waiting", String(migration.secrets)) : t(`store.kind.${store.kind}` as MessageKey)}</p>
    </div>
  </div>

  {#if migration.needed && !closed}
    <ul class="files">
      {#each migration.files as item (item.file)}<li><span>{t(FILES[item.file] ?? "store.file.other")}</span><b>{item.secrets}</b></li>{/each}
    </ul>
    {#if configure}
      {#if asking === "migrate"}
        <div class="agree" role="group" aria-label={t("store.migrate")}>
          <p>{t("store.migrate_what")}</p>
          <p>{t("store.migrate_back")}</p>
          <div class="actions">
            <button type="button" class="button primary" disabled={busy} onclick={() => send("POST", "/secret-store/migrate", {}, "store.migrated")}>{t(busy ? "store.migrating" : "store.migrate_yes")}</button>
            <button type="button" class="button" disabled={busy} onclick={() => (asking = null)}>{t("vault.cancel")}</button>
          </div>
        </div>
      {:else}
        <div class="actions"><button type="button" class="button primary" onclick={() => (asking = "migrate")}>{t("store.migrate")}</button></div>
      {/if}
    {/if}
  {/if}

  {#if configure && store.state === "locked"}
    <form onsubmit={(event) => { event.preventDefault(); void send("POST", "/secret-store/unlock", { password }, "store.unlocked"); }}>
      <input type="text" hidden readonly autocomplete="username" value="Lutin" /> <!-- which password this is, for the password manager of the browser -->
      <label for={uid + "-unlock"}>{t("store.password")}</label>
      <input id={uid + "-unlock"} type="password" autocomplete="current-password" bind:value={password} disabled={busy} />
      <button type="submit" class="button primary" disabled={busy || !password}>{t("store.unlock")}</button>
    </form>
  {/if}

  {#if configure && (store.state === "locked" || store.state === "unreadable" || store.state === "damaged")}
    {#if asking === "reset"}
      <div class="agree" role="group" aria-label={t("store.reset")}>
        <p>{t("store.reset_what")}</p>
        <div class="actions">
          <button type="button" class="button danger" disabled={busy} onclick={() => send("POST", "/secret-store/reset", { confirm: true }, "store.reset_done")}>{t("store.reset_yes")}</button>
          <button type="button" class="button" disabled={busy} onclick={() => (asking = null)}>{t("vault.cancel")}</button>
        </div>
      </div>
    {:else}
      <div class="actions"><button type="button" class="button" onclick={() => (asking = "reset")}>{t("store.reset")}</button></div>
    {/if}
  {/if}

  {#if configure && !closed && !migration.needed}
    <details>
      <summary>{t(store.kind === "password" ? "store.password_change" : "store.password_add")}</summary>
      <p>{t("store.password_help")}</p>
      <form onsubmit={(event) => { event.preventDefault(); void send("PUT", "/secret-store/password", { password }, "store.password_done"); }}>
        <input type="text" hidden readonly autocomplete="username" value="Lutin" />
        <label for={uid + "-new"}>{t("store.password_new")}</label>
        <input id={uid + "-new"} type="password" minlength="8" autocomplete="new-password" bind:value={password} disabled={busy} />
        <label for={uid + "-again"}>{t("store.password_again")}</label>
        <input id={uid + "-again"} type="password" autocomplete="new-password" bind:value={again} disabled={busy} aria-invalid={differ} aria-describedby={differ ? uid + "-differ" : undefined} />
        <button type="submit" class="button" disabled={busy || password.length < 8 || again !== password}>{t("store.password_save")}</button>
        {#if differ}<p id={uid + "-differ"} class="differ">{t("store.password_differ")}</p>{/if}
      </form>
      {#if store.kind === "password"}
        <button type="button" class="button quiet" disabled={busy} onclick={() => send("PUT", "/secret-store/password", { password: "" }, "store.password_removed")}>{t("store.password_remove")}</button>
      {/if}
    </details>
  {/if}

  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if notice}<p class="done" role="status">{notice}</p>{/if}
</div>

<style>
  .store {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    margin: var(--space-3) 0;
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-accent-soft);
  }

  .store.warning {
    background: var(--color-warning-soft);
  }

  .store.danger {
    background: var(--color-danger-soft);
  }

  .state {
    display: flex;
    align-items: flex-start;
    gap: var(--space-3);
  }

  .mark {
    flex: none;
    color: var(--color-accent-text);
  }

  .warning .mark {
    color: var(--color-warning);
  }

  .danger .mark {
    color: var(--color-danger);
  }

  h3 {
    margin: 0;
    font-size: var(--text-md);
    font-weight: var(--weight-strong);
  }

  p {
    max-width: 70ch;
    margin: 0;
    color: var(--color-text);
    font-size: var(--text-sm);
  }

  .files {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .files li {
    display: flex;
    gap: var(--space-2);
    padding: var(--space-1) var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-pill);
    background: var(--color-surface);
    font-size: var(--text-sm);
  }

  .agree,
  details {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .actions,
  form {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  summary {
    min-height: var(--target);
    align-content: center;
    font-size: var(--text-sm);
    font-weight: var(--weight-strong);
    cursor: pointer;
  }

  details > :global(* + *) {
    margin-top: var(--space-2);
  }

  label {
    font-size: var(--text-sm);
  }

  .differ {
    color: var(--color-danger);
  }
</style>
