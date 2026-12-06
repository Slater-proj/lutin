<script lang="ts">
  // The replay of a conversation (V2 UI-006, OBS-002): GET /conversations/{id}/replay rebuilds from the stored events what happened, turn by turn and
  // step by step. Read-only: nothing runs again. The conversation is chosen here or comes from the address (#/settings/diagnostics/<id>), which the
  // panel « This conversation » of the Chat links to. At the metadata trace level the steps say lengths and counts, never the text.
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { duration, replayLink, replayTarget, textOr, type Replay } from "../lib/diagnostics";
  import { language, t } from "../lib/messages";
  import type { ConversationSummary } from "../lib/types";

  const lang = language();
  let chosen = $state(replayTarget(location.hash) ?? "");
  let conversations = $state<ConversationSummary[]>([]);
  let replay = $state<Replay | null>(null);
  let loading = $state(false);
  let problem = $state("");

  async function load(): Promise<void> {
    replay = null;
    problem = "";
    if (!chosen) return;
    loading = true;
    try {
      replay = await api<Replay>("GET", `/conversations/${encodeURIComponent(chosen)}/replay`);
    } catch (cause) {
      problem = cause instanceof ApiError ? cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code)) : t("error.generic", String(cause));
    }
    loading = false;
  }

  function choose(id: string): void {
    if (id) history.replaceState(null, "", replayLink(id));
    chosen = id;
    void load();
  }

  onMount(() => {
    const onHash = (): void => {
      const target = replayTarget(location.hash);
      if (target && target !== chosen) {
        chosen = target;
        void load();
      }
    };
    addEventListener("hashchange", onHash);
    api<{ conversations: ConversationSummary[] }>("GET", "/conversations").then((answer) => (conversations = answer.conversations), () => undefined);
    void load();
    return () => removeEventListener("hashchange", onHash);
  });
</script>

<section class="replay" aria-labelledby="replay-title">
  <h2 id="replay-title">{t("diag.replay_title")}</h2>
  <p class="muted">{t("diag.replay_intro")}</p>
  <div class="line">
    <label for="replay-conversation">{t("diag.replay_choose")}</label>
    <select id="replay-conversation" value={chosen} onchange={(event) => choose(event.currentTarget.value)}>
      <option value="">{t("diag.replay_none_chosen")}</option>
      {#if chosen && !conversations.some((item) => item.id === chosen)}<option value={chosen}>{chosen}</option>{/if}
      {#each conversations as item (item.id)}<option value={item.id}>{item.title || t("chat.untitled")}</option>{/each}
    </select>
  </div>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if loading}<p class="muted" role="status">{t("diag.loading")}</p>{/if}

  {#if replay}
    {#if !replay.stored}
      <p class="muted">{replay.notice}</p>
    {:else if replay.turns.length === 0}
      <p class="muted">{t("diag.replay_empty")}</p>
    {:else}
      <p class="muted">{t("diag.replay_level", replay.level)}</p>
      <ol class="turns">
        {#each replay.turns as turn, index (turn.turn)}
          <li>
            <details open={index === replay.turns.length - 1}>
              <summary>
                {t("diag.replay_turn", turn.turn)} · {textOr("diag.turn.", turn.outcome)}{#if turn.duration !== null} · {duration(turn.duration, lang)}{/if} · {t("diag.replay_steps", turn.steps.length)}
              </summary>
              {#if turn.failure}<p class="warn">{t("diag.replay_failure", turn.failure.category)}{#if turn.failure.person} {turn.failure.person}{/if}</p>{/if}
              {#if turn.never_completed.length}<p class="warn">{t("diag.replay_never", turn.never_completed.length)}</p>{/if}
              <ol class="steps">
                {#each turn.steps as step (step.seq)}
                  <li><span class="seq">{step.seq}</span> {step.summary}</li>
                {/each}
              </ol>
            </details>
          </li>
        {/each}
      </ol>
    {/if}
  {/if}
</section>

<style>
  .replay {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  h2,
  p {
    margin: 0;
  }

  h2 {
    font-size: var(--text-lg);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .problem {
    color: var(--color-danger);
  }

  .warn {
    padding: var(--space-1) var(--space-2);
    border-radius: var(--radius-md);
    background: var(--color-warning-soft);
    font-size: var(--text-sm);
  }

  .line {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  select {
    max-width: 100%;
    min-height: var(--target);
    padding: var(--space-1) var(--space-2);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    color: var(--color-text);
    font: inherit;
  }

  .turns,
  .steps {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .steps {
    gap: var(--space-1);
    margin-top: var(--space-2);
    font-size: var(--text-sm);
  }

  .seq {
    display: inline-block;
    min-width: 3ch;
    color: var(--color-text-muted);
    font-family: var(--font-mono);
    text-align: right;
  }

  summary {
    cursor: pointer;
  }
</style>
