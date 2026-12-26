<script lang="ts">
  // The heartbeat of a conversation (V2 RUNTIME-021), in the tools of the conversation: a periodic check inside it, only when it is idle, OFF until a
  // person turns it on. It shows the state, the period and the idle delay, the checklist, the last check and the history with the ticks that were
  // missed and folded into each line. A session with the configurator right creates it (always off), turns it on or off, changes it and deletes it
  // (after a second step); another reads only. Read again every 15 s while the panel is open.
  import { seenInterval } from "../lib/seen_interval";
  import { onDestroy, onMount } from "svelte";
  import { api } from "../lib/api";
  import { changeBody, creationBody, EVERY_RANGE, formOf, IDLE_RANGE, missedOf, needsAttention, ofConversation, valid, CHECKLIST_MAX, type Form, type Heartbeat } from "../lib/heartbeats";
  import { t, type MessageKey } from "../lib/messages";
  import { explainError } from "../lib/session_rights";
  import { shownMoment } from "../lib/tasks";

  let { conversation, canConfigure }: { conversation: string; canConfigure: boolean } = $props();

  let loaded = $state(false);
  let beat = $state<Heartbeat | null>(null);
  let editing = $state(false);
  let deleting = $state(false);
  let form = $state<Form>({ every: EVERY_RANGE.start, idle: IDLE_RANGE.start, checklist: "" });
  let busy = $state(false);
  let problem = $state("");
  let notice = $state("");
  let timer: ReturnType<typeof setInterval> | undefined;

  const baseState = $derived(beat ? (beat.state === "running" ? "running" : beat.enabled ? "armed" : "off") : "off");

  let sequence = 0;
  async function load(): Promise<void> {
    const mine = ++sequence;
    try {
      const answer = await api<{ heartbeats: Heartbeat[] }>("GET", "/heartbeats");
      if (mine !== sequence) return;
      beat = ofConversation(answer.heartbeats, conversation);
      problem = "";
    } catch (cause) {
      problem = explainError(cause);
    }
    loaded = true;
  }

  async function act(action: () => Promise<void>): Promise<void> {
    if (busy) return;
    busy = true;
    problem = "";
    notice = "";
    try {
      await action();
    } catch (cause) {
      problem = explainError(cause);
    }
    busy = false;
  }

  const create = (event: SubmitEvent): Promise<void> => {
    event.preventDefault();
    return act(async () => {
      beat = await api<Heartbeat>("POST", "/heartbeats", creationBody(conversation, form));
      notice = t("hb.created");
    });
  };

  const toggle = (): Promise<void> =>
    act(async () => {
      if (beat) beat = await api<Heartbeat>("PATCH", "/heartbeats/" + encodeURIComponent(beat.id), { enabled: !beat.enabled });
    });

  const save = (): Promise<void> =>
    act(async () => {
      if (!beat) return;
      const body = changeBody(beat, form);
      if (Object.keys(body).length) beat = await api<Heartbeat>("PATCH", "/heartbeats/" + encodeURIComponent(beat.id), body);
      editing = false;
      notice = t("hb.saved");
    });

  const remove = (): Promise<void> =>
    act(async () => {
      if (!beat) return;
      await api("DELETE", "/heartbeats/" + encodeURIComponent(beat.id));
      beat = null;
      deleting = false;
      editing = false;
    });

  function startEditing(): void {
    if (beat) form = formOf(beat);
    editing = true;
  }

  onMount(() => {
    void load();
    timer = seenInterval(() => {
      if (!busy && !editing) void load();
    }, 15000);
  });
  onDestroy(() => clearInterval(timer));
</script>

