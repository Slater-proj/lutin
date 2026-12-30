<script lang="ts">
  // Every conversation of a project: found by its title, opened with a press, and changed from its « … » menu, which is the one of the Chat.
  import { onMount } from "svelte";
  import { api } from "../lib/api";
  import { groupsOf, whenOf } from "../lib/conversation_groups";
  import { changeConversation, conversationLines, exportConversation, titled } from "../lib/conversation_menu";
  import { placeAt, placeBeside, type MenuPlace } from "../lib/menu_place";
  import { colon, language, t } from "../lib/messages";
  import { explainError } from "../lib/session_rights";
  import type { ConversationSummary, Status } from "../lib/types";
  import Ask from "./Ask.svelte";
  import DeleteConversation from "./DeleteConversation.svelte";
  import Icon from "./Icon.svelte";
  import MenuAt from "./MenuAt.svelte";

  let { project, current, onuse }: {
    project: string;
    /** This project is the one in use: a new conversation starts in it. */
    current: boolean;
    onuse: () => void;
  } = $props();

  let listed = $state<ConversationSummary[] | null>(null);
  let words = $state("");
  let problem = $state("");
  let readOnly = $state(true); // until the rights are known
  let answering = $state<string[]>([]);
  let menu = $state<{ entry: ConversationSummary; place: MenuPlace } | null>(null);
  let renaming = $state<ConversationSummary | null>(null);
  let deleting = $state<ConversationSummary | null>(null);
  const shown = $derived(titled(listed ?? [], words));
  const groups = $derived(groupsOf(shown, new Date()));
  const named = (entry: ConversationSummary): string => entry.title || t("chat.untitled");

  let sequence = 0;
  async function load(): Promise<void> {
    const mine = ++sequence;
    try {
      const [read, status] = await Promise.all([api<{ conversations: ConversationSummary[] }>("GET", "/conversations?project=" + encodeURIComponent(project)), api<Status>("GET", "/status")]);
      if (mine !== sequence) return;
      listed = read.conversations;
      readOnly = !!status.access.read_only;
      answering = status.active_turns;
    } catch (cause) {
      if (mine === sequence) problem = explainError(cause);
    }
  }

  async function act(action: () => Promise<unknown>): Promise<void> {
    problem = "";
    try {
      await action();
    } catch (cause) {
      problem = explainError(cause);
    }
    await load();
  }

  function linesOf(entry: ConversationSummary) {
    const open = (): void => void (location.hash = "#/chat/" + entry.id);
    const exportAs = (format: "md" | "html"): void => void act(() => exportConversation(entry.id, format));
    if (readOnly) return conversationLines(entry.pinned, false, { open, exportAs });
    return conversationLines(entry.pinned, answering.includes(entry.id), {
      open,
      exportAs,
      rename: () => (renaming = entry),
      pin: () => void act(() => changeConversation(entry.id, { pinned: !entry.pinned })),
      remove: () => (deleting = entry),
    });
  }

  function remove(entry: ConversationSummary, trash: string[]): void {
    deleting = null;
    const address = `/conversations/${encodeURIComponent(entry.id)}`;
    void act(() => (trash.length ? api("POST", address + "/delete", { trash_files: trash }) : api("DELETE", address)));
  }

  onMount(() => void load());
</script>

