<script lang="ts">
  // A request the gate did not let leave (ADR 0057): why, what it holds and may cost, and what the person can do about it. They read the exact words before
  // they say yes; nothing was sent, and closing the card sends nothing.
  import { api } from "../lib/api";
  import { formatBytes } from "../lib/format";
  import { language, t } from "../lib/messages";
  import { dollars, type Preview, type Refusal } from "../lib/online";
  import { NO_PROJECT, type Policies, type Policy } from "../lib/outbound";
  import { may } from "../lib/rights.svelte";
  import { explainError } from "../lib/session_rights";
  import Icon from "./Icon.svelte";
  import SentWords from "./SentWords.svelte";
  import SidePanel from "./SidePanel.svelte";

  let { refusal, canStay, onresend, onstay, onclose }: {
    refusal: Refusal;
    /** An engine of this machine can answer instead. */
    canStay: boolean;
    /** Allowed now: the same message is sent again. */
    onresend: () => void;
    onstay: () => void;
    onclose: () => void;
  } = $props();

  const lang = language();
  let preview = $state<Preview | null>(null);
  let gone = $state(false); // the request is no longer kept (an hour went by, or Lutin started again): it is made again to be read
  let reading = $state(false);
  let sure = $state(false);
  let busy = $state(false);
  let problem = $state("");
  let readButton: HTMLButtonElement | undefined = $state();
  let title: HTMLElement | undefined = $state();
  const policy = $derived(refusal.rule === "policy");
  const who = $derived(preview?.service || refusal.asked?.name || refusal.host);
  const facts = $derived(
    preview
      ? [
          preview.estimate !== null ? t("consent.cost", dollars(preview.estimate, lang)) : "",
          t("consent.size", formatBytes(preview.bytes, lang)),
          preview.masked ? t("consent.masked", preview.masked) : "",
          preview.hidden.length ? t("consent.hidden", preview.hidden.length) : "",
        ].filter(Boolean)
      : [],
  );

  $effect(() => {
    title?.focus({ preventScroll: true });
  });

  $effect(() => {
    if (!refusal.preview) return;
    api<Preview>("GET", `/outbound/previews/${encodeURIComponent(refusal.preview)}`).then((read) => (preview = read), () => (gone = true));
  });

  async function allowed(action: () => Promise<unknown>): Promise<void> {
    busy = true;
    problem = "";
    try {
      await action();
      onresend();
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }

  /** This message, or all those of this conversation until Lutin stops. */
  const allow = (what: "once" | "conversation"): Promise<void> => allowed(() => api("POST", `/outbound/previews/${encodeURIComponent(refusal.preview)}/allow`, { for: what }));

  /** The switch of the project for the place the request goes to; its other switch stays as it is. */
  const always = (): Promise<void> =>
    allowed(async () => {
      const project = refusal.project || NO_PROJECT;
      const { policies } = await api<Policies>("GET", "/outbound/policies");
      const kept = policies.find((entry: Policy) => entry.project === project);
      const opened = { local_network: kept?.local_network ?? false, internet: kept?.internet ?? false, [refusal.place === "local_network" ? "local_network" : "internet"]: true };
      await api("PUT", `/outbound/policies/${encodeURIComponent(project)}`, opened);
    });

  function closeReading(): void {
    reading = false;
    readButton?.focus();
  }
</script>

<section class="consent" aria-labelledby="consent-title">
  <div class="head">
    <Icon name="shield" size={20} />
    <h2 id="consent-title" tabindex="-1" bind:this={title}>{t("consent.title")}</h2>
    <button type="button" class="close" onclick={onclose}><Icon name="close" size={18} /><span class="visually-hidden">{t("consent.close")}</span></button>
  </div>
  <p>{policy ? t(refusal.place === "local_network" ? "consent.policy_lan" : "consent.policy", who, refusal.host) : refusal.message}</p>
  {#if policy && facts.length}<ul class="facts">{#each facts as fact (fact)}<li>{fact}</li>{/each}</ul>{/if}
  {#if policy && !may()}<p class="muted">{t("consent.no_right")}</p>{/if}
  {#if sure}
    <div class="confirm" role="group" aria-label={t("consent.always")}>
      <p>{t("consent.always_confirm", who)}</p>
      <button type="button" class="button primary" disabled={busy} onclick={always}>{t("journal.allow")}</button>
      <button type="button" class="button" onclick={() => (sure = false)}>{t("chat.cancel")}</button>
    </div>
  {:else}
    <div class="actions">
      {#if policy && may()}
        {#if preview}
          <button type="button" class="button primary" disabled={busy} title={t("consent.once_help")} onclick={() => allow("once")}>{t("consent.once")}</button>
          <button type="button" class="button" disabled={busy} title={t("consent.conversation_help")} onclick={() => allow("conversation")}>{t("consent.conversation")}</button>
        {:else if gone}<button type="button" class="button primary" disabled={busy} onclick={onresend}>{t("consent.again")}</button>{/if}
        <button type="button" class="button" disabled={busy} title={t("consent.always_help")} onclick={() => (sure = true)}>{t("consent.always")}</button>
      {:else if refusal.rule === "price"}
        <a class="button primary" href="#/models/online">{t("consent.set_price")}</a>
      {:else if refusal.rule === "budget"}
        <a class="button primary" href="#/journal/budget">{t("consent.set_budget")}</a>
      {:else if refusal.rule === "offline"}
        <a class="button" href="#/settings/safety">{t("thread.see_offline")}</a>
      {/if}
      {#if canStay}<button type="button" class="button" disabled={busy} title={t("consent.stay_help")} onclick={onstay}>{t("consent.stay")}</button>{/if}
      {#if preview}<button type="button" class="button quiet" bind:this={readButton} onclick={() => (reading = true)}><Icon name="eye" size={16} /> {t("consent.read")}</button>{/if}
    </div>
  {/if}
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
</section>
{#if reading && preview}
  <SidePanel fixed name="preview-panel" kind={t("consent.exact")} title={preview.service + " · " + preview.model} closeLabel={t("consent.close")} onclose={closeReading}>
    <p class="muted">{t("consent.exact_help")}</p>
    {#if preview.hidden.length}<p class="muted">{t("consent.stand_ins", preview.hidden.join(", "))}</p>{/if}
    <SentWords text={preview.text} label={t("consent.exact")} />
  </SidePanel>
{/if}

<style>
  .consent {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--color-waiting);
    border-radius: var(--radius-lg);
    background: var(--color-waiting-soft);
    animation: consent-in var(--motion-slow) var(--ease-standard);
  }

  @keyframes consent-in {
    from {
      opacity: 0;
      transform: translateY(var(--motion-rise));
    }
  }

  .head {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    color: var(--color-waiting);
  }

  h2 {
    flex: 1;
    margin: 0;
    color: var(--color-text);
    font-size: var(--text-md);
    outline: none;
  }

  p {
    margin: 0;
    overflow-wrap: anywhere;
  }

  .facts {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
    font-size: var(--text-sm);
  }

  .facts li {
    padding: 0.1rem var(--space-3);
    border-radius: var(--radius-pill);
    background: var(--color-surface);
    font-variant-numeric: tabular-nums;
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .actions .quiet {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
  }

  .close {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: var(--target);
    min-height: var(--target);
    border: 0;
    border-radius: var(--radius-md);
    background: transparent;
    color: var(--color-text);
    cursor: pointer;
  }

  .close:hover {
    background: var(--color-surface);
  }

  /* A phone: the field stays in reach under the card. */
  @media (max-width: 720px) {
    .consent {
      flex: none;
      gap: var(--space-2);
      padding: var(--space-2) var(--space-3);
      font-size: var(--text-sm);
    }

    .actions .button {
      flex: 1 1 40%;
      justify-content: center;
      padding-inline: var(--space-2);
    }
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .problem {
    color: var(--color-danger);
  }
</style>
