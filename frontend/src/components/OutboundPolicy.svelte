<script lang="ts">
  // What one project lets leave this machine, and whether its personal data is replaced on the way: switches kept as soon as they move. Opening the Internet says first what it means and waits for a yes;
  // closing never asks. Drawn in the permissions of a project and in the Log.
  import { api } from "../lib/api";
  import { held } from "../lib/held";
  import { t } from "../lib/messages";
  import type { Policy } from "../lib/outbound";
  import { explainError } from "../lib/session_rights";

  let { policy, canConfigure, onchanged }: { policy: Policy; canConfigure: boolean; onchanged: (policy: Policy) => void } = $props();

  let asking = $state(false);
  let busy = $state(false);
  let problem = $state("");
  const id = $derived("outbound-" + policy.project);

  async function put(change: Partial<Policy>): Promise<void> {
    asking = false;
    busy = true;
    problem = "";
    try {
      onchanged(await api<Policy>("PUT", `/outbound/policies/${encodeURIComponent(policy.project)}`, { local_network: policy.local_network, internet: policy.internet, ...change }));
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }

  function internet(event: Event & { currentTarget: HTMLInputElement }): void {
    if (!event.currentTarget.checked) return void put({ internet: false });
    event.currentTarget.checked = false; // stays off until the yes
    asking = true;
  }
</script>

<div class="policy">
  <div class="line">
    <input id={id + "-lan"} type="checkbox" role="switch" checked={policy.local_network} use:held={{ value: policy.local_network, busy }} disabled={!canConfigure || busy} onchange={(event) => put({ local_network: event.currentTarget.checked })} aria-describedby={id + "-lan-help"} />
    <div><label for={id + "-lan"}>{t("journal.allow_lan")}</label><p id={id + "-lan-help"}>{t("journal.allow_lan_help")}</p></div>
  </div>
  <div class="line">
    <input id={id + "-web"} type="checkbox" role="switch" checked={policy.internet} use:held={{ value: policy.internet, busy }} disabled={!canConfigure || busy} onchange={internet} aria-describedby={id + "-web-help"} />
    <div><label for={id + "-web"}>{t("journal.allow_internet")}</label><p id={id + "-web-help"}>{t("journal.allow_internet_help")}</p></div>
  </div>
  <div class="line">
    <input id={id + "-hide"} type="checkbox" role="switch" checked={policy.hide_personal ?? true} use:held={{ value: policy.hide_personal ?? true, busy }} disabled={!canConfigure || busy} onchange={(event) => put({ hide_personal: event.currentTarget.checked })} aria-describedby={id + "-hide-help"} />
    <div><label for={id + "-hide"}>{t("journal.hide_personal")}</label><p id={id + "-hide-help"}>{t("journal.hide_personal_help")}</p></div>
  </div>
  {#if asking}
    <div class="confirm" role="group" aria-label={t("journal.allow_internet")}>
      <p>{t("journal.confirm_internet")}</p>
      <button type="button" class="button primary" disabled={busy} onclick={() => put({ internet: true })}>{t("journal.allow")}</button>
      <button type="button" class="button" onclick={() => (asking = false)}>{t("chat.cancel")}</button>
    </div>
  {/if}
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
</div>

<style>
  .policy {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  .line {
    display: flex;
    align-items: flex-start;
    gap: var(--space-3);
  }

  .line label {
    font-weight: var(--weight-strong);
  }

  p {
    margin: 0;
  }

  .line p {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .problem {
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-danger);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }
</style>
