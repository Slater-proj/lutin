<script lang="ts">
  // The API centre (V2 UI-008), section « API » of Settings: where Lutin listens (GET /access), how a caller proves who it is, the paired devices
  // (GET /devices), the OpenAI-compatible endpoint with its tokens (GET /openai-endpoint, /openai-endpoint/tokens) and the health of the engine
  // (GET /status). It mostly shows: the access level and the devices are changed where they already are (links), and what is changed here is only the
  // endpoint (off by default) and its tokens, which need the configurator right. A token is shown once, when it is made; Lutin keeps a fingerprint.
  // A route that cannot be read says so on its own line; the others still show.
  import { onMount } from "svelte";
  import { api } from "../lib/api";
  import { copyText } from "../lib/clipboard";
  import { language, t, type MessageKey } from "../lib/messages";
  import { explainError } from "../lib/session_rights";
  import { authenticationOf, daysLeft, deviceCounts, exampleCommand, MAX_DAYS, parseDays, tokenState, whenText, type Device, type Token } from "../lib/api_centre";

  type Access = { level: string; port: number; public_url: string; address: string; restart_needed: boolean; remote_admin: { active: boolean }; levels: { id: string; title: string }[] };
  type Devices = { devices: Device[]; pairing_possible: boolean };
  type Endpoint = { enabled: boolean; base_url: string; routes: { method: string; path: string }[]; can_configure: boolean; limits: { days: { default: number; max: number } } };
  type Status = { restart: { needed: boolean }; offline: boolean; engine: { name: string; running: boolean }; model: string; installed_models: string[] };
  type Made = Token & { secret: string };

  const lang = language();
  let access = $state<Access | null>(null);
  let devices = $state<Devices | null>(null);
  let endpoint = $state<Endpoint | null>(null);
  let tokens = $state<Token[] | null>(null);
  let status = $state<Status | null>(null);
  let problems = $state<string[]>([]);
  let problem = $state("");
  let busy = $state(false);
  let now = $state(Math.floor(Date.now() / 1000));
  let understood = $state(false);
  let name = $state("");
  let days = $state("30");
  let formError = $state("");
  let made = $state<Made | null>(null);
  let revoking = $state("");
  let copied = $state("");
  let timer: ReturnType<typeof setTimeout> | undefined;

  const counts = $derived(devices ? deviceCounts(devices.devices) : null);
  const example = $derived(endpoint ? exampleCommand(endpoint.base_url) : "");

  async function loadTokens(): Promise<void> {
    tokens = endpoint?.can_configure ? (await api<{ tokens: Token[] }>("GET", "/openai-endpoint/tokens")).tokens : null;
    now = Math.floor(Date.now() / 1000);
  }

  async function load(): Promise<void> {
    const failed: string[] = [];
    const read = <T,>(path: string, keep: (answer: T) => void): Promise<void> => api<T>("GET", path).then(keep, (cause) => void failed.push(explainError(cause)));
    await Promise.all([
      read<Access>("/access", (answer) => (access = answer)),
      read<Devices>("/devices", (answer) => (devices = answer)),
      read<Endpoint>("/openai-endpoint", (answer) => (endpoint = answer)),
      read<Status>("/status", (answer) => (status = answer)),
    ]);
    await loadTokens().catch((cause) => void failed.push(explainError(cause)));
    problems = failed;
  }

  async function act(action: () => Promise<void>): Promise<void> {
    if (busy) return;
    busy = true;
    try {
      problem = "";
      await action();
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }

  const turn = (enabled: boolean): Promise<void> =>
    act(async () => {
      endpoint = await api<Endpoint>("PATCH", "/openai-endpoint", enabled ? { enabled, understood } : { enabled });
      understood = false;
    });

  const make = (): Promise<void> => {
    const wanted = parseDays(days);
    if (name.trim() === "") {
      formError = t("apic.token_name_needed");
      return Promise.resolve();
    }
    if (wanted === null) {
      formError = t("apic.token_days_range", MAX_DAYS);
      return Promise.resolve();
    }
    formError = "";
    return act(async () => {
      made = await api<Made>("POST", "/openai-endpoint/tokens", { name: name.trim(), days: wanted });
      name = "";
      await loadTokens();
    });
  };

  const revoke = (token: Token): Promise<void> =>
    act(async () => {
      await api("DELETE", `/openai-endpoint/tokens/${encodeURIComponent(token.id)}`);
      revoking = "";
      if (made?.id === token.id) made = null;
      await loadTokens();
    });

  async function copy(what: string, text: string): Promise<void> {
    await copyText(text);
    copied = what;
    clearTimeout(timer);
    timer = setTimeout(() => (copied = ""), 2500);
  }

  onMount(() => {
    void load();
    return () => clearTimeout(timer);
  });
</script>

<section class="api" aria-labelledby="api-title">
  <h2 id="api-title">{t("apic.title")}</h2>
  <p class="muted">{t("apic.intro")}</p>
  {#each problems as text, index (index)}<p class="problem" role="alert">{text}</p>{/each}
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}

  <dl>
    {#if access}
      <div class="row">
        <dt>{t("apic.server")}</dt>
        <dd>
          <p>{t(access.level === "local" ? "apic.server_here" : "apic.server_address", access.level === "local" ? "http://127.0.0.1:" + access.port + "/" : access.address)}</p>
          <p class="muted">{t("apic.server_port", String(access.port))}</p>
          {#if access.public_url}<p class="muted">{t("apic.server_public", access.public_url)}</p>{/if}
          <p><a href="#/machines/devices">{t("apic.change_in_devices")}</a></p>
        </dd>
      </div>
      <div class="row">
        <dt>{t("apic.level")}</dt>
        <dd>
          <p>{t("apic.level_is", access.levels.find((level) => level.id === access?.level)?.title ?? access.level)}</p>
          <p class="muted">{access.remote_admin.active ? t("apic.remote_on") : t("apic.remote_off")}</p>
          {#if access.restart_needed}<p class="warn">{t("apic.restart_saved")}</p>{/if}
        </dd>
      </div>
      <div class="row">
        <dt>{t("apic.auth")}</dt>
        <dd>
          <p>{t(("apic.auth." + authenticationOf(access.level)) as MessageKey)}</p>
          <p class="muted">{t("apic.auth_token")}</p>
        </dd>
      </div>
    {/if}

    {#if devices && counts}
      <div class="row">
        <dt>{t("apic.devices")}</dt>
        <dd>
          {#if counts.total === 0}
            <p>{t("apic.devices_none")}</p>
          {:else}
            <p>{t("apic.devices_count", counts.total, counts.writing, counts.reading)}</p>
            <ul class="plain" aria-label={t("apic.devices")}>
              {#each devices.devices as device (device.id)}
                <li><strong>{device.name}</strong> · {device.write ? t("apic.device_write") : t("apic.device_read")} · <span class="muted">{t("apic.device_seen", whenText(device.seen_at, lang))}</span></li>
              {/each}
            </ul>
          {/if}
          <p><a href="#/machines/devices">{t("apic.change_in_devices")}</a></p>
        </dd>
      </div>
    {/if}

    {#if endpoint}
      <div class="row">
        <dt>{t("apic.endpoint")}</dt>
        <dd>
          <p>{endpoint.enabled ? t("apic.endpoint_on", endpoint.base_url) : t("apic.endpoint_off")}</p>
          <p class="muted">{t("apic.endpoint_what")}</p>
          <p class="muted">{t("apic.endpoint_who")}</p>
          {#if endpoint.enabled}
            <p class="muted">{endpoint.routes.map((route) => route.method + " " + route.path).join(" · ")}</p>
            <p class="muted">{t("apic.example")}</p>
            <div class="code">
              <code>{example}</code>
              <button type="button" class="button" onclick={() => copy("example", example)}>{t("apic.copy")}</button>
              {#if copied === "example"}<span role="status">{t("apic.copied")}</span>{/if}
            </div>
          {/if}
          {#if endpoint.can_configure}
            {#if endpoint.enabled}
              <div class="actions"><button type="button" class="button" disabled={busy} onclick={() => turn(false)}>{t("apic.endpoint_turn_off")}</button></div>
            {:else}
              <label class="check"><input id="api-understood" type="checkbox" bind:checked={understood} disabled={busy} /> {t("apic.endpoint_understood")}</label>
              <div class="actions"><button type="button" class="button primary" disabled={busy || !understood} onclick={() => turn(true)}>{t("apic.endpoint_turn_on")}</button></div>
            {/if}
          {:else}
            <p class="muted">{t("apic.only_configurator")}</p>
          {/if}
        </dd>
      </div>
    {/if}

    {#if endpoint?.can_configure && tokens}
      <div class="row">
        <dt>{t("apic.tokens")}</dt>
        <dd>
          {#if made}
            <div class="secret" role="status">
              <p><strong>{t("apic.token_secret_for", made.name)}</strong></p>
              <p>{t("apic.token_secret")}</p>
              <div class="code">
                <input type="text" readonly value={made.secret} aria-label={t("apic.token_secret_for", made.name)} onfocus={(event) => event.currentTarget.select()} />
                <button type="button" class="button" onclick={() => copy("secret", made?.secret ?? "")}>{t("apic.copy")}</button>
                {#if copied === "secret"}<span>{t("apic.copied")}</span>{/if}
              </div>
              <div class="actions"><button type="button" class="button" onclick={() => (made = null)}>{t("apic.token_done")}</button></div>
            </div>
          {/if}
          {#if tokens.length === 0}
            <p>{t("apic.tokens_none")}</p>
          {:else}
            <ul class="plain" aria-label={t("apic.tokens")}>
              {#each tokens as token (token.id)}
                {@const state = tokenState(token, now)}
                <li>
                  <p>
                    <strong>{token.name}</strong> · <span class={"tag " + state}>{t(("apic.token_state." + state) as MessageKey)}</span>
                  </p>
                  <p class="muted">
                    {state === "expired" ? t("apic.token_ended", whenText(token.expires, lang)) : t("apic.token_ends", whenText(token.expires, lang), daysLeft(token, now))}
                    · {token.last_used === null ? t("apic.token_never") : t("apic.token_last", whenText(token.last_used, lang))}
                  </p>
                  {#if revoking === token.id}
                    <p class="confirm" role="group" aria-label={t("apic.token_revoke_confirm", token.name)}>
                      <span>{t("apic.token_revoke_confirm", token.name)}</span>
                      <button type="button" class="button danger" disabled={busy} onclick={() => revoke(token)}>{t("apic.token_revoke_yes")}</button>
                      <button type="button" class="button" onclick={() => (revoking = "")}>{t("chat.cancel")}</button>
                    </p>
                  {:else}
                    <div class="actions"><button type="button" class="button" disabled={busy} onclick={() => (revoking = token.id)}>{t("apic.token_revoke")}</button></div>
                  {/if}
                </li>
              {/each}
            </ul>
          {/if}
          <form
            class="form"
            onsubmit={(event) => {
              event.preventDefault();
              void make();
            }}
          >
            <p><strong>{t("apic.token_new")}</strong></p>
            <label>{t("apic.token_name")} <input id="api-token-name" type="text" bind:value={name} maxlength="60" autocomplete="off" disabled={busy} /></label>
            <label>{t("apic.token_days")} <input id="api-token-days" type="text" inputmode="numeric" bind:value={days} size="4" disabled={busy} /></label>
            {#if formError}<p class="problem" role="alert">{formError}</p>{/if}
            <div class="actions"><button type="submit" class="button primary" disabled={busy}>{t("apic.token_make")}</button></div>
          </form>
        </dd>
      </div>
    {/if}

    {#if status}
      <div class="row">
        <dt>{t("apic.health")}</dt>
        <dd>
          <p>{t("apic.health_engine", status.engine.name, status.engine.running ? t("apic.running") : t("apic.stopped"))}</p>
          <p>{t("apic.health_model", status.model || "-", status.installed_models.length)}</p>
          {#if status.offline}<p class="muted">{t("apic.health_offline")}</p>{/if}
          {#if status.restart.needed}<p class="warn">{t("apic.health_restart")}</p>{/if}
          <p><a href="#/machines/health">{t("apic.health_more")}</a></p>
        </dd>
      </div>
    {/if}
  </dl>
</section>

<style>
  .api {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  h2,
  p,
  dl {
    margin: 0;
  }

  h2 {
    font-size: var(--text-lg);
  }

  dl {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  .row {
    position: relative; /* the positioned texts inside (hidden for the eyes) scroll with it, never lengthen an outer area */
    display: grid;
    grid-template-columns: minmax(8rem, 12rem) 1fr;
    gap: var(--space-3);
    padding-top: var(--space-2);
    border-top: 1px solid var(--color-border);
  }

  dt {
    font-weight: 600;
  }

  dd {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    min-width: 0;
    margin: 0;
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .problem {
    color: var(--color-danger);
  }

  .warn {
    font-weight: 600;
  }

  .plain {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .tag {
    padding: 0 var(--space-2);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
    font-size: var(--text-xs);
    font-weight: 600;
  }

  .code,
  .actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  code,
  .code input {
    flex: 1 1 18rem;
    min-width: 0;
    overflow-wrap: anywhere;
    font-family: var(--font-mono, monospace);
    font-size: var(--text-sm);
  }

  .check {
    display: inline-flex;
    align-items: flex-start;
    gap: var(--space-1);
  }

  .secret {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md, 0.5rem);
  }

  .form {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding-top: var(--space-2);
    border-top: 1px solid var(--color-border);
  }

  .form label {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .form input {
    min-width: 0;
    max-width: 100%;
  }

  @media (max-width: 720px) {
    .row {
      grid-template-columns: 1fr;
    }
  }
</style>
