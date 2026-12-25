<script lang="ts">
  // The list of conversations: the search, those of this machine by when they were last active, then those of the paired machines that grant « lead ».
  // What one does with a conversation is in its menu (3.0): a right click, a long press, Shift+F10, or its « … » button. The arrow keys go from one to the next.
  import Ask from "./Ask.svelte";
  import Icon from "./Icon.svelte";
  import type { MenuLine } from "./Menu.svelte";
  import MenuAt from "./MenuAt.svelte";
  import { groupsOf, inScope, keepScope, readScope, whenOf, type Scope } from "../lib/conversation_groups";
  import { markOf } from "../lib/marks";
  import { asksMenu, placeAt, placeBeside, type MenuPlace } from "../lib/menu_place";
  import { foundWords } from "../lib/found_words";
  import { colon, language, t } from "../lib/messages";
  import type { Listed } from "../lib/place";
  import type { ConversationSummary, Projects } from "../lib/types";

  type Found = ConversationSummary & { extract: string };
  type Host = { machine: string; name: string; conversations: Listed[] };

  let {
    conversations,
    listState,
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
    projects,
    onrename,
    onpin,
    onduplicate,
    onmove,
    onexport,
  }: {
    conversations: ConversationSummary[];
    listState: "reading" | "read" | "failed"; // an empty list says so only once it was read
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
    projects: Projects | null; // null before they are read: neither their names nor the choice show
    onrename: (entry: ConversationSummary, title: string) => void;
    onpin: (entry: ConversationSummary) => void;
    onduplicate: (entry: ConversationSummary) => void;
    onmove: (entry: ConversationSummary, project: string) => void;
    onexport: (entry: ConversationSummary, format: "md" | "html") => void;
  } = $props();

  let scope = $state<Scope>(readScope());
  const several = $derived((projects?.projects.length ?? 0) > 1);
  const listed = $derived(inScope(conversations, several ? scope : "all", projects?.current ?? ""));
  let now = $state(new Date());
  $effect(() => {
    void conversations; // read again: what was « today » may be yesterday
    now = new Date();
  });
  const groups = $derived(groupsOf(listed, now));
  const projectName = (id: string | undefined): string => (several && id ? (projects?.projects.find((project) => project.id === id)?.name ?? "") : "");

  type Of = { entry: ConversationSummary; machine: string };
  let menu = $state<(Of & { place: MenuPlace; moving: boolean }) | null>(null);
  let renaming = $state<ConversationSummary | null>(null);

  const named = (entry: { title: string }): string => entry.title || t("chat.untitled");
  /** An answer is being written in it: the server refuses to change it until the end. */
  const working = (of: Of): boolean => (of.machine === where && of.entry.id === conversationId && busy) || (of.machine === "" && activeNow.includes(of.entry.id));

  function linesOf(of: Of, place: MenuPlace): MenuLine[] {
    const { entry, machine } = of;
    const lines: MenuLine[] = [{ label: t("list.open"), icon: "chat", onselect: () => onopen(entry.id, machine || undefined) }];
    if (readOnly) return machine ? lines : [...lines, ...exports(entry)];
    const disabled = working(of);
    if (!machine) {
      lines.push(
        { label: t("list.rename"), icon: "pencil", disabled, onselect: () => (renaming = entry) },
        { label: t(entry.pinned ? "list.unpin" : "list.pin"), icon: "pin", disabled, onselect: () => onpin(entry) },
        { label: t("list.duplicate"), icon: "copy", disabled, onselect: () => onduplicate(entry) },
      );
      if (several) lines.push({ label: t("list.move"), icon: "projects", disabled, onselect: () => (menu = { ...of, place, moving: true }) });
      lines.push({ separator: true }, ...exports(entry));
    }
    lines.push({ separator: true }, { label: t("list.delete"), icon: "trash", danger: true, disabled, hint: disabled ? t("list.working") : undefined, onselect: () => onremove(entry, machine || undefined) });
    return lines;
  }

  const exports = (entry: ConversationSummary): MenuLine[] => [
    { label: t("list.export_md"), icon: "file", onselect: () => onexport(entry, "md") },
    { label: t("list.export_html"), icon: "file", onselect: () => onexport(entry, "html") },
  ];

  const projectLines = (entry: ConversationSummary): MenuLine[] => [
    { heading: t("list.move_to") },
    ...(projects?.projects ?? []).map((project): MenuLine => ({ label: project.name, icon: "projects", checked: project.id === entry.project, disabled: !project.usable || project.id === entry.project, onselect: () => onmove(entry, project.id) })),
  ];

  function onkeydown(event: KeyboardEvent, of: Of): void {
    const button = event.currentTarget as HTMLElement;
    if (asksMenu(event)) {
      event.preventDefault();
      menu = { ...of, place: placeBeside(button), moving: false };
      return;
    }
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    const all = [...(button.closest(".list")?.querySelectorAll<HTMLElement>(".entry") ?? [])];
    const next = all[all.indexOf(button) + (event.key === "ArrowDown" ? 1 : -1)];
    if (!next) return;
    event.preventDefault();
    next.focus();
  }

  function onmenu(event: MouseEvent, of: Of): void {
    event.preventDefault();
    menu = { ...of, place: placeAt(event, (event.currentTarget as HTMLElement).querySelector<HTMLElement>(".entry")), moving: false };
  }
