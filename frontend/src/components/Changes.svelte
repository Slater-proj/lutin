<script lang="ts">
  // The changes of a request of a conversation (docs/modernization/PARITY.md, item 1; ADR 0030): the files it created, modified or deleted, each
  // with its differences, and the way back, for one file or for all of them (a second click). The last requests stay undoable: a chooser shows
  // an older one. The commands a request ran are named, never undone. A file changed since is left alone unless the person forces that one
  // (a second click). Read again when `tick` moves (the end of a turn).
  import { api, ApiError } from "../lib/api";
  import { isLatest, turnTime, type Turn } from "../lib/changes";
  import Diff from "./Diff.svelte";
  import { language, t } from "../lib/messages";

  let { conversation, tick, onundone }: { conversation: string; tick: number; onundone: () => void } = $props();

  type Change = { path: string; state: "created" | "modified" | "deleted"; binary: boolean; diff: string; added: number; removed: number; changed_since: boolean; too_big: boolean };
  type Changes = { undoable: boolean; turn: string | null; commands: string[]; turns: Turn[]; files: Change[] };
  let changes = $state<Changes | null>(null);
  let chosen = $state<string | null>(null);
  let open = $state(false);
  let asking = $state(false);
  let forcing = $state("");
  let busy = $state(false);
  let problem = $state("");
  let notice = $state("");
  const latest = $derived(isLatest(changes?.turns ?? [], changes?.turn ?? null));

  let sequence = 0;
  async function load(id: string, turn: string | null): Promise<void> {
    // Only the latest read counts: an older answer arriving late must not overwrite a newer one.
    const mine = ++sequence;
    const query = turn ? `?turn=${encodeURIComponent(turn)}` : "";
    const answer = await api<Changes>("GET", `/conversations/${encodeURIComponent(id)}/changes${query}`).catch(() => null);
    if (mine === sequence) changes = answer;
  }

  let seenTick = -1;
  $effect(() => {
    if (tick !== seenTick) {
      seenTick = tick;
      notice = ""; // a new turn: what was said of the last undo is over
      chosen = null; // and the last request is the one to show
    }
    void load(conversation, chosen);
  });

  function choose(turn: string): void {
    asking = false;
    forcing = "";
    problem = "";
    chosen = turn === changes?.turns[0]?.id ? null : turn;
  }

  async function undo(path?: string, force = false): Promise<void> {
    if (busy) return;
    busy = true;
    problem = "";
    const body: Record<string, unknown> = {};
    if (path) body.path = path;
    if (force) body.force = true;
    if (changes?.turn && !latest) body.turn = changes.turn;
    try {
      const done = await api<Changes & { restored: string[]; skipped: string[]; not_undone: string[] }>(
        "POST",
        `/conversations/${encodeURIComponent(conversation)}/changes/undo`,
        body,
      );
      chosen = null;
      changes = done;
      asking = false;
      forcing = "";
      notice = done.skipped.length ? t("changes.partly", done.restored.length, done.skipped.join(", ")) : t("changes.undone", done.restored.length);
      if (done.not_undone.length) notice += " " + t("changes.not_undone", done.not_undone.join(" ; "));
      onundone();
    } catch (cause) {
      problem = cause instanceof ApiError && cause.message ? cause.message : t("error.generic", String(cause));
    }
    busy = false;
  }

  function label(turn: Turn, index: number): string {
    const time = turnTime(turn.at, new Date(), language());
    return t(index === 0 ? "changes.turn_last" : "changes.turn_older", time, turn.files);
  }
</script>

