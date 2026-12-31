<script lang="ts">
  // The two notes the model always has in front of it: the context (who you are, what you work on) and the memory (what to remember). Plain text, kept when you press the button.
  // Writing them needs the configurator right (this machine or its declared administrator): see RightsNote.
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { t } from "../lib/messages";
  import { may } from "../lib/rights.svelte";
  import RightsNote from "./RightsNote.svelte";

  type Notes = { context: string; memory: string };

  let notes = $state<Notes | null>(null);
  let context = $state("");
  let memory = $state("");
  let problem = $state("");
  let done = $state("");
  let busy = $state(false);
  let there = $state<Notes | null>(null); // the notes as they are now, when the same text was changed elsewhere: the person chooses

  function explain(cause: unknown): string {
    if (cause instanceof ApiError) {
      if (cause.code === "configurator") return t("memory.only_here");
      return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
    }
    return t("error.generic", String(cause));
  }

  async function act(action: () => Promise<void>): Promise<void> {
    if (busy) return;
    busy = true;
    try {
      problem = "";
      done = "";
      there = null;
      await action();
    } catch (cause) {
      problem = explain(cause);
      if (cause instanceof ApiError && cause.code === "stale") there = await api<Notes>("GET", "/memory").catch(() => null);
    }
    busy = false;
  }

  function show(answer: Notes): void {
    notes = answer;
    context = answer.context;
    memory = answer.memory;
  }

  const load = (): Promise<void> => act(async () => show(await api<Notes>("GET", "/memory")));

  const save = (event: SubmitEvent): Promise<void> => {
    event.preventDefault();
    return act(async () => {
      if (!notes) return;
      // only what changed, with the notes as they were read: a note added since (memory centre, another tab) is never overwritten
      const changed: Partial<Notes> = {};
      if (context !== notes.context) changed.context = context;
      if (memory !== notes.memory) changed.memory = memory;
      show(await api<Notes>("PATCH", "/memory", { ...changed, base: { context: notes.context, memory: notes.memory } }));
      done = t("memory.saved");
    });
  };

  /** The person's text over what is there now, which they have read. */
  const keepMine = (event: SubmitEvent | MouseEvent): Promise<void> => {
    if (notes && there) {
      // the note the person left alone stays as it is there
      if (context === notes.context) context = there.context;
      if (memory === notes.memory) memory = there.memory;
      notes = there;
    }
    return save(event as SubmitEvent);
  };

  onMount(() => {
    void load();
  });
</script>

<section class="memory" aria-labelledby="memory-title">
  <h2 id="memory-title">{t("memory.title")}</h2>
  <p class="muted">{t("memory.intro")}</p>
  <RightsNote />
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if there && notes}
    <div class="other">
      {#each [["context", context], ["memory", memory]] as const as [key, mine] (key)}
        {#if there[key] !== notes[key] && mine !== notes[key]}<p>{t("memory.now_says", t(key === "context" ? "memory.context" : "memory.memory"))}</p><pre>{there[key]}</pre>{/if}
      {/each}
      <div class="actions"><button type="button" class="button" onclick={keepMine}>{t("memory.keep_mine")}</button><button type="button" class="button quiet" onclick={load}>{t("memory.reload")}</button></div>
    </div>
  {/if}
  {#if done}<p class="done" role="status">{done}</p>{/if}
  {#if notes}
    <form onsubmit={save}>
      <label for="memory-context">{t("memory.context")}</label>
      <textarea id="memory-context" rows="5" maxlength="60000" bind:value={context} readonly={!may()} aria-describedby="memory-context-help"></textarea>
      <p class="muted" id="memory-context-help">{t("memory.context_help")}</p>
      <label for="memory-notes">{t("memory.memory")}</label>
      <textarea id="memory-notes" rows="5" maxlength="60000" bind:value={memory} readonly={!may()} aria-describedby="memory-notes-help"></textarea>
      <p class="muted" id="memory-notes-help">{t("memory.memory_help")}</p>
      <div class="actions"><button type="submit" class="button primary" disabled={busy || !may() || (context === notes.context && memory === notes.memory)}>{t("memory.save")}</button></div>
    </form>
  {:else if !problem}
    <p class="muted">{t("memory.loading")}</p>
  {/if}
</section>

<style>
  .memory,
  form {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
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

  label {
    font-weight: 600;
  }

  textarea {
    max-width: 40rem;
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    color: var(--color-text);
    font: inherit;
  }

  .other {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    max-width: 40rem;
    padding: var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
  }

  .other pre {
    max-height: 14rem;
    margin: 0;
    overflow: auto;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    font: inherit;
    font-size: var(--text-sm);
  }

  .problem {
    color: var(--color-danger);
    font-size: var(--text-sm);
  }

  .done {
    color: var(--color-accent-text);
    font-size: var(--text-sm);
  }
</style>
