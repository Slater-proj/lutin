<script lang="ts">
  // The list of conversations: the search, those of this machine, then those of the paired machines that grant « lead ».
  import Icon from "./Icon.svelte";
  import { markOf } from "../lib/marks";
  import { t } from "../lib/messages";
  import type { Listed } from "../lib/place";
  import type { ConversationSummary } from "../lib/types";

  type Found = ConversationSummary & { extract: string };
  type Host = { machine: string; name: string; conversations: Listed[] };

  let {
    conversations,
    found,
    searchFailed = false,
    hosts,
    query = $bindable(),
    conversationId,
    where,
    activeNow,
    waitingNow,
    seen,
    busy,
    readOnly,
    onnew,
    ontemporary,
    onclose,
    onsearch,
    onopen,
    onremove,
  }: {
    conversations: ConversationSummary[];
    found: Found[] | null;
    searchFailed?: boolean;
    hosts: Host[];
    query: string;
    conversationId: string | null; // the open conversation
    where: string; // the machine that holds it: "" for this one
    activeNow: string[];
    waitingNow: string[];
    seen: Record<string, string>;
    busy: boolean;
    readOnly: boolean; // a device that only reads cannot start or delete a conversation
    onnew: () => void;
    ontemporary: () => void; // a chat that is not kept
    onclose: () => void;
    onsearch: () => void;
    onopen: (id: string, machine?: string) => void;
    onremove: (entry: { id: string; title: string }, machine?: string) => void;
  } = $props();
</script>

