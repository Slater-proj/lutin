<script lang="ts">
  // What is behind an element of the map (3.0): the text the model reads of it and where it comes from, what it is tied to and how, its facts, and the
  // versions of a decision. Its actions are the lines of its menu, given by the map.
  import Splitter from "./Splitter.svelte";
  import { Tabs } from "bits-ui";
  import { api } from "../lib/api";
  import type { DerivedFile } from "../lib/derived_files";
  import { formatBytes, formatDay } from "../lib/format";
  import { aboutTokens, linksOf } from "../lib/map_items";
  import { language, t } from "../lib/messages";
  import { conversationOf, rangeOf, type MapNode } from "../lib/project_map";
  import type { SourceRef } from "../lib/sources";
  import type { ConversationSummary } from "../lib/types";
  import Icon from "./Icon.svelte";
  import MapMark from "./MapMark.svelte";
  import type { MenuLine } from "./Menu.svelte";
  import Menu from "./Menu.svelte";
  import SourceChips from "./SourceChips.svelte";

  export type InspectorTab = "text" | "links" | "facts" | "history";
  type Version = { version: number; author: string; time: string; reason: string; after: { text: string; status: string } | null };

  let { node, nodes, conversations, tab = $bindable(), lines, onselect, onsource, onclose }: {
    node: MapNode;
    nodes: MapNode[];
    conversations: Map<string, ConversationSummary>;
    tab: InspectorTab;
    lines: readonly MenuLine[];
    onselect: (node: MapNode) => void;
    onsource: (source: SourceRef) => void;
    onclose: () => void;
  } = $props();

  const uid = $props.id();
  const links = $derived(linksOf(node, nodes));
  const conversation = $derived(conversationOf(node));
  const listed = $derived(conversations.get(conversation));
  const range = $derived(rangeOf(node));
  const tabs = $derived<InspectorTab[]>(node.decision ? ["text", "links", "facts", "history"] : ["text", "links", "facts"]);
  const shown = $derived(tabs.includes(tab) ? tab : "text");
  const sources = $derived<SourceRef[]>(node.sources.map((item) => ({ id: "conv:" + item.conversation, from: item.first, to: item.last })));

  // Read only when they are looked at: the files a conversation wrote, the versions of a decision. An answer for another element is dropped.
  let files = $state<DerivedFile[] | null>(null);
  let versions = $state<Version[] | null>(null);
  $effect(() => {
    files = null;
    if (shown !== "facts" || node.level !== "conversation") return;
    let wanted = true;
    void api<{ files: DerivedFile[] }>("GET", `/conversations/${encodeURIComponent(conversation)}/derived-files`).then((answer) => void (wanted && (files = answer.files)), () => undefined);
    return () => void (wanted = false);
  });
  $effect(() => {
    versions = null;
    void node.updated; // written again: read again
    void node.summary;
    if (shown !== "history" || !node.decision) return;
    let wanted = true;
    void api<{ history: Version[] }>("GET", `/memories/${node.decision.memory}`).then((answer) => void (wanted && (versions = answer.history)), () => void (wanted && (versions = [])));
    return () => void (wanted = false);
  });

  const day = (stamp: string): string => (stamp ? formatDay(stamp, language()) : "—");
  const author = (name: string): string => (name === "user" ? t("projectmap.by_you") : t("projectmap.by_lutin"));
</script>

