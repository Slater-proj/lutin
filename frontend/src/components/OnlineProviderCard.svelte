<script lang="ts">
  // One provider: its key (checked before it is kept, never shown again), then the models it brings to the menus.
  import { tick } from "svelte";
  import { api } from "../lib/api";
  import { colon, t } from "../lib/messages";
  import type { OnlineProvider } from "../lib/online";
  import { explainError } from "../lib/session_rights";
  import Box from "./Box.svelte";
  import OnlineCatalogue from "./OnlineCatalogue.svelte";

  let { provider, canConfigure, offline, onchanged }: { provider: OnlineProvider; canConfigure: boolean; offline: boolean; onchanged: (provider: OnlineProvider) => void } = $props();

  let entering = $state(false);
  let forgetting = $state(false);
  let choosing = $state(false);
  let key = $state("");
  let busy = $state(false);
  let problem = $state("");
  let done = $state("");
  let field: HTMLInputElement | undefined = $state();

  async function enter(): Promise<void> {
    entering = true;
    done = problem = "";
    await tick();
    field?.focus();
  }

  async function save(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    if (!key.trim()) return field?.focus();
    busy = true;
    problem = "";
    try {
      const kept = await api<OnlineProvider>("PUT", `/online/providers/${provider.id}/key`, { key: key.trim() });
      key = "";
      entering = false;
      choosing = kept.chosen.length === 0;
      done = kept.chosen.length === 0 ? t("online.key_kept") : t("budget.saved");
      onchanged(kept);
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }

  async function setFree(event: Event & { currentTarget: HTMLInputElement }): Promise<void> {
    const box = event.currentTarget;
    const free = box.checked;
    problem = "";
    try {
      onchanged(await api<OnlineProvider>("PUT", `/online/providers/${provider.id}/plan`, { free }));
    } catch (cause) {
      box.checked = !free;
      problem = explainError(cause);
    }
  }

  async function forget(): Promise<void> {
    busy = true;
    problem = "";
    try {
      onchanged(await api<OnlineProvider>("DELETE", `/online/providers/${provider.id}/key`));
      forgetting = choosing = false;
      done = "";
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }
</script>

<Box>
  <div class="head" data-provider={provider.id}>
    <h3>{provider.name}</h3>
    <span class="tag" class:ready={provider.ready} class:bad={provider.key && !provider.ready}>{t(!provider.key ? "online.no_key" : provider.ready ? "online.ready" : "online.not_ready")}</span>
    {#if canConfigure && !entering}
      <div class="actions">
        {#if provider.key}
          <button type="button" class="button quiet" aria-expanded={choosing} disabled={!provider.ready} onclick={() => (choosing = !choosing)}>{t(choosing ? "online.choose_close" : "online.choose")}<span class="visually-hidden">{colon("", provider.name)}</span></button>
          <button type="button" class="button quiet" onclick={enter}>{t("online.change_key")}<span class="visually-hidden">{colon("", provider.name)}</span></button>
          <button type="button" class="button quiet danger" onclick={() => (forgetting = true)}>{t("online.key_forget")}<span class="visually-hidden">{colon("", provider.name)}</span></button>
        {:else}
          <button type="button" class="button" disabled={offline} onclick={enter}>{t("online.add_key")}<span class="visually-hidden">{colon("", provider.name)}</span></button>
        {/if}
      </div>
    {/if}
  </div>
  {#if provider.key && !provider.ready && provider.detail}<p class="problem">{provider.detail}</p>{/if}
  {#if entering}
    <form onsubmit={save}>
      <label for={"key-" + provider.id}>{t("online.key", provider.name)}</label>
      <div class="row">
        <input id={"key-" + provider.id} bind:this={field} type="password" autocomplete="off" spellcheck="false" bind:value={key} aria-describedby={"key-help-" + provider.id} />
        <button type="submit" class="button primary" disabled={busy}>{t(busy ? "online.key_checking" : "online.key_check")}</button>
        <button type="button" class="button" onclick={() => ((entering = false), (key = ""), (problem = ""))}>{t("chat.cancel")}</button>
      </div>
      <p id={"key-help-" + provider.id} class="muted">{t("online.key_help", provider.name)} <a href={provider.key_page} target="_blank" rel="noreferrer noopener">{t("online.key_page", new URL(provider.key_page).host)}</a></p>
    </form>
  {/if}
  {#if forgetting}
    <div class="confirm" role="group" aria-label={t("online.key_forget")}>
      <p>{t("online.key_forget_confirm", provider.name)}</p>
      <button type="button" class="button danger" disabled={busy} onclick={forget}>{t("online.key_forget")}</button>
      <button type="button" class="button" onclick={() => (forgetting = false)}>{t("chat.cancel")}</button>
    </div>
  {/if}
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  <p class="done" role="status">{done}</p>
  {#if provider.key}
    {#if provider.free_plan}
      <label class="free"><input type="checkbox" checked={!!provider.free} disabled={!canConfigure} aria-describedby={"free-" + provider.id} onchange={setFree} />{t("online.free")}</label>
      <p id={"free-" + provider.id} class="muted">{t(provider.free ? "online.free_on" : "online.free_help", provider.name)}</p>
    {/if}
    {#if provider.chosen.length}
      <div class="chosen"><span class="muted">{t("online.chosen")}</span>{#each provider.chosen as model (model)}<span class="chip">{model}</span>{/each}</div>
    {:else}
      <p class="muted">{t("online.none_chosen")}</p>
    {/if}
    {#if choosing && provider.ready}<OnlineCatalogue {provider} {canConfigure} {onchanged} />{/if}
  {/if}
</Box>

<style>
  .head,
  .row,
  .actions,
  .chosen {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2) var(--space-3);
  }

  .free {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target);
  }

  .actions {
    gap: var(--space-2);
    margin-inline-start: auto;
  }

  h3,
  p {
    margin: 0;
  }

  h3 {
    font-size: var(--text-md);
  }

  .tag,
  .chip {
    padding: 0.1rem var(--space-3);
    border-radius: var(--radius-pill);
    background: var(--color-surface-raised);
    font-size: var(--text-sm);
    overflow-wrap: anywhere;
  }

  .tag.ready {
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
  }

  .tag.bad {
    background: var(--color-danger-soft);
  }

  .chosen {
    gap: var(--space-2);
  }

  form {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  form label {
    font-weight: var(--weight-strong);
  }

  form input {
    flex: 1 1 16rem;
    min-width: 0;
    min-height: var(--target);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .done:empty {
    display: none;
  }

  .done {
    color: var(--color-accent-text);
    font-size: var(--text-sm);
  }

  .problem {
    color: var(--color-danger);
    font-size: var(--text-sm);
  }
</style>
