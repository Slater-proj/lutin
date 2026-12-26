<script lang="ts">
  // The security overview (V2 UI-005), first part of the section « Safety » of Settings: network access (GET /access), strict offline mode
  // (GET /offline), the approval rules (GET /approval-rules) and the connectors with the tools the model may call (GET /mcp-connectors), read
  // together and put in words. It only shows: each line says where the setting is changed (the components that change them are unchanged, nothing
  // is duplicated). The trash and the snapshots are listed with their restore (the configurator right only; V2 SECURITY-004, EXECUTION-007). What this
  // version does not have (the history of approvals) is said as missing, never drawn as a state. A route that cannot be read says so on its own line; the others still show.
  import { onMount } from "svelte";
  import { api } from "../lib/api";
  import { t, type MessageKey } from "../lib/messages";
  import { loadRights, may } from "../lib/rights.svelte";
  import { explainError } from "../lib/session_rights";
  import SecurityTrash from "./SecurityTrash.svelte";
  import SecuritySnapshots from "./SecuritySnapshots.svelte";
  import { connectorState, ruleCounts, toolSummary, type ConnectorView, type Rule } from "../lib/security_centre";

  type Access = { level: string; saved: { level: string }; restart_needed: boolean; remote_admin: { active: boolean }; levels: { id: string; title: string }[] };
  type Offline = { active: boolean; forced: boolean; allowed_hosts: string[] };
  type Rules = { rules: Rule[]; project_rules: Rule[]; hardline: string[] };
  type Connectors = { connectors: ConnectorView[]; tool_limit: { ecartes: number } };

  let access = $state<Access | null>(null);
  let offline = $state<Offline | null>(null);
  let rules = $state<Rules | null>(null);
  let connectors = $state<Connectors | null>(null);
  let problems = $state<string[]>([]);
  const configure = $derived(may());
  let trashRead = $state(0); // read again after a snapshot is restored

  const counts = $derived(rules ? ruleCounts(rules.rules) : null);

  function readAll(): void {
    const failed: string[] = [];
    const read = <T,>(path: string, keep: (answer: T) => void): Promise<void> =>
      api<T>("GET", path).then(keep, (cause) => void failed.push(explainError(cause)));
    void Promise.all([
      read<Access>("/access", (answer) => (access = answer)),
      read<Offline>("/offline", (answer) => (offline = answer)),
      read<Rules>("/approval-rules", (answer) => (rules = answer)),
      read<Connectors>("/mcp-connectors", (answer) => (connectors = answer)),
    ]).then(() => (problems = failed));
  }

  onMount(() => {
    void loadRights();
    readAll();
    // an overview: offline mode or a rule changed in another tab or from another device shows when the page is looked at again
    const again = (): void => {
      if (document.visibilityState === "visible") readAll();
    };
    addEventListener("focus", again);
    document.addEventListener("visibilitychange", again);
    return () => {
      removeEventListener("focus", again);
      document.removeEventListener("visibilitychange", again);
    };
  });
</script>

<section class="security" aria-labelledby="security-title">
  <h2 id="security-title">{t("sec.title")}</h2>
  <p class="muted">{t("sec.intro")}</p>
  {#each problems as problem, index (index)}<p class="problem" role="alert">{problem}</p>{/each}

  <dl>
    {#if access}
      <div class="row">
        <dt>{t("sec.network")}</dt>
        <dd>
          <p>{t("sec.network_level", access.levels.find((level) => level.id === access?.level)?.title ?? access.level)}</p>
          <p>{access.remote_admin.active ? t("sec.network_remote_on") : t("sec.network_remote_off")}</p>
          {#if access.restart_needed}<p class="warn">{t("sec.network_restart")}</p>{/if}
          <p><a href="#/machines/devices">{t("sec.network_change")}</a></p>
        </dd>
      </div>
    {/if}
    {#if offline}
      <div class="row">
        <dt>{t("sec.offline")}</dt>
        <dd>
          <p>{offline.active ? t("offline.on") : t("offline.off")}</p>
          {#if offline.active && offline.forced}<p>{t("sec.offline_forced")}</p>{/if}
          {#if offline.active && offline.allowed_hosts.length > 0}<p class="muted">{t("sec.offline_hosts", offline.allowed_hosts.join(", "))}</p>{/if}
          <p class="muted">{t("sec.below")}</p>
        </dd>
      </div>
    {/if}
    {#if rules && counts}
      <div class="row">
        <dt>{t("sec.rules")}</dt>
        <dd>
          <p>{t("sec.rules_counts", counts.deny, counts.ask, counts.allow, rules.project_rules.length)}</p>
          <p class="muted">{t("sec.rules_hardline", rules.hardline.length)}</p>
          <p class="muted">{t("sec.below")}</p>
        </dd>
      </div>
    {/if}
    {#if connectors}
      <div class="row">
        <dt>{t("sec.mcp")}</dt>
        <dd>
          {#if connectors.connectors.length === 0}
            <p>{t("sec.mcp_none")}</p>
          {:else}
            <ul class="plain" aria-label={t("sec.mcp")}>
              {#each connectors.connectors as connector (connector.id)}
                {@const state = connectorState(connector)}
                {@const tools = toolSummary(connector)}
                <li>
                  <p><strong>{connector.name}</strong> · {t(("sec.mcp_kind." + connector.kind) as MessageKey)} · <span class={"tag " + state}>{t(("sec.mcp_state." + state) as MessageKey)}</span></p>
                  {#if connector.error}<p class="problem">{connector.error}</p>{/if}
                  <p>{t("sec.mcp_tools", tools.allowed.length, tools.total)}</p>
                  {#if tools.allowed.length > 0}<p class="muted">{t("sec.mcp_allowed", tools.allowed.join(", "))}</p>{/if}
                  {#if tools.writing.length > 0}<p class="warn">{t("sec.mcp_writing", tools.writing.join(", "))}</p>{/if}
                </li>
              {/each}
            </ul>
          {/if}
          {#if connectors.tool_limit.ecartes > 0}<p class="warn">{t("sec.mcp_left_out", connectors.tool_limit.ecartes)}</p>{/if}
          <p><a href="#/extensions/connectors">{t("sec.mcp_change")}</a></p>
        </dd>
      </div>
    {/if}
    <div class="row">
      <dt>{t("sec.trash")}</dt>
      <dd>{#key trashRead}<SecurityTrash {configure} />{/key}</dd>
    </div>
    <div class="row">
      <dt>{t("sec.snapshots")}</dt>
      <dd><SecuritySnapshots {configure} onrestored={() => (trashRead += 1)} /></dd>
    </div>
    <div class="row">
      <dt>{t("sec.missing")}</dt>
      <dd>
        <ul class="plain">
          <li>{t("sec.missing_history")}</li>
        </ul>
      </dd>
    </div>
  </dl>
</section>

<style>
  .security {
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

  @media (max-width: 720px) {
    .row {
      grid-template-columns: 1fr;
    }
  }
</style>