<section class="node-card" aria-labelledby={uid + "-title"}>
  <Splitter panel="map" edge="left" label={t("layout.map")} />
  <header>
    <div class="who">
      <h2 id={uid + "-title"} tabindex="-1">{node.title || node.id}</h2>
      <p class="muted"><MapMark {node} />{#if !node.decision && node.level !== "file"}<span class="badge" class:stale={!node.fresh}>{t(node.fresh ? "projectmap.fresh" : "projectmap.stale")}</span>{/if}</p>
    </div>
    <Menu {lines} label={t("projectmap.actions", node.title || node.id)} title={t("projectmap.actions_short")} triggerClass="icon-button">{#snippet trigger()}<Icon name="more" />{/snippet}</Menu>
    <button type="button" class="icon-button" onclick={onclose}><Icon name="close" /><span class="visually-hidden">{t("projectmap.close")}</span></button>
  </header>

  <Tabs.Root value={shown} onValueChange={(value) => (tab = value as InspectorTab)}>
    <Tabs.List class="map-tabs" aria-label={t("projectmap.behind")}>
      {#each tabs as name (name)}<Tabs.Trigger value={name}>{t(("projectmap.tab_" + name) as "projectmap.tab_text")}{#if name === "links"}<span class="count">{links.length}</span>{/if}</Tabs.Trigger>{/each}
    </Tabs.List>

    <Tabs.Content value="text" class="map-tab">
      {#if node.level === "file"}
        <p class="code">{node.summary}</p>
        <p class="muted small">{t(node.sources.length === 1 ? "projectmap.file_by_one" : "projectmap.file_by", node.sources.length)}</p>
      {:else if node.summary}
        <p class="muted small">{t("projectmap.what_is_read", aboutTokens(node.summary))}</p>
        <p class="summary">{node.summary}</p>
      {:else}
        <p class="muted">{t("projectmap.not_written")}</p>
      {/if}
      {#if node.decision && node.decision.state !== "current"}<p class="past">{t(node.decision.state === "revoked" ? "projectmap.revoked_note" : "projectmap.replaced_note")}</p>{/if}
      <SourceChips refs={sources} nameOf={(id) => conversations.get(id.replace(/^conv:/, ""))?.title} onopen={onsource} />
    </Tabs.Content>

    <Tabs.Content value="links" class="map-tab">
      {#if links.length}
        <ul class="links">
          {#each links as link (link.type + link.node.id)}
            <li><button type="button" onclick={() => onselect(link.node)}><span class="how">{t(("projectmap.link_" + link.type) as "projectmap.link_contains")}</span><strong>{link.node.title || link.node.id}</strong><MapMark node={link.node} /></button></li>
          {/each}
        </ul>
      {:else}
        <p class="muted">{t("projectmap.no_link")}</p>
      {/if}
    </Tabs.Content>

    <Tabs.Content value="facts" class="map-tab">
      <dl>
        {#if listed}
          <dt>{t("projectmap.fact_messages")}</dt><dd>{listed.message_count}</dd>
          <dt>{t("projectmap.fact_active")}</dt><dd>{day(listed.updated_at)}</dd>
        {/if}
        {#if range && node.level !== "conversation"}<dt>{t("projectmap.fact_place")}</dt><dd>{t("projectmap.messages", range[0], range[1])}</dd>{/if}
        {#if node.decision}
          <dt>{t("projectmap.fact_state")}</dt><dd>{t(("projectmap.state_" + node.decision.state) as "projectmap.state_current")}</dd>
          <dt>{t(node.decision.state === "current" ? "projectmap.fact_decided" : "projectmap.fact_ended")}</dt><dd>{day(node.updated)}</dd>
          {#if conversation}<dt>{t("projectmap.fact_from")}</dt><dd><a href={"#/chat/" + conversation}>{listed?.title || t("projectmap.open")}</a></dd>{/if}
        {:else}
          <dt>{t(node.level === "file" ? "projectmap.fact_changed" : "projectmap.fact_written")}</dt><dd>{day(node.updated)}</dd>
          {#if node.model}<dt>{t("projectmap.fact_model")}</dt><dd class="code">{node.model}</dd>{/if}
          {#if node.level !== "file"}<dt>{t("projectmap.fact_id")}</dt><dd class="code">{node.id}</dd>{/if}
        {/if}
      </dl>
      {#if files?.length}
        <h3>{t("projectmap.fact_files", files.length)}</h3>
        <ul class="files">{#each files as file (file.path)}<li><code>{file.path}</code><span class="muted">{formatBytes(file.size, language())}</span></li>{/each}</ul>
      {/if}
    </Tabs.Content>

    {#if node.decision}
      <Tabs.Content value="history" class="map-tab">
        {#if versions}
          <ol class="versions">
            {#each versions as version (version.version)}
              <li>
                <strong>{day(version.time)} · {author(version.author)}</strong>
                <span>{version.after?.status === "deleted" ? t("projectmap.version_ended") : (version.after?.text ?? "")}</span>
                {#if version.reason}<span class="muted">{version.reason}</span>{/if}
              </li>
            {/each}
          </ol>
        {:else}
          <p class="muted" role="status">{t("projects.reading")}</p>
        {/if}
      </Tabs.Content>
    {/if}
  </Tabs.Root>
</section>

<style>
  /* Under this width the card is below the map (components/ProjectMap.svelte): nothing to share. */
  @media (max-width: 70rem) {
    .node-card > :global(.splitter) {
      display: none;
    }
  }

  .node-card {
    position: relative; /* the edge one drags lies over its left border */
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    min-width: 0;
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    box-shadow: var(--shadow-1);
    animation: inspector-in var(--motion-base) var(--ease-standard) both;
  }

  @keyframes inspector-in {
    from {
      opacity: 0;
      transform: translateY(var(--motion-rise));
    }
  }

  header {
    display: flex;
    align-items: flex-start;
    gap: var(--space-1);
  }

  .who {
    flex: 1;
    min-width: 0;
  }

  h2 {
    margin: 0;
    outline: none;
    font-size: var(--text-md);
    line-height: var(--line-tight);
    overflow-wrap: anywhere;
  }

  h3 {
    margin: 0;
    font-size: var(--text-sm);
  }

  p {
    margin: 0;
  }

  .who p {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
    margin-top: var(--space-1);
  }

  .muted {
    color: var(--color-text-muted);
  }

  .small {
    font-size: var(--text-xs);
  }

  .badge {
    padding: 0 var(--space-2);
    border-radius: var(--radius-pill);
    background: var(--color-surface-raised);
  }

  .badge.stale {
    background: var(--color-warning-soft);
    color: var(--color-text);
  }

  .node-card :global(.icon-button) {
    display: inline-flex;
    flex: none;
    align-items: center;
    justify-content: center;
    width: var(--target);
    height: var(--target);
    border: 0;
    border-radius: var(--radius-md);
    background: none;
    color: var(--color-text-muted);
    cursor: pointer;
  }

  .node-card :global(.icon-button:hover) {
    background: var(--color-surface-raised);
    color: var(--color-text);
  }

  .node-card :global(.map-tabs) {
    display: flex;
    gap: var(--space-1);
    overflow-x: auto;
    border-bottom: 1px solid var(--color-border);
    scrollbar-width: none;
  }

  .node-card :global(.map-tabs button) {
    display: inline-flex;
    flex: none;
    align-items: center;
    gap: var(--space-1);
    min-height: var(--target);
    padding: 0 var(--space-3);
    border: 0;
    border-bottom: 2px solid transparent;
    background: none;
    color: var(--color-text-muted);
    font: inherit;
    font-weight: var(--weight-strong);
    cursor: pointer;
  }

  .node-card :global(.map-tabs button:focus-visible) {
    outline-offset: -2px; /* the row cuts what goes beyond it */
  }

  .node-card :global(.map-tabs button[data-state="active"]) {
    border-bottom-color: var(--color-accent);
    color: var(--color-accent-text);
  }

  .count {
    padding: 0 var(--space-1);
    border-radius: var(--radius-pill);
    background: var(--color-surface-raised);
    font-size: var(--text-xs);
  }

  .node-card :global(.map-tab[data-state="active"]) {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    padding-top: var(--space-3);
  }

  .summary {
    max-width: var(--measure);
    white-space: pre-line;
    overflow-wrap: anywhere;
  }

  .past {
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-warning-soft);
  }

  ul,
  ol {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .links button {
    display: grid;
    grid-template-columns: 1fr auto;
    gap: 0 var(--space-2);
    width: 100%;
    min-height: var(--target);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: none;
    color: inherit;
    font: inherit;
    text-align: left;
    cursor: pointer;
  }

  .links button:hover {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
  }

  .links strong {
    overflow-wrap: anywhere;
  }

  .links :global(.kind) {
    align-self: center;
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  .how {
    grid-column: 1 / -1;
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  dl {
    display: grid;
    grid-template-columns: auto 1fr;
    gap: var(--space-2) var(--space-4);
    margin: 0;
  }

  dt {
    color: var(--color-text-muted);
  }

  dd {
    min-width: 0;
    margin: 0;
    overflow-wrap: anywhere;
  }

  .code {
    font-family: var(--font-mono);
    font-size: var(--text-xs);
    line-height: 1.8;
  }

  .files li {
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    gap: 0 var(--space-2);
  }

  .files code {
    overflow-wrap: anywhere;
  }

  .versions li {
    display: flex;
    flex-direction: column;
    padding-left: var(--space-3);
    border-left: 2px solid var(--color-border);
  }
</style>