</script>

{#snippet marked(text: string)}{#each foundWords(text, query) as piece, at (at)}{#if piece.found}<mark>{piece.text}</mark>{:else}{piece.text}{/if}{/each}{/snippet}

{#snippet more(of: Of)}
  <button type="button" class="icon more" aria-haspopup="menu" onclick={(event) => (menu = { ...of, place: placeBeside(event.currentTarget), moving: false })}>
    <Icon name="more" size={18} /><span class="visually-hidden">{colon(t("list.actions"), named(of.entry))}</span>
  </button>
{/snippet}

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
          <li oncontextmenu={(event) => onmenu(event, { entry, machine: "" })}>
            <button type="button" class="entry" onclick={() => onopen(entry.id)} onkeydown={(event) => onkeydown(event, { entry, machine: "" })}>
              <span class="title" title={entry.title || undefined}>{@render marked(named(entry))}</span>
              {#if entry.extract}<span class="extract">{@render marked(entry.extract)}</span>{/if}
            </button>
            {@render more({ entry, machine: "" })}
          </li>
        {/each}
      </ul>
    {/if}
  {:else if conversations.length === 0}
    {#if listState !== "reading"}<p class="empty">{t(listState === "read" ? "chat.empty_list" : "chat.list_unread")}</p>{/if}
  {:else}
    {#if several}
      <fieldset class="scope">
        <legend class="visually-hidden">{t("list.scope")}</legend>
        {#each ["all", "project"] as const as value (value)}
          <label><input type="radio" name="conversation-scope" {value} checked={scope === value} onchange={() => { scope = value; keepScope(value); }} />{t(value === "all" ? "list.scope_all" : "list.scope_project")}</label>
        {/each}
      </fieldset>
    {/if}
    {#if !listed.length}<p class="empty">{t("list.none_here")}</p>{/if}
    {#each groups as group (group.period)}
      <h2 class="period" id={"period-" + group.period}>{t(("list.period_" + group.period) as "list.period_today")}</h2>
      <ul aria-labelledby={"period-" + group.period}>
        {#each group.entries as entry (entry.id)}
          {@const mark = markOf(entry.id, entry.updated_at, activeNow, waitingNow, seen, where === "" ? conversationId : null)}
          {@const project = scope === "all" ? projectName(entry.project) : ""}
          <li oncontextmenu={(event) => onmenu(event, { entry, machine: "" })}>
            <button type="button" class="entry" aria-current={conversationId === entry.id && where === "" ? "true" : undefined} onclick={() => onopen(entry.id)} onkeydown={(event) => onkeydown(event, { entry, machine: "" })}>
              <span class="title" title={entry.title || undefined}>{named(entry)}</span>
              <span class="about"><span class="where">{project ? project + " · " : ""}{whenOf(entry, language(), now)}</span>{#if mark}<span class={"mark " + mark}>{t(("chat.mark." + mark) as "chat.mark.working")}</span>{/if}</span>
            </button>
            {@render more({ entry, machine: "" })}
          </li>
        {/each}
      </ul>
    {/each}
  {/if}
  {#each hosts as host (host.machine)}
    <p class="host" id={"host-" + host.machine}><Icon name="models" size={16} /><span>{host.name}</span></p>
    <ul class="remote" aria-labelledby={"host-" + host.machine}>
      {#each host.conversations as entry (entry.id)}
        {@const of = { entry: { ...entry, updated_at: "", message_count: 0, origin_machine: host.machine }, machine: host.machine }}
        <li oncontextmenu={(event) => onmenu(event, of)}>
          <button type="button" class="entry" aria-current={conversationId === entry.id && where === host.machine ? "true" : undefined} onclick={() => onopen(entry.id, host.machine)} onkeydown={(event) => onkeydown(event, of)}>
            <span class="title" title={entry.title || undefined}>{named(entry)}</span>
          </button>
          {@render more(of)}
        </li>
      {/each}
    </ul>
  {/each}
</aside>

{#if menu}
  {@const shown = menu}
  {#key shown}<MenuAt place={shown.place} label={named(shown.entry)} lines={shown.moving ? projectLines(shown.entry) : linesOf(shown, shown.place)} onclose={() => { if (menu === shown) menu = null; }} />{/key}
{/if}

{#if renaming}
  {@const entry = renaming}
  <Ask title={t("list.ask_rename")} field={t("chat.title")} value={entry.title} ok={t("list.ok_rename")} onok={(title) => { if (title !== entry.title) onrename(entry, title); renaming = null; /* last: `entry` follows it */ }} oncancel={() => (renaming = null)} />
{/if}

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
    flex-direction: column;
    justify-content: center;
    min-width: 0;
    min-height: var(--target);
    padding: var(--space-1) var(--space-3);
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

  .about {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-width: 0;
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    font-weight: var(--weight-normal);
  }

  .where {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .period {
    margin: var(--space-2) 0 calc(-1 * var(--space-2));
    padding: 0 var(--space-3);
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    font-weight: var(--weight-strong);
  }

  .scope {
    display: flex;
    gap: var(--space-1);
    margin: 0;
    padding: var(--space-1);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
  }

  .scope label {
    position: relative;
    display: flex;
    flex: 1;
    align-items: center;
    justify-content: center;
    min-height: 2.25rem;
    border-radius: var(--radius-sm);
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    cursor: pointer;
  }

  .scope input {
    position: absolute;
    inset: 0;
    margin: 0;
    opacity: 0;
    cursor: pointer;
  }

  .scope label:has(input:checked) {
    background: var(--color-surface-raised);
    color: var(--color-text);
    font-weight: var(--weight-strong);
  }

  .scope label:has(input:focus-visible) {
    outline: 2px solid var(--color-focus);
  }

  /* With a mouse, the menu button appears when the line is pointed at or reached with the keyboard; on a touch screen it is always there. */
  /* Narrow screens: the list covers the screen when asked (Chat.svelte hides it otherwise); the button to close it shows. */
  @media (max-width: 900px) {
    .close {
      display: inline-flex;
    }
  }

  @media (hover: hover) {
    /* The menu button does not take room from the title: it lies over the end of the line when the line is pointed at, so a title is cut
       only at the real edge of the list (before, the 44 px of the hidden button cut every title about six letters early). */
    .list li {
      position: relative;
    }

    .more {
      position: absolute;
      right: 0;
      background: inherit;
      opacity: 0;
    }

    .list li:hover .more,
    .list li:focus-within .more {
      opacity: 1;
    }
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

  .title mark,
  .extract mark {
    border-radius: 3px;
    background: color-mix(in srgb, var(--color-accent) 26%, transparent);
    color: var(--color-text);
    font-weight: 600;
  }

  .extract {
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    white-space: normal;
  }

  .mark {
    flex: none;
    margin-left: auto;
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