{#snippet fields()}
  <label for="hb-every">{t("hb.f_every")}</label>
  <input id="hb-every" type="number" min={EVERY_RANGE.min} max={EVERY_RANGE.max} bind:value={form.every} />
  <label for="hb-idle">{t("hb.f_idle")}</label>
  <input id="hb-idle" type="number" min={IDLE_RANGE.min} max={IDLE_RANGE.max} bind:value={form.idle} />
  <label for="hb-checklist">{t("hb.f_checklist")}</label>
  <textarea id="hb-checklist" rows="3" maxlength={CHECKLIST_MAX} bind:value={form.checklist}></textarea>
{/snippet}

<div class="heartbeat" role="group" aria-labelledby="hb-title">
  <h3 id="hb-title">{t("hb.title")}</h3>
  <p class="muted">{t("hb.help")}</p>
  {#if !loaded}
    <p class="muted">{t("diag.loading")}</p>
  {:else if beat === null}
    <p class="muted">{t("hb.none")}</p>
    {#if canConfigure}
      <form class="form" onsubmit={create}>
        {@render fields()}
        <div class="actions"><button type="submit" class="button" disabled={busy || !valid(form)}>{t("hb.create")}</button></div>
      </form>
    {/if}
  {:else}
    <p class="line">
      <span class="tag">{t(("hb.state." + baseState) as MessageKey)}</span>
      {#if beat.last_outcome && needsAttention(beat)}<span class="tag">{t(("hb.outcome." + beat.last_outcome) as MessageKey)}</span>{/if}
    </p>
    <p class="muted">{t("hb.every", beat.every_minutes, beat.idle_minutes)}{#if beat.next_tick}{" "}· {t("hb.next", shownMoment(beat.next_tick))}{/if}</p>
    <p class="muted">
      {#if beat.last_tick && beat.last_outcome}{t("hb.last", shownMoment(beat.last_tick), t(("hb.outcome." + beat.last_outcome) as MessageKey), beat.runs)}{:else}{t("hb.never")}{/if}
    </p>
    {#if editing}
      <form
        class="form"
        onsubmit={(event) => {
          event.preventDefault();
          void save();
        }}
      >
        {@render fields()}
        <div class="actions">
          <button type="submit" class="button primary" disabled={busy || !valid(form)}>{t("hb.save")}</button>
          <button type="button" class="button" disabled={busy} onclick={() => (editing = false)}>{t("chat.cancel")}</button>
        </div>
      </form>
    {:else}
      <p><strong>{t("hb.checklist")}</strong></p>
      <p class="checklist">{beat.checklist}</p>
    {/if}
    <details>
      <summary>{t("hb.history")} ({beat.history.length})</summary>
      {#if beat.history.length === 0}
        <p class="muted">{t("hb.history_none")}</p>
      {:else}
        <ol class="history">
          {#each [...beat.history].reverse() as tick, index (index)}
            <li>
              {shownMoment(tick.time)} · <strong>{t(("hb.outcome." + tick.outcome) as MessageKey)}</strong>{#if missedOf(tick)}{" "}· {t("hb.missed", missedOf(tick))}{/if}
              {#if tick.text}<br /><span class="muted">{tick.text}</span>{/if}
            </li>
          {/each}
        </ol>
      {/if}
    </details>
    {#if canConfigure && !editing}
      <div class="actions">
        <button type="button" class="button primary" disabled={busy} onclick={toggle}>{beat.enabled ? t("hb.turn_off") : t("hb.turn_on")}</button>
        <button type="button" class="button" disabled={busy} onclick={startEditing}>{t("hb.edit")}</button>
        {#if !deleting}<button type="button" class="button quiet danger" disabled={busy} onclick={() => (deleting = true)}>{t("hb.delete")}</button>{/if}
      </div>
      {#if deleting}
        <div class="actions" role="group" aria-label={t("hb.delete_confirm")}>
          <span>{t("hb.delete_confirm")}</span>
          <button type="button" class="button danger" disabled={busy} onclick={remove}>{t("hb.delete_yes")}</button>
          <button type="button" class="button" onclick={() => (deleting = false)}>{t("chat.cancel")}</button>
        </div>
      {/if}
    {/if}
  {/if}
  {#if notice}<p class="muted" role="status">{notice}</p>{/if}
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
</div>

<style>
  .heartbeat {
    position: relative;
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding-top: var(--space-2);
    border-top: 1px solid var(--color-border);
  }

  h3,
  p {
    margin: 0;
  }

  h3 {
    font-size: var(--text-md);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    overflow-wrap: anywhere;
  }

  .problem {
    color: var(--color-danger);
  }

  .line,
  .actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .tag {
    padding: 0 var(--space-2);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
    font-size: var(--text-xs);
    font-weight: 600;
  }

  .checklist {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    font-size: var(--text-sm);
  }

  .form {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  label {
    font-weight: 600;
    font-size: var(--text-sm);
  }

  input[type="number"],
  textarea {
    max-width: 28rem;
    min-height: var(--target);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    color: var(--color-text);
    font: inherit;
  }

  textarea {
    width: 100%;
    max-width: 100%;
    resize: vertical;
  }

  details {
    font-size: var(--text-sm);
  }

  summary {
    min-height: var(--target);
    display: inline-flex;
    align-items: center;
    color: var(--color-accent-text);
    cursor: pointer;
  }

  .history {
    margin: 0;
    padding-left: var(--space-5);
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
  }

  .danger {
    background: var(--color-danger-soft);
    color: var(--color-danger);
  }
</style>
