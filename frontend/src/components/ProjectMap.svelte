<script lang="ts">
  // The map of a project (2.2, ADR 0038; redone in 3.0): the summaries of its conversations, written while Lutin rests, and its decisions, as a drawing
  // or as a list, with the same filters. An element opens beside the map with the text behind it and its links; its menu (right click, long press,
  // Shift+F10, « … ») does what one does with it: open, rename or delete a conversation, change or revoke a decision, write a summary again.
  import { widthCss } from "../lib/layout.svelte";
  import { onMount, tick } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { copyText } from "../lib/clipboard";
  import { freshlyWritten, type Star } from "../lib/constellation";
  import { decisionNodes, fileNodes, MAP_KINDS, NO_FILTER, onTheMap, pointedAt, rowsOf, type ChangedFile, type Decision, type Forgotten, type MapColumn, type MapFilter, type MapKind } from "../lib/map_items";
  import type { MenuPlace } from "../lib/menu_place";
  import { t } from "../lib/messages";
  import { conversationOf, type MapNode, type MapView } from "../lib/project_map";
  import { rights } from "../lib/rights.svelte";
  import type { SourceRef } from "../lib/sources";
  import type { ConversationSummary } from "../lib/types";
  import Ask from "./Ask.svelte";
  import DeleteConversation from "./DeleteConversation.svelte";
  import Icon from "./Icon.svelte";
  import MapConstellation from "./MapConstellation.svelte";
  import MapEmpty from "./MapEmpty.svelte";
  import MapInspector, { type InspectorTab } from "./MapInspector.svelte";
  import MapList from "./MapList.svelte";
  import type { MenuLine } from "./Menu.svelte";
  import MenuAt from "./MenuAt.svelte";
  import SourcePanel from "./SourcePanel.svelte";

  let { id, name, canConfigure }: { id: string; name: string; canConfigure: boolean } = $props();

  let view = $state<MapView | null>(null);
  let decisions = $state<{ current: Decision[]; replaced: Decision[]; forgotten: Forgotten[] }>({ current: [], replaced: [], forgotten: [] });
  let files = $state.raw<{ files: ChangedFile[]; more: number }>({ files: [], more: 0 });
  let conversations = $state(new Map<string, ConversationSummary>());
  let busy = $state(false);
  let notice = $state("");
  let undo = $state<(() => void) | null>(null); // what the notice offers to take back
  let problem = $state("");
  const LABELS = { off: "projectmap.state_off", paused: "projectmap.state_paused", on: "projectmap.state_on" } as const;
  const base = $derived(`/projects/${encodeURIComponent(id)}/map`);
  const canWrite = $derived(!rights.readOnly);

  const nodes = $derived(view ? [...view.nodes, ...decisionNodes(id, decisions.current, decisions.replaced, decisions.forgotten, view.nodes), ...fileNodes(id, files.files, view.nodes)] : []);
  // changed files alone are one dot in the middle of nothing: the picture of what the map will be says more
  const drawn = $derived(nodes.some((node) => node.level !== "file" && node.level !== "part" && node.level !== "project"));
  let filter = $state.raw<MapFilter>(NO_FILTER);
  const shown = $derived(onTheMap(nodes, filter));
  const kept = $derived(pointedAt(shown, filter));
  const counts = $derived(Object.fromEntries(MAP_KINDS.map((kind) => [kind, onTheMap(nodes, { ...filter, hidden: new Set<MapKind>() }).filter((node) => node.level === kind).length])) as Record<MapKind, number>);
  const past = $derived(nodes.filter((node) => node.decision && node.decision.state !== "current").length);
  const focused = $derived(nodes.find((node) => node.id === filter.focus));

  let display = $state<"stars" | "list">("stars");
  let column = $state<MapColumn>("kind");
  let descending = $state(false);
  const rows = $derived(display === "list" ? rowsOf(nodes, filter, column, descending) : []);
  let drawing = $state<ReturnType<typeof MapConstellation> | null>(null);

  let chosenId = $state("");
  const chosen = $derived(nodes.find((node) => node.id === chosenId) ?? null);
  let tab = $state<InspectorTab>("text");
  let source = $state<SourceRef | null>(null);
  let sourceChip: HTMLElement | null = null;
  let menu = $state<{ node: MapNode; place: MenuPlace } | null>(null);
  let asking = $state<{ what: "rename" | "edit" | "revoke"; node: MapNode } | null>(null);
  let refused = $state(""); // why the dialog's action was refused
  let deleting = $state<{ id: string; title: string } | null>(null);

  const explain = (cause: unknown): string => (cause instanceof ApiError ? cause.message || t("error.generic", cause.code) : t("error.generic", String(cause)));

  async function act(action: () => Promise<void>): Promise<boolean> {
    busy = true;
    problem = "";
    try {
      await action();
      return true;
    } catch (cause) {
      problem = explain(cause);
      return false;
    } finally {
      busy = false;
    }
  }

  function say(text: string, back: (() => void) | null = null): void {
    notice = text;
    undo = back;
  }

  // A star blooms when its summary was written since the last reading of this open map (never at the first one).
  let written: Map<string, string> | null = null;
  let bloomed = $state(new Set<string>());
  let waited = false; // summaries were waiting at the last reading
  let reads = $state(0); // each one, read or not, asks for the next: a reading that fails once does not stop the map
  const POLL_MS = 8000; // while summaries are being written: read the map again, nothing moves in between

  function show(next: MapView): void {
    bloomed = freshlyWritten(written, next.nodes);
    written = new Map(next.nodes.map((node) => [node.id, node.updated]));
    view = next;
    if (waited && !next.pending) say(""); // « started », « will be written again »: said while the work waits, not after it
    waited = next.pending > 0;
  }

  // The decisions and the names of the conversations come beside the map: it is drawn without them when they cannot be read.
  async function readBeside(): Promise<void> {
    const project = encodeURIComponent(id);
    const list = (replaced: 0 | 1): Promise<Decision[]> => api<{ decisions: Decision[] }>("GET", `/projects/${project}/decisions?replaced=${replaced}`).then((answer) => answer.decisions);
    const [current, replaced, forgotten, listed, changed] = await Promise.all([
      list(0).catch(() => decisions.current),
      list(1).catch(() => decisions.replaced),
      api<{ memories: Forgotten[] }>("GET", `/memories?scope=project&project=${project}&status=deleted`).then((answer) => answer.memories, () => decisions.forgotten),
      api<{ conversations: ConversationSummary[] }>("GET", `/conversations?project=${project}`).then((answer) => answer.conversations, () => [...conversations.values()]),
      api<{ files: ChangedFile[]; more: number }>("GET", `/projects/${project}/files`).catch(() => files),
    ]);
    decisions = { current, replaced, forgotten };
    files = changed;
    conversations = new Map(listed.map((entry) => [entry.id, entry]));
  }

  const load = async (): Promise<void> => {
    await act(async () => {
      const [next] = await Promise.all([api<MapView>("GET", base), readBeside()]);
      show(next);
    });
    reads += 1;
  };

  $effect(() => {
    // « run now » also works while the map is paused: follow it then too
    void reads;
    if (!view || view.state === "off" || !view.pending) return;
    const timer = setTimeout(() => void load(), POLL_MS);
    return () => clearTimeout(timer);
  });

  onMount(() => void load());

  // the centre before the project's own summary is written has no node: it says so instead of doing nothing
  let centrePending = $state(false);
  function choose(node: MapNode | null): void {
    if (node?.id !== chosenId) closeSource(false);
    chosenId = node?.id ?? "";
    centrePending = node === null;
  }

  /** Choose from the menu: one part of what is behind the element, and the focus there. */
  async function look(node: MapNode, part: InspectorTab): Promise<void> {
    choose(node);
    tab = part;
    await tick();
    const title = document.querySelector<HTMLElement>(".map .node-card h2");
    title?.scrollIntoView({ block: "nearest" });
    title?.focus({ preventScroll: true });
  }

  function openSource(ref: SourceRef): void {
    sourceChip = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    source = ref;
  }

  function closeSource(back = true): void {
    source = null;
    if (back) sourceChip?.focus();
    sourceChip = null;
  }

  function toggle(kind: MapKind): void {
    const hidden = new Set(filter.hidden);
    if (!hidden.delete(kind)) hidden.add(kind);
    filter = { ...filter, hidden };
  }

  /** Make sure an element is on the map before it is brought to the middle: its kind may be filtered out. */
  async function centre(node: MapNode): Promise<void> {
    display = "stars";
    if (node.level !== "project" && filter.hidden.has(node.level)) toggle(node.level);
    await tick();
    drawing?.centre(node.id);
  }

  const setState = (state: MapView["state"]): Promise<boolean> => act(async () => show(await api<MapView>("PUT", `${base}/state`, { state })));
  const runNow = (): Promise<boolean> =>
    act(async () => {
      const answer = await api<{ started: boolean }>("POST", `${base}/run`, {});
      say(t(answer.started ? "projectmap.run_started" : "projectmap.run_not_here"));
    });
  const regenerate = (node: string): Promise<boolean> =>
    act(async () => {
      show(await api<MapView>("POST", `${base}/nodes/${encodeURIComponent(node)}/regenerate`, {}));
      say(t("projectmap.regenerating"));
    });

  async function erase(entry: { id: string; title: string }, trash: string[]): Promise<void> {
    deleting = null;
    const path = "/conversations/" + encodeURIComponent(entry.id);
    const done = await act(async () => {
      if (trash.length) await api("POST", path + "/delete", { trash_files: trash });
      else await api("DELETE", path);
      choose(null);
      centrePending = false;
    });
    if (!done) return;
    await load();
    say(t("projectmap.conversation_deleted", entry.title));
  }

  /** What a dialog was open for. Refused by the server (a secret in the text…), it stays open and says why. */
  async function answer(text: string): Promise<void> {
    if (!asking) return;
    const { what, node } = asking;
    busy = true;
    refused = "";
    try {
      if (what === "rename") await api("PATCH", "/conversations/" + encodeURIComponent(conversationOf(node)), { title: text });
      else if (what === "edit") await api("PATCH", "/memories/" + node.decision!.memory, { text });
      else await api("DELETE", "/memories/" + node.decision!.memory);
      asking = null;
      if (what === "revoke") choose(null);
      centrePending = false;
    } catch (cause) {
      refused = explain(cause);
      return;
    } finally {
      busy = false;
    }
    await load();
    if (what === "rename") say(t("projectmap.renamed"));
    else if (what === "edit") say(t("projectmap.decision_changed"));
    else say(t("projectmap.decision_revoked"), () => void bringBack(node));
  }

  /** A revoked decision is followed again: the version before it was revoked comes back. */
  async function bringBack(node: MapNode): Promise<void> {
    const path = "/memories/" + node.decision!.memory;
    const done = await act(async () => {
      const { version } = await api<{ version: number }>("GET", path);
      await api("POST", path + "/restore", { version: version - 1 });
    });
    if (!done) return;
    await load();
    say(t("projectmap.decision_back"));
  }

  const ask = (what: "rename" | "edit" | "revoke", node: MapNode) => (): void => {
    refused = "";
    asking = { what, node };
  };

  /** The menu of an element: what one can do with what it is. */
  function linesOf(node: MapNode): MenuLine[] {
    const conversation = conversationOf(node);
    const lines: MenuLine[] = [];
    if (node.level === "file") lines.push(...node.sources.slice(0, 5).map((one) => ({ label: conversations.get(one.conversation)?.title || t("projectmap.open"), icon: "chat" as const, href: "#/chat/" + one.conversation })));
    else if (conversation) lines.push({ label: t("projectmap.open"), icon: "chat", href: "#/chat/" + conversation });
    lines.push(
      { label: t("projectmap.menu_text"), icon: "text", onselect: () => void look(node, "text") },
      { label: t("projectmap.menu_links"), icon: "link", onselect: () => void look(node, "links") },
      { label: t("projectmap.menu_facts"), icon: "info", onselect: () => void look(node, "facts") },
      { separator: true },
      { label: t("projectmap.menu_centre"), icon: "centre", onselect: () => void centre(node) },
      filter.focus === node.id
        ? { label: t("projectmap.menu_unfocus"), icon: "focus", checked: true, onselect: () => (filter = { ...filter, focus: "" }) }
        : { label: t("projectmap.menu_focus"), icon: "focus", onselect: () => (filter = { ...filter, focus: node.id }) },
    );
    if (node.summary) lines.push({ label: t(node.level === "file" ? "projectmap.menu_copy_path" : "projectmap.menu_copy"), icon: "copy", onselect: () => void copyText(node.summary).then(() => say(t("projectmap.copied"))) });
    if (!canWrite) return lines;
    if (node.decision) {
      if (node.decision.state === "current") {
        lines.push(
          { separator: true },
          { label: t("projectmap.menu_edit"), icon: "pencil", onselect: ask("edit", node) },
          { label: t("projectmap.menu_revoke"), icon: "revoke", danger: true, onselect: ask("revoke", node) },
        );
      } else if (node.decision.state === "revoked") lines.push({ separator: true }, { label: t("projectmap.menu_restore"), icon: "undo", onselect: () => void bringBack(node) });
      return lines;
    }
    lines.push({ separator: true }, { label: t("projectmap.menu_redo"), icon: "redo", disabled: busy || view?.state === "off", hint: view?.state === "off" ? t("projectmap.menu_redo_off") : undefined, onselect: () => void regenerate(node.id) });
    if (node.level === "conversation") {
      lines.push(
        { label: t("projectmap.menu_rename"), icon: "pencil", onselect: ask("rename", node) },
        { label: t("projectmap.menu_delete"), icon: "trash", danger: true, onselect: () => (deleting = { id: conversation, title: node.title }) },
      );
    }
    return lines;
  }
