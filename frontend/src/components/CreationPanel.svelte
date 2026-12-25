<script lang="ts">
  // The creation area (ADR 0062): what the model made, beside the conversation. One looks at it (the document drawn, the page running, the diagram),
  // edits it, works on one passage, compares and restores its versions, and saves it where one wants. The conversation stays usable beside it.
  import { onDestroy, tick, untrack } from "svelte";
  import { api, ApiError, download } from "../lib/api";
  import { copyText } from "../lib/clipboard";
  import { KIND_ICON, locate, placed, saved, unified, type Creation } from "../lib/creations";
  import { formatMoment } from "../lib/format";
  import { language, t } from "../lib/messages";
  import { may, rights } from "../lib/rights.svelte";
  import { explainError } from "../lib/session_rights";
  import CreationPage from "./CreationPage.svelte";
  import Diagram from "./Diagram.svelte";
  import Diff from "./Diff.svelte";
  import Icon from "./Icon.svelte";
  import Markdown from "./Markdown.svelte";
  import Menu, { type MenuLine } from "./Menu.svelte";
  import CitedPassage from "./CitedPassage.svelte";
  import PassageBar from "./PassageBar.svelte";
  import { citedPages, type Research } from "../lib/research";
  import type { WebSource } from "../lib/web_sources";
  import SidePanel from "./SidePanel.svelte";

  let { id, stamp = 0, onask, onclose, ongone, onwriting }: {
    id: string;
    /** Changes when the model may have written a version: it is read again. */
    stamp?: number;
    /** A request for the model about this creation, put in the message field. */
    onask?: (text: string) => void;
    onclose: () => void;
    /** It was deleted here. */
    ongone?: () => void;
    /** The person types in it. */
    onwriting?: () => void;
  } = $props();

  let creation = $state<Creation | null>(null);
  let view = $state<"look" | "edit" | "compare">("look");
  let text = $state(""); // what is being edited
  let problem = $state("");
  let notice = $state("");
  let saving = $state(false);
  let whole = $state(false); // over the whole window
  let passage = $state<{ from: number; to: number; text: string } | null>(null);
  let trouble = $state<{ kind: "error" | "blocked"; text: string } | null>(null); // what the page that runs complained of
  let naming = $state<{ purpose: "save" | "rename"; value: string; replace: boolean } | null>(null);
  let deleting = $state(false);
  let before = $state(""); // the text of the version one compares with
  let editor = $state<HTMLTextAreaElement | null>(null);
  let drawn = $state<HTMLElement | null>(null);

  const last = $derived(creation?.versions[0]?.n ?? 0);
  const old = $derived(!!creation && creation.version !== last);
  const dirty = $derived(!!creation && view === "edit" && text !== creation.content);
  const writes = $derived(!rights.readOnly); // a device that only reads looks, compares and takes a copy: what it would be refused is not offered
  const path = $derived(`/creations/${id}`);

  async function read(version?: number): Promise<void> {
    try {
      const found = await api<Creation>("GET", path + (version ? `?version=${version}` : ""));
      const changed = found.content !== creation?.content;
      creation = found;
      problem = "";
      if (changed) {
        passage = null;
        trouble = null;
        text = found.content;
      }
    } catch (cause) {
      problem = explainError(cause);
    }
  }

  $effect(() => {
    void stamp;
    void id;
    // What the person is writing is never replaced under them: the version of the model waits, and saving says that it exists.
    // Only a new version or another creation brings it here: going back to an older version does not ask for the latest one again.
    const writing = untrack(() => view === "edit" && creation?.id === id && text !== creation.content);
    if (!writing) untrack(() => void read());
  });

  // The report of a deep research (ADR 0063): its numbers open what was read, kept with the research.
  let sources = $state.raw(new Map<number, WebSource>());
  let cited = $state<{ page: WebSource; claim: string } | null>(null);
  $effect(() => {
    const from = creation?.research;
    if (!from) return;
    let current = true;
    api<Research>("GET", `/research/${from}?whole=1`)
      .then((found) => {
        if (current) sources = citedPages(found);
      })
      .catch(() => undefined); // the numbers stay plain, and the list of sources has its links
    return () => (current = false);
  });

  async function send(body: Record<string, unknown>, said = ""): Promise<boolean> {
    saving = true;
    problem = notice = "";
    const untouched = text === creation?.content;
    try {
      const found = await api<Creation>("PATCH", path, body);
      if (untouched || text === body.content) text = found.content; // what was typed since, or before a new title, stays in the field
      creation = found;
      passage = null;
      notice = said;
      return true;
    } catch (cause) {
      problem = explainError(cause);
      return false;
    } finally {
      saving = false;
    }
  }

  /** What is being edited becomes a version. When the model wrote one in between, this one goes after it: both are in the list, nothing is lost. */
  async function save(): Promise<void> {
    if (!dirty || !creation) return;
    saving = true;
    problem = notice = "";
    const sent = text;
    try {
      const { made, after } = await saved(path, sent, creation.version);
      if (text === sent) text = made.content;
      creation = made;
      passage = null;
      notice = after ? t("creation.saved_after", after) : t("creation.saved");
    } catch (cause) {
      problem = explainError(cause);
    }
    saving = false;
  }

  // The panel goes away by itself too: another card, another conversation, a source opened in its place.
  let dropped = false; // deleted, or closed without saving on purpose
  onDestroy(() => {
    if (!dropped && creation && view === "edit" && text !== creation.content && text.trim()) void saved(path, text, creation.version).catch(() => undefined);
  });

  async function keep(chosen: { from: number; to: number; text: string }, proposal: string): Promise<void> {
    if (!creation) return;
    const next = placed(creation.content, chosen, proposal);
    if (next === null) problem = t("creation.passage_moved");
    else await send({ content: next, base: creation.version }, t("creation.kept"));
  }

  async function show(next: typeof view): Promise<void> {
    if (view === "edit" && dirty) {
      await save();
      if (problem) return;
    }
    passage = null;
    view = next;
    if (next === "edit") {
      await tick();
      editor?.focus();
    }
  }

  async function compare(version: number): Promise<void> {
    try {
      before = (await api<Creation>("GET", `${path}?version=${version}`)).content;
      view = "compare";
    } catch (cause) {
      problem = explainError(cause);
    }
  }

  /** A passage selected in the text or in the drawn document. */
  function choose(): void {
    if (!creation || old || !writes) return;
    if (view === "edit" && editor && !dirty) {
      const [from, to] = [editor.selectionStart, editor.selectionEnd];
      passage = to - from > 1 && text.slice(from, to).trim() ? { from, to, text: text.slice(from, to) } : null;
    } else if (view === "look" && creation.kind === "document" && drawn) {
      const selected = getSelection();
      if (!selected || selected.isCollapsed || !selected.anchorNode || !drawn.contains(selected.anchorNode) || !drawn.contains(selected.focusNode)) return;
      const place = locate(creation.content, selected.toString());
      if (place) passage = { ...place, text: creation.content.slice(place.from, place.to) };
      else if (selected.toString().trim().length > 1) notice = t("creation.passage_in_text");
    }
  }

  function onsays(kind: "error" | "blocked" | "says" | "escape", said: string): void {
    if (kind === "escape") whole ? (whole = false) : onclose();
    else if (kind === "says") notice = t("creation.page_says", said);
    else trouble ??= { kind, text: said };
  }

  function fix(): void {
    if (trouble && creation) onask?.(t("creation.fix_request", creation.title, trouble.text));
  }

  async function finish(): Promise<void> {
    const value = naming?.value.trim();
    if (!naming || !value) return;
    if (naming.purpose === "rename") {
      if (await send({ title: value })) naming = null;
      return;
    }
    saving = true;
    problem = notice = "";
    try {
      const done = await api<{ path: string; folder: string }>("POST", `${path}/save`, { path: value, replace: naming.replace, version: creation?.version });
      notice = t("creation.saved_in", done.path, done.folder);
      naming = null;
    } catch (cause) {
      if (naming && cause instanceof ApiError && cause.code === "exists") naming = { ...naming, replace: true };
      problem = explainError(cause);
    }
    saving = false;
  }

  async function remove(): Promise<void> {
    try {
      await api("DELETE", path);
      dropped = true;
      (ongone ?? onclose)();
    } catch (cause) {
      problem = explainError(cause);
    }
  }

  const EXTENSION = { document: ".md", page: ".html", diagram: ".mmd", code: ".txt" } as const;
  const file = (format = ""): (() => void) => () => void download(`${path}/file?version=${creation?.version ?? ""}${format ? "&format=" + format : ""}`, "creation").catch((cause: unknown) => (problem = explainError(cause)));

  const versionLines = $derived.by<MenuLine[]>(() =>
    (creation?.versions ?? []).map((one): MenuLine => ({
      label: t("creation.version_line", one.n, t(one.author === "person" ? "creation.by_you" : "creation.by_lutin")),
      hint: [formatMoment(one.created, language()), one.request.length > 70 ? one.request.slice(0, 69) + "…" : one.request].filter(Boolean).join(" · "),
      checked: one.n === creation?.version,
      onselect: async () => {
        await show("look");
        if (view === "look") void read(one.n);
      },
    })),
  );
  const moreLines = $derived.by<MenuLine[]>(() => {
    if (!creation) return [];
    const name = creation.title.replace(/[^\p{L}\p{N} .()_-]/gu, "").trim() || "creation";
    return [
      { heading: t("creation.take_it") },
      { label: t("creation.download"), icon: "down", onselect: file() },
      ...(creation.kind === "document" ? [{ label: "PDF", icon: "file", onselect: file("pdf") } as const, { label: "Word", icon: "file", onselect: file("docx") } as const] : []),
      ...(may() ? [{ label: t("creation.save_in_folder"), icon: "projects", onselect: () => (naming = { purpose: "save", value: name + EXTENSION[creation!.kind], replace: false }) } as const] : []),
      ...(writes
        ? ([
            { separator: true },
            { label: t("creation.rename"), icon: "pencil", onselect: () => (naming = { purpose: "rename", value: creation!.title, replace: false }) },
            { label: t("creation.delete"), icon: "trash", danger: true, onselect: () => (deleting = true) },
          ] as const)
        : []),
    ];
  });

  let copied = $state(false);
  async function copy(): Promise<void> {
    await copyText(view === "edit" ? text : (creation?.content ?? ""));
    copied = true;
    setTimeout(() => (copied = false), 1500);
  }

  let refused = $state(false); // closing could not save: the next press closes all the same
  function close(): void {
    if (!dirty) onclose();
    else if (refused) {
      dropped = true;
      onclose();
    } else
      void save().then(() => {
        if (!problem) onclose();
        else refused = true;
      });
  }

  function onkeydown(event: KeyboardEvent): void {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s" && view === "edit") {
      event.preventDefault();
      void save();
    }
  }