<section class="conversations" aria-labelledby="pconversations-title">
  <h3 id="pconversations-title" class="visually-hidden">{t("ptab.conversations")}</h3>
  <div class="tools">
    <label class="find"><Icon name="search" size={16} /><span class="visually-hidden">{t("pconv.search")}</span><input type="search" placeholder={t("pconv.search")} autocomplete="off" bind:value={words} /></label>
    {#if !readOnly}
      {#if current}<a class="button primary" href="#/chat"><Icon name="plus" size={16} />{t("chat.new")}</a>
      {:else}<button type="button" class="button quiet" title={t("pconv.use_help")} onclick={onuse}>{t("projects.use")}</button>{/if}
    {/if}
  </div>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if listed === null}
    {#if !problem}<p class="muted" role="status">{t("projects.reading")}</p>{/if}
  {:else if !shown.length}
    <p class="muted">{words.trim() ? t("chat.search_none") : t("poverview.no_conversation")}</p>
  {:else}
    {#each groups as group (group.period)}
      <h4 id={"pperiod-" + group.period}>{t(("list.period_" + group.period) as "list.period_today")}</h4>
      <ul aria-labelledby={"pperiod-" + group.period}>
        {#each group.entries as entry (entry.id)}
          <li oncontextmenu={(event) => { event.preventDefault(); menu = { entry, place: placeAt(event, (event.currentTarget as HTMLElement).querySelector<HTMLElement>(".more")) }; }}>
            <Icon name={entry.pinned ? "pin" : "chat"} size={18} />
            <a href={"#/chat/" + entry.id}><span class="title">{named(entry)}</span><span class="about">{whenOf(entry, language(), new Date())}{#if answering.includes(entry.id)}{" · "}{t("chat.mark.working")}{/if}</span></a>
            <button type="button" class="more" aria-haspopup="menu" onclick={(event) => (menu = { entry, place: placeBeside(event.currentTarget) })}><Icon name="more" size={18} /><span class="visually-hidden">{colon(t("list.actions"), named(entry))}</span></button>
          </li>
        {/each}
      </ul>
    {/each}
  {/if}
</section>

{#if menu}{@const now = menu}{#key now}<MenuAt place={now.place} label={named(now.entry)} lines={linesOf(now.entry)} onclose={() => { if (menu === now) menu = null; }} />{/key}{/if}
{#if renaming}
  {@const entry = renaming}
  <Ask title={t("list.ask_rename")} field={t("chat.title")} value={entry.title} ok={t("list.ok_rename")} onok={(title) => { if (title !== entry.title) void act(() => changeConversation(entry.id, { title })); renaming = null; }} oncancel={() => (renaming = null)} />
{/if}
{#if deleting}
  {@const entry = deleting}
  <DeleteConversation {entry} onconfirm={(trash) => remove(entry, trash)} oncancel={() => (deleting = null)} />
{/if}

<style>
  .conversations {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .tools {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  .tools .button {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
  }

  .find {
    display: flex;
    flex: 1 1 14rem;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target);
    padding: 0 var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    color: var(--color-text-muted);
  }

  .find:focus-within {
    outline: 2px solid var(--color-focus);
    outline-offset: 1px;
  }

  .find input {
    flex: 1;
    min-width: 0;
    min-height: 0;
    padding: 0;
    border: 0;
    outline: none;
    background: transparent;
    color: var(--color-text);
    font: inherit;
  }

  h4 {
    margin: var(--space-2) 0 0;
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    font-weight: var(--weight-strong);
    letter-spacing: 0.04em;
    text-transform: uppercase;
  }

  ul {
    display: flex;
    flex-direction: column;
    gap: 2px;
    margin: 0;
    padding: 0;
    list-style: none;
  }

  li {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    padding-left: var(--space-2);
    border-radius: var(--radius-md);
  }

  li:hover,
  li:focus-within {
    background: var(--color-surface-raised);
  }

  li > :global(svg) {
    flex: none;
    color: var(--color-conversation);
  }

  li a {
    display: flex;
    flex: 1;
    flex-direction: column;
    justify-content: center;
    min-width: 0;
    min-height: var(--target);
    padding: var(--space-1) 0;
    color: var(--color-text);
    text-decoration: none;
  }

  .title {
    overflow: hidden;
    font-weight: var(--weight-strong);
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  li a:hover .title {
    color: var(--color-accent-text);
    text-decoration: underline;
  }

  .about,
  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  .muted {
    margin: 0;
    font-size: var(--text-sm);
  }

  .more {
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

  .more:hover {
    background: var(--color-surface);
    color: var(--color-text);
  }

  .problem {
    margin: 0;
    color: var(--color-danger);
  }
</style>