</script>

{#snippet work(view: MapView)}
  <div class="line">
    <fieldset class="state" disabled={busy || !canConfigure}>
      <legend>{t("projectmap.state")}</legend>
      {#each ["off", "paused", "on"] as const as state (state)}
        <label><input type="radio" name={"map-state-" + id} checked={view.state === state} onchange={() => setState(state)} />{t(LABELS[state])}</label>
      {/each}
    </fieldset>
    <p class="muted" role="status">{view.pending ? t("projectmap.pending", view.pending) : t("projectmap.done")}</p>
    <button type="button" class="button" disabled={busy || view.state === "off" || !view.pending} onclick={runNow}>{t("projectmap.run")}</button>
    <button type="button" class="button quiet" disabled={busy} onclick={load}>{t("projectmap.reload")}</button>
  </div>
{/snippet}

<section class="map" id={"project-map-" + id} aria-label={t("projectmap.title") + " " + name}>
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  <div class="said" role="status">{#if notice}<p class="notice">{notice}{#if undo}{" "}<button type="button" class="button quiet" onclick={() => { const back = undo; say(""); back?.(); }}>{t("projectmap.undo")}</button>{/if}</p>{/if}</div>
  {#if view}
    {#if drawn && view.state !== "on"}
      <p class="line resting"><span>{t(view.state === "off" ? "projectmap.off_help" : "projectmap.paused_help")}</span>{#if canConfigure}<button type="button" class="button primary" disabled={busy} onclick={() => setState("on")}>{t("projectmap.turn_on")}</button>{/if}</p>
    {/if}
    {#if drawn}
      <div class="line filters">
        <label class="search"><Icon name="search" size={16} /><span class="visually-hidden">{t("projectmap.search")}</span><input type="search" placeholder={t("projectmap.search")} autocomplete="off" value={filter.words} oninput={(event) => (filter = { ...filter, words: event.currentTarget.value })} /></label>
        <div class="kinds" role="group" aria-label={t("projectmap.kinds")}>
          {#each MAP_KINDS as kind (kind)}
            {#if counts[kind] && (kind !== "part" || display === "list")}
              <button type="button" class="chip" data-kind={kind} aria-pressed={!filter.hidden.has(kind)} onclick={() => toggle(kind)}><i aria-hidden="true"></i>{t(("projectmap.kind_" + kind) as "projectmap.kind_topic")}<span class="count">{counts[kind]}</span></button>
            {/if}
          {/each}
          {#if past}<button type="button" class="chip" data-kind="past" aria-pressed={filter.past} onclick={() => (filter = { ...filter, past: !filter.past })}><i aria-hidden="true"></i>{t("projectmap.kind_past")}<span class="count">{past}</span></button>{/if}
        </div>
        <fieldset class="display">
          <legend class="visually-hidden">{t("projectmap.display")}</legend>
          <label><input type="radio" name={"map-display-" + id} value="stars" bind:group={display} /><Icon name="map" size={16} />{t("projectmap.display_stars")}</label>
          <label><input type="radio" name={"map-display-" + id} value="list" bind:group={display} /><Icon name="list" size={16} />{t("projectmap.display_list")}</label>
        </fieldset>
      </div>
      {#if focused || kept}
        <p class="line found">
          <span role="status">{t(kept?.size === 1 ? "projectmap.found_one" : "projectmap.found", kept?.size ?? 0)}</span>
          {#if focused}<button type="button" class="chip" onclick={() => (filter = { ...filter, focus: "" })}>{t("projectmap.links_of", focused.title || focused.id)}<Icon name="close" size={14} /></button>{/if}
        </p>
      {/if}
      <div class="body" class:beside={chosen !== null} style:--map-side={widthCss("map", "minmax(20rem, 26rem)")}>
        <div class="plane">
          {#if display === "stars"}
            <MapConstellation bind:this={drawing} nodes={shown} title={name} {bloomed} {kept} selected={chosenId} onopen={(star: Star) => choose(star.node)} onmenu={(node, place) => (menu = { node, place })} />
          {:else}
            <MapList {rows} label={t("projectmap.title") + " " + name} selected={chosenId} bind:column bind:descending onopen={choose} onmenu={(node, place) => (menu = { node, place })} />
          {/if}
          {#if centrePending}<p class="muted" role="status">{t("projectmap.centre_pending")}</p>{/if}
        </div>
        {#if chosen}
          {#key chosen.id}
            <MapInspector node={chosen} {nodes} {conversations} bind:tab lines={linesOf(chosen)} onselect={(node) => void look(node, tab)} onsource={openSource} onclose={() => choose(null)} />
          {/key}
        {/if}
        {#if source}
          {#key source.id + ":" + (source.from ?? "") + ":" + (source.to ?? "")}
            <SourcePanel {source} conversation="" onclose={() => closeSource()} />
          {/key}
        {/if}
      </div>
      <!-- the drawing first: the work of the map is looked at now and then -->
      {@render work(view)}
    {:else}
      <MapEmpty map={view} {busy} {canConfigure} onstate={(state) => void setState(state)} onrun={() => void runNow()} />
    {/if}
  {:else if !problem}
    <p class="muted" role="status">{t("projectmap.loading")}</p>
  {/if}
</section>

{#if menu}
  {#key menu}<MenuAt place={menu.place} label={menu.node.title || menu.node.id} lines={linesOf(menu.node)} onclose={() => (menu = null)} />{/key}
{/if}

{#if asking}
  {@const { what, node } = asking}
  <Ask title={t(("projectmap.ask_" + what) as "projectmap.ask_rename")} text={t(("projectmap.ask_" + what + "_text") as "projectmap.ask_edit_text")}
    field={what === "revoke" ? "" : t(what === "rename" ? "projectmap.field_name" : "projectmap.field_text")} value={what === "rename" ? node.title : node.summary} long={what === "edit"}
    ok={t(("projectmap.ok_" + what) as "projectmap.ok_rename")} danger={what === "revoke"} problem={refused} {busy} onok={(text) => void answer(text)} oncancel={() => (asking = null)} />
{/if}

{#if deleting}<DeleteConversation entry={deleting} onconfirm={(trash) => void erase(deleting!, trash)} oncancel={() => (deleting = null)} />{/if}

<style>
  .map {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    font-size: var(--text-sm);
  }

  .said:empty {
    display: none;
  }

  .line {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2) var(--space-3);
  }

  .resting {
    padding: var(--space-3) var(--space-4);
    border-radius: var(--radius-md);
    background: var(--color-surface-raised);
  }

  .resting span {
    flex: 1 1 20rem;
  }

  .state,
  .display {
    display: flex;
    gap: var(--space-3);
    margin: 0;
    padding: 0;
    border: 0;
  }

  .state {
    padding: var(--space-1) var(--space-2);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
  }

  .state label,
  .display label {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    min-height: var(--target);
  }

  .display {
    margin-left: auto;
  }

  .search {
    position: relative;
    flex: 1 1 14rem;
    max-width: 24rem;
  }

  .search :global(.icon) {
    position: absolute;
    top: 50%;
    left: var(--space-3);
    transform: translateY(-50%);
    color: var(--color-text-muted);
    pointer-events: none;
  }

  .search input {
    width: 100%;
    min-height: var(--target);
    padding-left: var(--space-6);
  }

  .kinds {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1);
  }

  .chip {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target);
    padding: 0 var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-pill);
    background: none;
    color: var(--color-text-muted);
    font: inherit;
    cursor: pointer;
    transition: border-color var(--motion-fast) var(--ease-standard), background-color var(--motion-fast) var(--ease-standard);
  }

  .chip:hover {
    border-color: var(--color-border-strong);
  }

  .chip[aria-pressed="true"] {
    border-color: var(--color-border-strong);
    background: var(--color-surface);
    color: var(--color-text);
  }

  .chip i {
    width: 0.625rem;
    height: 0.625rem;
    border: 2px solid currentColor;
    border-radius: var(--radius-pill);
  }

  .chip[data-kind="topic"] i {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
  }

  .chip[data-kind="conversation"] i {
    border-color: var(--color-conversation);
  }

  .chip[data-kind="decision"] i {
    border-color: var(--color-decision);
    border-radius: 0;
    transform: rotate(45deg);
  }

  .chip[data-kind="file"] i {
    width: 0.5rem;
    border-color: var(--color-file);
    border-radius: 1px;
  }

  .chip[data-kind="past"] i {
    border-style: dashed;
  }

  .chip[aria-pressed="false"] i {
    border-color: var(--color-border-strong);
    background: none;
  }

  .count {
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    font-variant-numeric: tabular-nums;
  }

  .body {
    position: relative; /* the passage of a source opens over its right side */
    display: grid;
    align-items: start;
    gap: var(--space-3);
    min-height: 24rem;
  }

  .plane {
    min-width: 0;
  }

  @media (min-width: 70rem) {
    .body.beside {
      grid-template-columns: minmax(0, 1fr) var(--map-side);
    }
  }

  p {
    margin: 0;
  }

  .muted {
    color: var(--color-text-muted);
  }

  .notice {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
    color: var(--color-accent-text);
  }

  .problem {
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-danger);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }
</style>
