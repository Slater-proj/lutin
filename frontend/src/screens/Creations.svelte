<script lang="ts">
  // The library (#/creations, #/creations/<id>): everything the conversations made, found by its title or its words (ADR 0062). One opens here, in the
  // same panel as beside a conversation, and leads back to the conversation it was born in.
  import { onMount } from "svelte";
  import CreationPanel from "../components/CreationPanel.svelte";
  import Icon from "../components/Icon.svelte";
  import Screen from "../components/Screen.svelte";
  import { api } from "../lib/api";
  import { KIND_ICON, type CreationEntry, type CreationKind } from "../lib/creations";
  import { formatMoment } from "../lib/format";
  import { language, t } from "../lib/messages";
  import { explainError } from "../lib/session_rights";

  type Listed = CreationEntry & { start: string; conversation_title: string };
  const KINDS: CreationKind[] = ["document", "page", "diagram", "code"];
  let all = $state<Listed[] | null>(null);
  let words = $state("");
  let kind = $state<CreationKind | "">("");
  let problem = $state("");
  let open = $state("");
  let asked = 0;

  const shown = $derived((all ?? []).filter((one) => !kind || one.kind === kind));
  const present = $derived(KINDS.filter((one) => all?.some((entry) => entry.kind === one)));

  async function load(): Promise<void> {
    const mine = ++asked;
    try {
      const { creations } = await api<{ creations: Listed[] }>("GET", "/creations" + (words.trim() ? "?q=" + encodeURIComponent(words.trim()) : ""));
      if (mine === asked) [all, problem] = [creations, ""];
    } catch (cause) {
      if (mine === asked) problem = explainError(cause);
    }
  }

  let timer: ReturnType<typeof setTimeout> | undefined;
  function search(): void {
    clearTimeout(timer);
    timer = setTimeout(() => void load(), 200);
  }

  const place = (): void => {
    const [area, id = ""] = location.hash.replace(/^#\/?/, "").split("/");
    if (area === "creations") open = /^[0-9a-f]{8}$/.test(id) ? id : "";
  };

  onMount(() => {
    place();
    void load();
    addEventListener("hashchange", place);
    return () => {
      clearTimeout(timer);
      removeEventListener("hashchange", place);
    };
  });

  function close(): void {
    location.hash = "#/creations";
    void load();
  }
</script>

<Screen name="creations" title={t("nav.creations")} intro={t("creations.intro")}>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if all && !all.length && !words.trim()}
    <div class="empty">
      <span class="mark"><Icon name="write" size={32} /></span>
      <p>{t("creations.empty")}</p>
      <a class="button primary" href="#/chat">{t("creations.start")}</a>
    </div>
  {:else if all}
    <div class="tools">
      <label class="search"><Icon name="search" size={18} /><span class="visually-hidden">{t("creations.search")}</span><input type="search" bind:value={words} oninput={search} placeholder={t("creations.search")} /></label>
      {#if present.length > 1}
        <div class="kinds" role="group" aria-label={t("nav.creations")}>
          <button type="button" aria-pressed={kind === ""} onclick={() => (kind = "")}>{t("creations.all")}</button>
          {#each present as one (one)}<button type="button" aria-pressed={kind === one} onclick={() => (kind = one)}><Icon name={KIND_ICON[one]} size={16} />{t(`creation.kind_${one}`)}</button>{/each}
        </div>
      {/if}
    </div>
    <p class="visually-hidden" role="status">{t("creations.count", shown.length)}</p>
    {#if shown.length}
      <ul class="cards">
        {#each shown as one (one.id)}
          <li class="card" class:current={open === one.id}>
            <a href={"#/creations/" + one.id}>
              <span class="top"><span class="mark"><Icon name={KIND_ICON[one.kind]} size={18} /></span><span class="title">{one.title}</span></span>
              <span class="start" class:mono={one.kind !== "document"} aria-hidden="true">{one.start}</span>
              <span class="about">{t(`creation.kind_${one.kind}`)} · {t("creation.version", one.version)} · {formatMoment(one.updated, language())}</span>
            </a>
            <a class="from" href={"#/chat/" + one.conversation} title={t("creations.open_conversation")}><Icon name="chat" size={14} /><span>{one.conversation_title || t("creations.open_conversation")}</span></a>
          </li>
        {/each}
      </ul>
    {:else}<p class="muted">{t("creations.none")}</p>{/if}
  {/if}
</Screen>
{#if open}{#key open}<CreationPanel id={open} onclose={close} ongone={close} />{/key}{/if}

<style>
  .tools {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-3);
  }

  .search {
    display: flex;
    flex: 1 1 18rem;
    align-items: center;
    gap: var(--space-2);
    max-width: 30rem;
    padding: 0 var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
    background: var(--color-surface);
    color: var(--color-text-muted);
  }

  .search:focus-within {
    outline: 2px solid var(--color-focus);
    outline-offset: 1px;
  }

  .search input {
    flex: 1;
    min-width: 0;
    min-height: var(--target);
    border: 0;
    outline: none;
    background: none;
    color: var(--color-text);
    font: inherit;
  }

  .kinds {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  .kinds button {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    min-height: 2.25rem;
    padding: 0 var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-pill);
    background: var(--color-surface);
    color: var(--color-text);
    font: inherit;
    font-size: var(--text-sm);
    cursor: pointer;
  }

  .kinds button[aria-pressed="true"] {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
  }

  .cards {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 17rem), 1fr));
    gap: var(--space-4);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .card {
    display: flex;
    flex-direction: column;
    min-width: 0;
    overflow: hidden;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    transition: border-color var(--motion-fast) var(--ease-standard);
  }

  .card:hover,
  .card.current {
    border-color: var(--color-accent);
    box-shadow: var(--shadow-2);
  }

  .card a {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3) var(--space-4);
    color: var(--color-text);
    text-decoration: none;
  }

  .top {
    display: flex;
    align-items: center;
    gap: var(--space-2);
  }

  .mark {
    display: inline-flex;
    flex: none;
    color: var(--color-accent-text);
  }

  .title,
  .card .from span {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .title {
    font-weight: var(--weight-strong);
  }

  /* The first lines, small, fading out: enough to recognise it. */
  .start {
    height: 6.5rem;
    overflow: hidden;
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    line-height: 1.5;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    mask-image: linear-gradient(black 55%, transparent);
  }

  .start.mono {
    font-family: var(--font-mono);
  }

  .about {
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  .card .from {
    flex-direction: row;
    align-items: center;
    min-height: var(--target);
    padding: 0 var(--space-4);
    border-top: 1px solid var(--color-border);
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  .card .from:hover {
    background: var(--color-surface-raised);
    color: var(--color-text);
  }

  .empty {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--space-4);
    max-width: 30rem;
    margin: var(--space-6) auto;
    text-align: center;
  }

  .muted {
    color: var(--color-text-muted);
  }

  .problem {
    color: var(--color-danger);
  }
</style>