<aside class="list" aria-label={t("chat.conversations")}>
  <div class="list-head">
    {#if !readOnly}
      <button type="button" class="new" onclick={onnew}><Icon name="plus" size={18} /><span>{t("chat.new")}</span></button>
      <button type="button" class="icon temporary" onclick={ontemporary} title={t("temporary.help")}><Icon name="private" size={18} /><span class="visually-hidden">{t("temporary.new")}</span></button>
    {/if}
    <button type="button" class="icon close" onclick={onclose}><Icon name="close" /><span class="visually-hidden">{t("chat.hide_list")}</span></button>
  </div>
  <label class="visually-hidden" for="conversation-search">{t("chat.search")}</label>
  <input id="conversation-search" class="search" type="search" placeholder={t("chat.search_short")} autocomplete="off" bind:value={query} oninput={onsearch} />
  {#if query.trim()}
    {#if searchFailed}<p class="empty" role="alert">{t("chat.search_failed")}</p>{/if}
    {#if found && found.length === 0}<p class="empty">{t("chat.search_none")}</p>{/if}
    {#if found && found.length}
      <ul class="found" aria-label={t("chat.search_results")}>
        {#each found as entry (entry.id)}
          <li>
            <button type="button" class="entry" onclick={() => onopen(entry.id)}>
              <span class="title" title={entry.title || undefined}>{entry.title || t("chat.untitled")}</span>
              {#if entry.extract}<span class="extract">{entry.extract}</span>{/if}
            </button>
          </li>
        {/each}
      </ul>
    {/if}
  {:else if conversations.length === 0}
    <p class="empty">{t("chat.empty_list")}</p>
  {:else}
    <ul>
      {#each conversations as entry (entry.id)}
        {@const mark = markOf(entry.id, entry.updated_at, activeNow, waitingNow, seen, where === "" ? conversationId : null)}
        <li>
          <button type="button" class="entry" aria-current={conversationId === entry.id && where === "" ? "true" : undefined} onclick={() => onopen(entry.id)}>
            <span class="title" title={entry.title || undefined}>{entry.title || t("chat.untitled")}</span>
            {#if mark}<span class={"mark " + mark}>{t(("chat.mark." + mark) as "chat.mark.working")}</span>{/if}
            {#if entry.pinned}<span class="tag"><Icon name="pin" size={14} /><span class="visually-hidden">{t("chat.pinned")}</span></span>{/if}
          </button>
          {#if !readOnly}<button type="button" class="icon remove" onclick={() => onremove(entry)} disabled={busy && conversationId === entry.id && where === ""}>
            <Icon name="trash" size={16} /><span class="visually-hidden">{t("chat.delete")} : {entry.title || t("chat.untitled")}</span>
          </button>{/if}
        </li>
      {/each}
    </ul>
  {/if}
  {#each hosts as host (host.machine)}
    <p class="host" id={"host-" + host.machine}><Icon name="models" size={16} /><span>{host.name}</span></p>
    <ul class="remote" aria-labelledby={"host-" + host.machine}>
      {#each host.conversations as entry (entry.id)}
        <li>
          <button type="button" class="entry" aria-current={conversationId === entry.id && where === host.machine ? "true" : undefined} onclick={() => onopen(entry.id, host.machine)}>
            <span class="title" title={entry.title || undefined}>{entry.title || t("chat.untitled")}</span>
          </button>
          {#if !readOnly}<button type="button" class="icon remove" onclick={() => onremove(entry, host.machine)} disabled={busy && conversationId === entry.id && where === host.machine}>
            <Icon name="trash" size={16} /><span class="visually-hidden">{t("chat.delete")} : {entry.title || t("chat.untitled")}</span>
          </button>{/if}
        </li>
      {/each}
    </ul>
  {/each}
</aside>

<style>
  .list {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    min-height: 0;
    padding: var(--space-3);
    position: relative; /* the texts hidden for the eyes inside are placed here and scroll with it, never by <main> (which would scroll too) */
    overflow-y: auto;
    border-right: 1px solid var(--color-border);
    scrollbar-width: thin;
  }

  .list-head {
    display: flex;
    gap: var(--space-2);
  }

  .new {
    display: flex;
    flex: 1;
    align-items: center;
    justify-content: center;
    gap: var(--space-2);
    min-height: var(--target);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-surface);
    font-size: var(--text-sm);
    font-weight: 600;
    white-space: nowrap;
    cursor: pointer;
  }

  .new:hover {
    border-color: var(--color-accent);
    color: var(--color-accent-text);
  }

  .icon {
    display: inline-flex;
    flex: none;
    align-items: center;
    justify-content: center;
    width: var(--target);
    height: var(--target);
    border: 0;
    border-radius: var(--radius-md);
    background: transparent;
    color: var(--color-text-muted);
    cursor: pointer;
  }

  .icon:hover:not(:disabled) {
    background: var(--color-surface-raised);
    color: var(--color-text);
  }

  .icon:disabled {
    cursor: not-allowed;
    opacity: 0.4;
  }

  .close {
    display: none;
  }

  .list ul {
    display: flex;
    flex-direction: column;
    gap: 2px;
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .list li {
    display: flex;
    align-items: center;
    border-radius: var(--radius-md);
  }

  .list li:hover,
  .list li:focus-within {
    background: var(--color-surface-raised);
  }

  .list li:has(.entry[aria-current="true"]) {
    background: var(--color-accent-soft);
  }

  .entry {
    display: flex;
    flex: 1;
    align-items: center;
    gap: var(--space-2);
    min-width: 0;
    min-height: var(--target);
    padding: 0 var(--space-3);
    border: 0;
    border-radius: var(--radius-md);
    background: transparent;
    text-align: left;
    cursor: pointer;
  }

  .entry[aria-current="true"] {
    color: var(--color-accent-text);
    font-weight: 650;
  }

  .title {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .tag {
    display: inline-flex;
    flex: none;
    color: var(--color-accent-text);
  }

  .entry .title {
    flex: 1;
  }

  /* With a mouse, the delete button appears when the line is pointed at or reached with the keyboard; on a touch screen it is always there. */
  /* Narrow screens: the list covers the screen when asked (Chat.svelte hides it otherwise); the button to close it shows. */
  @media (max-width: 900px) {
    .close {
      display: inline-flex;
    }
  }

  @media (hover: hover) {
    /* The delete button does not take room from the title: it lies over the end of the line when the line is pointed at, so a title is cut
       only at the real edge of the list (before, the 44 px of the hidden button cut every title about six letters early). */
    .list li {
      position: relative;
    }

    .remove {
      position: absolute;
      right: 0;
      background: inherit;
      opacity: 0;
    }

    .list li:hover .remove,
    .list li:focus-within .remove {
      opacity: 1;
    }
  }

  .remove:hover:not(:disabled) {
    background: transparent;
    color: var(--color-danger);
  }

  .search {
    width: 100%;
    min-height: var(--target);
    margin: var(--space-2) 0;
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    color: var(--color-text);
    font: inherit;
  }

  .found .entry {
    flex-direction: column;
    align-items: flex-start;
  }

  .extract {
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    white-space: normal;
  }

  .mark {
    flex: none;
    padding: 0 var(--space-2);
    border-radius: var(--radius-pill);
    font-size: var(--text-xs);
    font-weight: 600;
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
  }

  .mark.waiting {
    background: var(--color-warning-soft);
    color: var(--color-text);
  }

  .empty {
    padding: var(--space-2);
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  /* The conversations held by another machine, under its name. */
  .host {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    margin: var(--space-4) 0 var(--space-1);
    padding: 0 var(--space-2);
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    font-weight: 600;
  }
</style>
