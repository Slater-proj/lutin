<script lang="ts">
  // Search of the original messages (V2 UI-002, GET /message-search): the words are looked up in every conversation, no model is called, nothing
  // is summarised. A result is the message as it was stored, with its date, who wrote it and where it is; a date the message does not carry is
  // the conversation's and says so. A search with no words is not sent.
  import { formatMoment } from "../lib/format";
  import { api } from "../lib/api";
  import { language, t, type MessageKey } from "../lib/messages";
  import { explainError } from "../lib/session_rights";
  import { searchQuery, wordOr, type Hit } from "../lib/memory_tools";

  const TYPES = ["user", "assistant", "tool_call", "tool_result"] as const;

  let words = $state("");
  let type = $state("");
  let since = $state("");
  let until = $state("");
  let answer = $state<{ total: number; hits: Hit[] } | null>(null);
  let busy = $state(false);
  let problem = $state("");

  async function search(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    const query = searchQuery({ q: words, type, since, until });
    if (!query || busy) return;
    busy = true;
    problem = "";
    try {
      answer = await api<{ total: number; hits: Hit[] }>("GET", "/message-search" + query);
    } catch (cause) {
      answer = null;
      problem = explainError(cause);
    }
    busy = false;
  }
</script>

<section class="search" aria-labelledby="mtools-search">
  <h2 id="mtools-search">{t("mtools.search.title")}</h2>
  <p class="muted">{t("mtools.search.help")}</p>
  <form class="fields" onsubmit={search}>
    <div class="field"><label for="mtools-words">{t("mtools.s.words")}</label>
      <input id="mtools-words" type="search" bind:value={words} /></div>
    <div class="field"><label for="mtools-type">{t("mtools.s.type")}</label>
      <select id="mtools-type" bind:value={type}>
        <option value="">{t("mtools.s.any")}</option>
        {#each TYPES as name (name)}<option value={name}>{t(("mtools.type." + name) as MessageKey)}</option>{/each}
      </select></div>
    <div class="field"><label for="mtools-since">{t("mtools.s.since")}</label>
      <input id="mtools-since" type="date" bind:value={since} /></div>
    <div class="field"><label for="mtools-until">{t("mtools.s.until")}</label>
      <input id="mtools-until" type="date" bind:value={until} /></div>
    <button type="submit" class="button" disabled={busy || !words.trim()}>{t("mtools.s.go")}</button>
  </form>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  <div role="status">
    {#if answer}
      {#if answer.hits.length === 0}
        <p class="muted">{t("mtools.s.none")}</p>
      {:else}
        <p class="muted">{t("mtools.s.found", answer.total, answer.hits.length)}</p>
      {/if}
    {/if}
  </div>
  {#if answer && answer.hits.length > 0}
    <ul class="hits" aria-label={t("mtools.search.title")}>
      {#each answer.hits as hit, index (index)}
        <li>
          <p class="meta muted">
            {formatMoment(hit.date, language())}{hit.date_source === "message" ? "" : " (" + t("mtools.s.approx") + ")"} · {wordOr("mtools.type.", hit.type)} · {t("mtools.s.position", hit.source.position + 1)}{hit.source.machine ? " · " + t("mtools.s.machine", hit.source.machine) : ""}
          </p>
          <p class="text">{hit.text}</p>
          {#if !hit.source.machine}<a class="button quiet" href={"#/chat/" + hit.source.conversation}>{t("mtools.s.open")}</a>{/if}
        </li>
      {/each}
    </ul>
  {/if}
</section>

<style>
  .search {
    position: relative; /* the positioned texts inside (hidden for the eyes) scroll with it, never lengthen an outer area */
  }

  h2 {
    margin: 0;
    font-size: var(--text-lg);
  }

  p {
    margin: var(--space-2) 0 0;
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .problem {
    color: var(--color-danger);
  }

  .fields {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: end;
    margin-top: var(--space-2);
  }

  .field {
    display: flex;
    flex: 1 1 10rem;
    flex-direction: column;
    gap: var(--space-1);
    min-width: 0;
  }

  .field label {
    font-size: var(--text-sm);
  }

  .hits {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    margin: var(--space-2) 0 0;
    padding: 0;
    list-style: none;
  }

  .text {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }
</style>