{#if changes?.undoable || notice}
  <div class="changes" role="region" aria-label={t("changes.title")}>
    {#if changes?.undoable}
      <div class="line">
        <span>{latest ? t("changes.summary", changes.files.length) : t("changes.summary_older", changes.files.length)}</span>
        {#if changes.turns.length > 1}
          <label class="chooser">
            <span class="visually-hidden">{t("changes.choose")}</span>
            <select value={changes.turn ?? ""} disabled={busy} onchange={(event) => choose(event.currentTarget.value)}>
              {#each changes.turns as turn, index (turn.id)}
                <option value={turn.id}>{label(turn, index)}</option>
              {/each}
            </select>
          </label>
        {/if}
        <button type="button" class="link" aria-expanded={open} onclick={() => (open = !open)}>{open ? t("changes.hide") : t("changes.show")}</button>
        {#if asking}
          <span class="confirm">
            <span>{t("changes.confirm")}</span>
            <button type="button" class="button danger" disabled={busy} onclick={() => undo()}>{t("changes.undo_all")}</button>
            <button type="button" class="button" onclick={() => (asking = false)}>{t("chat.cancel")}</button>
          </span>
        {:else}
          <button type="button" class="button quiet" disabled={busy} onclick={() => (asking = true)}>{t("changes.undo_all")}</button>
        {/if}
      </div>
      {#if changes.commands.length}
        <p class="muted">{t("changes.commands", changes.commands.join(" ; "))}</p>
      {/if}
    {/if}
    {#if notice}<p class="notice" role="status">{notice}</p>{/if}
    {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
    {#if open && changes?.undoable}
      <ul class="files">
        {#each changes.files as file (file.path)}
          <li>
            <div class="line">
              <strong class="path">{file.path}</strong>
              <span class={"state " + file.state}>{t(("changes.state." + file.state) as "changes.state.created")}</span>
              {#if !file.binary && !file.too_big}<span class="counts"><span class="plus">+{file.added}</span> <span class="minus">−{file.removed}</span></span>{/if}
              {#if file.too_big}
                <span class="warn">{t("changes.too_big")}</span>
              {:else if file.changed_since}
                <span class="warn">{t("changes.changed_since")}</span>
                {#if forcing === file.path}
                  <span class="confirm">
                    <span>{t("changes.force_confirm")}</span>
                    <button type="button" class="button danger" disabled={busy} onclick={() => undo(file.path, true)}>{t("changes.force")}<span class="visually-hidden"> {file.path}</span></button>
                    <button type="button" class="button" onclick={() => (forcing = "")}>{t("chat.cancel")}</button>
                  </span>
                {:else}
                  <button type="button" class="button quiet" disabled={busy} onclick={() => (forcing = file.path)}>{t("changes.force")}<span class="visually-hidden"> {file.path}</span></button>
                {/if}
              {:else}
                <button type="button" class="button quiet" disabled={busy} onclick={() => undo(file.path)}>{t("changes.undo_one")}<span class="visually-hidden"> {file.path}</span></button>
              {/if}
            </div>
            {#if file.too_big}{:else if file.binary}<p class="muted">{t("changes.binary")}</p>{:else if file.diff}<pre><Diff text={file.diff} /></pre>{/if}
          </li>
        {/each}
      </ul>
    {/if}
  </div>
{/if}

<style>
  .changes {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-surface);
    font-size: var(--text-sm);
  }

  .line,
  .confirm {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .files {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    max-height: 40vh;
    position: relative; /* the positioned texts inside (hidden for the eyes) scroll with it, never lengthen an outer area */
    overflow: auto;
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .path {
    font-family: var(--font-mono);
    overflow-wrap: anywhere;
  }

  .state,
  .warn {
    padding: 0 var(--space-2);
    border-radius: var(--radius-pill);
    font-size: var(--text-xs);
    font-weight: 600;
    background: var(--color-surface-raised);
  }

  .warn {
    background: var(--color-warning-soft);
  }

  .plus {
    color: var(--color-accent-text);
  }

  .minus {
    color: var(--color-danger);
  }

  pre {
    margin: var(--space-1) 0 0;
    padding: var(--space-2);
    position: relative; /* the positioned texts inside (hidden for the eyes) scroll with it, never lengthen an outer area */
    overflow: auto;
    border-radius: var(--radius-sm);
    background: var(--color-bg);
    font-size: var(--text-xs);
  }

  .notice {
    margin: 0;
    color: var(--color-accent-text);
  }

  .muted {
    margin: 0;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .problem {
    margin: 0;
    color: var(--color-danger);
  }

  .chooser select {
    min-height: var(--target);
    max-width: 100%;
    font: inherit;
  }

  .link {
    padding: 0;
    border: 0;
    background: none;
    color: var(--color-accent-text);
    text-decoration: underline;
    cursor: pointer;
    font: inherit;
    min-height: var(--target);
  }
</style>