</script>

<svelte:window {onkeydown} />

<SidePanel name="creation-panel" panel="creation" usual="min(46rem, 56vw)" fixed={whole} {whole} kind={creation ? t(`creation.kind_${creation.kind}`) : t("creation.area")} title={creation?.title ?? "…"} closeLabel={t("creation.close")} onclose={() => (whole ? (whole = false) : close())}>
  {#if creation}
    <div class="bar" class:editing={view === "edit"}>
      {#if writes}<div class="views" role="group" aria-label={t("creation.views")}>
        <button type="button" aria-pressed={view === "look"} onclick={() => void show("look")}><Icon name={creation.kind === "page" ? "play" : "eye"} size={16} />{t(creation.kind === "page" ? "creation.run" : "creation.look")}</button>
        <button type="button" aria-pressed={view === "edit"} disabled={old} onclick={() => void show("edit")}><Icon name="pencil" size={16} />{t("creation.edit")}</button>
      </div>{/if}
      <Menu lines={versionLines} label={`${t("creation.version", creation!.version)} · ${t("creation.versions")}`} triggerClass="creation-tool">{#snippet trigger()}<Icon name="history" size={16} />{t("creation.version", creation!.version)}<Icon name="chevron" size={14} />{/snippet}</Menu>
      <span class="space"></span>
      {#if view === "edit"}<button type="button" class="tool primary" disabled={!dirty || saving} onclick={() => void save()}><Icon name="check" size={16} />{t("creation.save")}</button>{/if}
      <button type="button" class="tool copy" title={t("chat.copy")} onclick={() => void copy()}><Icon name={copied ? "check" : "copy"} size={16} /><span class="visually-hidden">{copied ? t("chat.copied") : t("chat.copy")}</span></button>
      <button type="button" class="tool wide-only" aria-pressed={whole} title={t(whole ? "creation.smaller" : "creation.whole")} onclick={() => (whole = !whole)}><Icon name="system" size={16} /><span class="visually-hidden">{t(whole ? "creation.smaller" : "creation.whole")}</span></button>
      <Menu lines={moreLines} label={t("creation.more")} triggerClass="creation-tool">{#snippet trigger()}<Icon name="more" size={18} />{/snippet}</Menu>
    </div>

    {#if naming}
      <form class="line" onsubmit={(event) => { event.preventDefault(); void finish(); }}>
        <label for="creation-name">{t(naming.purpose === "save" ? "creation.file_name" : "creation.title")}</label>
        <!-- svelte-ignore a11y_autofocus -->
        <input id="creation-name" type="text" autofocus bind:value={naming.value} oninput={() => (naming!.replace = false)} />
        <button type="submit" class="tool primary" disabled={saving || !naming.value.trim()}>{t(naming.replace ? "creation.replace" : naming.purpose === "save" ? "creation.save" : "creation.rename")}</button>
        <button type="button" class="tool" onclick={() => ((naming = null), (problem = ""))}>{t("chat.cancel")}</button>
      </form>
    {/if}
    {#if deleting}
      <div class="line warn" role="group" aria-label={t("creation.delete")}>
        <p>{t("creation.delete_confirm")}</p>
        <button type="button" class="tool danger" onclick={() => void remove()}>{t("creation.delete")}</button>
        <button type="button" class="tool" onclick={() => (deleting = false)}>{t("chat.cancel")}</button>
      </div>
    {/if}
    {#if old}
      <div class="line warn">
        <p>{t("creation.old", creation.version, last)}</p>
        <button type="button" class="tool" onclick={() => (view === "compare" ? (view = "look") : void compare(last))}>{t(view === "compare" ? "creation.look" : "creation.compare")}</button>
        {#if writes}<button type="button" class="tool primary" disabled={saving} onclick={() => { view = "look"; void send({ restore: creation!.version }, t("creation.restored")); }}>{t("creation.restore")}</button>{/if}
      </div>
    {/if}
    {#if problem}<p class="problem" role="alert">{problem}{#if refused && dirty}{" " + t("creation.close_anyway")}{/if}</p>{/if}
    <p class="notice" role="status">{notice}</p>

    {#if view === "edit"}
      <textarea bind:this={editor} class="editor" bind:value={text} oninput={() => { refused = false; onwriting?.(); }} spellcheck={creation.kind === "document"} aria-label={t("creation.text")} onselect={choose} onkeyup={(event) => { if (event.shiftKey) choose(); }}></textarea>
    {:else if view === "compare"}
      <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
      <pre class="body compare" tabindex="0"><Diff text={unified(creation.content, before)} /></pre>
    {:else if creation.kind === "page"}
      <CreationPage html={creation.content} title={creation.title} {onsays} />
    {:else if creation.kind === "diagram"}
      <div class="body"><Diagram source={creation.content}><Markdown source={"```text\n" + creation.content + "\n```"} /></Diagram></div>
    {:else if creation.kind === "code"}
      <div class="body code"><Markdown source={"````" + (creation.language || "") + "\n" + creation.content + "\n````"} /></div>
    {:else}
      <!-- svelte-ignore a11y_no_static_element_interactions -->
      <div class="body sheet" bind:this={drawn} onmouseup={() => setTimeout(choose)}><Markdown source={creation.content} cites={sources} oncite={(page, claim) => (cited = { page, claim })} /></div>
    {/if}

    {#if trouble && view === "look" && creation.kind === "page"}
      <div class="line warn" role="status">
        <p><strong>{t(trouble.kind === "error" ? "creation.page_error" : "creation.page_blocked")}</strong> <code>{trouble.text}</code></p>
        {#if onask && !old && writes}<button type="button" class="tool primary" onclick={fix}><Icon name="spark" size={16} />{t("creation.fix")}</button>{/if}
        <button type="button" class="tool" onclick={() => (trouble = null)}><Icon name="close" size={16} /><span class="visually-hidden">{t("creation.hide")}</span></button>
      </div>
    {/if}
    {#if cited && !passage && view === "look"}<CitedPassage page={cited.page} claim={cited.claim} onclose={() => (cited = null)} />{:else if passage}<PassageBar creation={id} {passage} onkeep={keep} onclose={() => (passage = null)} />{:else if writes && (view === "edit" || creation.kind === "document")}<p class="hint">{t(dirty ? "creation.hint_save" : "creation.hint_select")}</p>{/if}
  {:else if problem}
    <p class="problem" role="alert">{problem}</p>
  {:else}
    <p class="hint" role="status">{t("creation.reading")}</p>
  {/if}
</SidePanel>

<style>
  .bar,
  .line {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .space {
    flex: 1;
  }

  .views {
    display: inline-flex;
    padding: 2px;
    border-radius: var(--radius-pill);
    background: var(--color-surface-raised);
  }

  .views button {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    min-height: 2.25rem;
    padding: 0 var(--space-3);
    border: 0;
    border-radius: var(--radius-pill);
    background: none;
    color: var(--color-text-muted);
    font: inherit;
    font-size: var(--text-sm);
    cursor: pointer;
    transition: background-color var(--motion-fast) var(--ease-standard), color var(--motion-fast) var(--ease-standard);
  }

  .views button[aria-pressed="true"] {
    background: var(--color-surface);
    color: var(--color-text);
    box-shadow: var(--shadow-1);
  }

  .views button:disabled {
    opacity: 0.55;
    cursor: default;
  }

  .tool,
  .bar :global(.creation-tool) {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: var(--space-1);
    min-width: 2.25rem;
    min-height: 2.25rem;
    padding: 0 var(--space-2);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-pill);
    background: var(--color-surface);
    color: var(--color-text);
    font: inherit;
    font-size: var(--text-sm);
    cursor: pointer;
  }

  .tool:hover:not(:disabled),
  .bar :global(.creation-tool:hover) {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
  }

  .tool.primary {
    padding: 0 var(--space-3);
    border-color: var(--color-accent);
    background: var(--color-accent);
    color: var(--color-on-accent);
  }

  .tool.primary:hover:not(:disabled) {
    background: var(--color-accent-hover);
  }

  .tool.danger {
    padding: 0 var(--space-3);
    border-color: var(--color-danger);
    color: var(--color-danger);
  }

  .tool:disabled {
    opacity: 0.55;
    cursor: default;
  }

  .line {
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-surface-raised);
    font-size: var(--text-sm);
  }

  .line.warn {
    background: var(--color-warning-soft);
  }

  .line p {
    flex: 1;
    min-width: 12rem;
    margin: 0;
    overflow-wrap: anywhere;
  }

  .line input {
    flex: 1;
    min-width: 10rem;
    min-height: 2.25rem;
    padding: 0 var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-surface);
    color: var(--color-text);
    font: inherit;
  }

  /* a phone: the tools on one row, what the text needs at that moment only */
  @media (max-width: 600px) {
    .bar {
      gap: var(--space-1);
    }

    .views button {
      padding: 0 var(--space-2);
    }

    .bar :global(.creation-tool svg:first-child:not(:last-child)),
    .space,
    .bar.editing .copy {
      display: none;
    }
  }

  .body,
  .editor {
    position: relative; /* the texts hidden for the eyes inside are placed here and scroll with it */
    flex: 1;
    min-height: 0;
    margin: 0;
    overflow: auto;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-bg);
  }

  .body {
    padding: var(--space-4);
  }

  .sheet {
    padding: var(--space-5) clamp(var(--space-4), 6%, var(--space-6));
    background: var(--color-surface);
    line-height: 1.7;
  }

  .editor {
    padding: var(--space-4);
    color: var(--color-text);
    font-family: var(--font-mono);
    font-size: var(--text-sm);
    line-height: var(--line);
    resize: none;
  }

  .compare {
    padding: var(--space-2) var(--space-3);
    background: var(--color-code-bg);
    font-size: var(--text-sm);
    line-height: var(--line);
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }

  .problem,
  .notice,
  .hint {
    margin: 0;
    font-size: var(--text-sm);
  }

  .problem {
    color: var(--color-danger);
  }

  .notice {
    color: var(--color-accent-text);
  }

  .notice:empty {
    display: none;
  }

  .hint {
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  @media (max-width: 600px) {
    .wide-only {
      display: none;
    }
  }
</style>
