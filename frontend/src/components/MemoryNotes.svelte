<script lang="ts">
  // The notes of MEMOIRE.md one by one, added or deleted: what Memory shows until the data update M-4 (then MemoryCentre.svelte).
  import { formatMoment } from "../lib/format";
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { language, t } from "../lib/messages";

  type Note = { line: string; date: string | null; text: string };

  let notes = $state<Note[] | null>(null);
  let note = $state("");
  let busy = $state(false);
  let removing = $state(""); // a note removed from the file is gone: asked once more
  let problem = $state("");

  const explain = (cause: unknown): string => (cause instanceof ApiError ? cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code)) : t("error.generic", String(cause)));

  async function act(action: () => Promise<void>): Promise<void> {
    busy = true;
    problem = "";
    try {
      await action();
    } catch (cause) {
      problem = explain(cause);
    }
    busy = false;
  }

  const addNote = (event: SubmitEvent): Promise<void> => {
    event.preventDefault();
    return act(async () => {
      notes = (await api<{ notes: Note[] }>("POST", "/notes", { text: note })).notes;
      note = "";
    });
  };
  const removeNote = (entry: Note): Promise<void> => act(async () => void (notes = (await api<{ notes: Note[] }>("DELETE", "/notes?line=" + encodeURIComponent(entry.line))).notes));

  onMount(() => {
    // not one of the actions that disable the form: a note written before this answer could not be kept. Its own answer is newer than this one.
    void api<{ notes: Note[] }>("GET", "/notes").then((answer) => (notes ??= answer.notes), (cause) => (problem = explain(cause)));
  });
</script>

<section aria-labelledby="notes-title">
  <h2 id="notes-title">{t("notes.title")}</h2>
  <p class="muted">{t("notes.help")}</p>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if notes}
    {#if notes.length === 0}<p class="muted">{t("notes.none")}</p>{/if}
    <ul class="notes">
      {#each notes as entry (entry.line)}
        <li><span>{entry.date ? formatMoment(entry.date, language()) + " · " : ""}{entry.text}</span>
          {#if removing === entry.line}
            <button type="button" class="button danger" disabled={busy} onclick={() => ((removing = ""), removeNote(entry))}>{t("confirm.do_it")}<span class="visually-hidden"> {entry.text}</span></button>
            <button type="button" class="button" onclick={() => (removing = "")}>{t("chat.cancel")}</button>
          {:else}
            <button type="button" class="button quiet danger" disabled={busy} onclick={() => (removing = entry.line)}>{t("devices.remove")}<span class="visually-hidden"> {entry.text}</span></button>
          {/if}</li>
      {/each}
    </ul>
  {/if}
  <form class="row" onsubmit={addNote}>
    <label class="field" for="note-text">{t("notes.add")}</label>
    <input id="note-text" type="text" maxlength="600" bind:value={note} />
    <button type="submit" class="button" disabled={busy || !note.trim()}>{t("notes.keep")}</button>
  </form>
</section>

<style>
  section {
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

  .notes {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .notes li,
  .row {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: center;
  }

  .notes span:first-child,
  .row input {
    flex: 1 1 18rem;
  }

  .problem {
    color: var(--color-danger);
  }
</style>
