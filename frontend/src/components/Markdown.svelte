<script lang="ts">
  // An answer written in Markdown, drawn with real elements from the tree of lib/markdown.ts. Nothing here interprets HTML.
  import type { Snippet } from "svelte";
  import { t } from "../lib/messages";
  import Icon from "./Icon.svelte";
  import { parseMarkdown, type Block, type Inline } from "../lib/markdown";
  import { sentenceBefore, siteOf, type WebSource } from "../lib/web_sources";
  import { cutAtFiles, isNamed } from "../lib/named_files";
  import { worthOpening } from "../lib/creations";
  import { isDiagram } from "../lib/diagram";
  import Code from "./Code.svelte";
  import Diagram from "./Diagram.svelte";
  import Formula from "./Formula.svelte";

  // `fresh`: the answer is being written; each block (a paragraph, a list, a code block) fades in once when it appears, never letter by letter.
  // `cites`: the numbered web pages of the answer; `oncite`: one of them was chosen, with the sentence it follows.
  // `shown`: without `onfile`, the address that shows such a file in this browser (Lutin runs elsewhere, or in a container).
  // `onfile`: a file of this machine that the answer names was chosen; `files`: those the tools of the conversation read or wrote.
  let { source, fresh = false, cites, oncite, onbeside, onfile, shown, files }: { onfile?: (path: string) => void; shown?: ((path: string) => string) | undefined; files?: ReadonlySet<string>; source: string; fresh?: boolean; cites?: Map<number, WebSource>; oncite?: (source: WebSource, sentence: string) => void; onbeside?: (language: string, text: string) => void } = $props();

  const blocks = $derived(parseMarkdown(source));

  function openCite(event: MouseEvent, page: WebSource): void {
    const button = event.currentTarget as HTMLElement;
    const line = button.closest("p, li, td, th, h3, h4, h5, blockquote");
    let said = "";
    if (line) {
      const range = document.createRange();
      range.setStart(line, 0);
      range.setEndBefore(button.closest(".cites") ?? button);
      said = sentenceBefore(range.toString());
    }
    oncite?.(page, said);
  }
</script>

{#snippet inline(nodes: Inline[], linked = false)}
  <!-- On one line on purpose: a line break between two pieces would become a space inside a word. -->
  {#each nodes as node, index (index)}{#if node.kind === "text"}{#if (onfile || shown) && !linked}{#each cutAtFiles(node.text, files) as part, at (at)}{#if part.file}{@render named(part.text, asText, part.text)}{:else}{part.text}{/if}{/each}{:else}{node.text}{/if}{:else if node.kind === "code"}{#if (onfile || shown) && !linked && isNamed(node.text, files)}{@render named(node.text, asCode, node.text)}{:else}<code>{node.text}</code>{/if}{:else if node.kind === "file"}{#if onfile || shown}{@render named(node.path, plainly, node.children)}{:else}<span title={node.path}>{@render plainly(node.children)}</span>{/if}{:else if node.kind === "strong"}<strong>{@render inline(node.children, linked)}</strong>{:else if node.kind === "em"}<em>{@render inline(node.children, linked)}</em>{:else if node.kind === "link"}<a href={node.href} target="_blank" rel="noopener noreferrer">{@render inline(node.children, true)}</a>{:else if node.kind === "math"}<Formula source={node.text} display={node.display} />{:else if node.kind === "cite"}{#if oncite && node.numbers.some((n) => cites?.has(n))}<span class="cites">{#each node.numbers as n, at (at)}{@const page = cites?.get(n)}{#if page}<button type="button" class="cite" title={page.title || siteOf(page.url)} aria-label={t("sources.cite", n, page.title || siteOf(page.url))} onclick={(event) => openCite(event, page)}>{n}</button>{/if}{/each}</span>{:else}{node.text}{/if}{/if}{/each}
{/snippet}

{#snippet named<T>(path: string, drawn: Snippet<[T]>, what: T)}{#if onfile}<button type="button" class="named" title={t("thread.open_file", path)} onclick={() => onfile(path)}>{@render drawn(what)}</button>{:else if shown}<a class="named" href={shown(path)} target="_blank" rel="noopener" title={t("thread.open_file", path)}>{@render drawn(what)}</a>{/if}{/snippet}
{#snippet asText(text: string)}{text}{/snippet}
{#snippet asCode(text: string)}<code>{text}</code>{/snippet}

{#snippet plainly(nodes: Inline[])}
  {#each nodes as node, index (index)}{#if "children" in node}{@render plainly(node.children)}{:else if node.kind === "code"}<code>{node.text}</code>{:else}{node.text}{/if}{/each}
{/snippet}

{#snippet code(node: Extract<Block, { kind: "code" }>)}
  <Code text={node.text} language={node.language} whole={node.closed || !fresh} onbeside={node.closed && worthOpening(node.language, node.text) ? onbeside : undefined} />
{/snippet}

{#snippet line(item: Block[], tick: boolean | null)}
  {#if tick === null}<li>{@render block(item)}</li>
  {:else}<li class="task"><span class="tick" class:done={tick} role="img" aria-label={t(tick ? "chat.task_done" : "chat.task_todo")}>{#if tick}<Icon name="check" size={12} />{/if}</span><div>{@render block(item)}</div></li>{/if}
{/snippet}

{#snippet block(nodes: Block[])}
  {#each nodes as node, index (index)}
    {#if node.kind === "paragraph"}
      <p>{@render inline(node.children)}</p>
    {:else if node.kind === "heading"}
      <!-- An answer never owns the outline of the page: its headings start at level 3, under the name of who speaks. -->
      {#if node.level === 1}<h3 class="h1">{@render inline(node.children)}</h3>
      {:else if node.level === 2}<h4 class="h2">{@render inline(node.children)}</h4>
      {:else}<h5 class="h3">{@render inline(node.children)}</h5>{/if}
    {:else if node.kind === "code"}
      <!-- A diagram is drawn once its block is whole; while it is being written, and when it cannot be drawn, it is the code it is made of. -->
      {#if node.closed && isDiagram(node.language)}
        <Diagram source={node.text}>{@render code(node)}</Diagram>
      {:else}
        {@render code(node)}
      {/if}
    {:else if node.kind === "list"}
      {#if node.ordered}
        <ol start={node.start}>
          {#each node.items as item, at (at)}{@render line(item, node.ticks?.[at] ?? null)}{/each}
        </ol>
      {:else}
        <ul>
          {#each node.items as item, at (at)}{@render line(item, node.ticks?.[at] ?? null)}{/each}
        </ul>
      {/if}
    {:else if node.kind === "quote"}
      <blockquote>{@render block(node.children)}</blockquote>
    {:else if node.kind === "table"}
      <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
      <div class="table" tabindex="0">
        <table>
          <thead>
            <tr>{#each node.head as cell, at (at)}<th scope="col" class={node.align?.[at]}>{@render inline(cell)}</th>{/each}</tr>
          </thead>
          <tbody>
            {#each node.rows as row, at (at)}
              <tr>{#each row as cell, column (column)}<td class={node.align?.[column]}>{@render inline(cell)}</td>{/each}</tr>
            {/each}
          </tbody>
        </table>
      </div>
    {:else if node.kind === "math"}
      <Formula source={node.text} display />
    {:else if node.kind === "rule"}
      <hr />
    {/if}
  {/each}
{/snippet}

<div class="markdown" class:fresh>{@render block(blocks)}</div>

<style>
  .markdown {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    min-width: 0;
    overflow-wrap: anywhere;
  }

  p {
    white-space: pre-line;
  }

  /* A file the answer names: reads as a link, in the line. */
  .named {
    display: inline;
    margin: 0;
    padding: 0;
    border: 0;
    background: none;
    color: var(--color-accent-text);
    font: inherit;
    text-align: start;
    text-decoration: underline;
    text-decoration-thickness: 1px;
    text-underline-offset: 0.2em;
    cursor: pointer;
    overflow-wrap: anywhere;
  }

  .named:hover {
    text-decoration-thickness: 2px;
  }

  .named code {
    color: inherit;
  }

  .cites {
    white-space: nowrap;
  }

  /* The number of a source: small and quiet in the line, yet a real target (24 px, WCAG 2.5.8) thanks to what surrounds it. */
  .cite {
    position: relative;
    min-width: 1.25rem;
    margin: 0 0 0 0.15em;
    padding: 0 0.3em;
    border: 0;
    border-radius: var(--radius-pill);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    font: inherit;
    font-size: 0.72em;
    font-weight: 650;
    line-height: 1.55;
    vertical-align: 0.25em;
    cursor: pointer;
  }

  .cite::after {
    content: "";
    position: absolute;
    inset: -0.35rem -0.1rem;
  }

  .cite:hover {
    background: var(--color-accent);
    color: var(--color-on-accent);
  }

  /* A block of an answer being written arrives with a short fade: only its opacity changes, and only once (the block that grows keeps its place). */
  .fresh > :global(*) {
    animation: chunk-in var(--motion-base) var(--ease-standard);
  }

  @keyframes chunk-in {
    from {
      opacity: 0;
    }
  }

  .h1,
  .h2,
  .h3 {
    margin: var(--space-2) 0 0;
    font-weight: 650;
    line-height: 1.3;
  }

  .h1 {
    font-size: var(--text-lg);
  }

  .h2 {
    font-size: 1.1rem;
  }

  .h3 {
    font-size: var(--text-md);
  }

  ul,
  ol {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    margin: 0;
    padding-left: var(--space-5);
  }

  ul {
    list-style-type: disc;
  }

  ul ul {
    list-style-type: circle;
  }

  li > :global(* + *) {
    margin-top: var(--space-1);
  }

  li::marker {
    color: var(--color-text-muted);
  }

  :not(pre) > code {
    padding: 0.1em 0.35em;
    border-radius: var(--radius-sm);
    background: var(--color-code-bg);
    font-size: 0.9em;
  }

  /* a line to tick: its own box instead of the bullet; it says what the model wrote, it is not a control */
  .task {
    display: flex;
    gap: var(--space-2);
    margin-left: calc(-1 * var(--space-5) + var(--space-1));
    list-style: none;
  }

  .task > div {
    flex: 1;
    min-width: 0;
    margin-top: 0;
  }

  .tick {
    display: inline-grid;
    flex: none;
    place-items: center;
    width: 1.1rem;
    height: 1.1rem;
    margin-top: 0.25rem;
    border: 1px solid var(--color-border-strong);
    border-radius: 4px;
  }

  .tick.done {
    border-color: var(--color-accent);
    background: var(--color-accent);
    color: var(--color-on-accent);
  }

  blockquote {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin: 0;
    padding: var(--space-1) 0 var(--space-1) var(--space-4);
    border-left: 3px solid var(--color-border-strong);
    color: var(--color-text-muted);
  }

  .table {
    position: relative; /* the positioned texts inside (hidden for the eyes) scroll with it, never lengthen an outer area */
    overflow-x: auto;
    overflow-wrap: break-word; /* a column is never narrower than its longest word or number: the table scrolls instead of cutting them */
  }

  .table :global(a) {
    overflow-wrap: anywhere; /* an address is not a word: it does not take the room of the other columns */
  }

  table {
    border-collapse: collapse;
    font-size: var(--text-sm);
  }

  th,
  td {
    min-width: 6.5rem;
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border);
    text-align: left;
    vertical-align: top;
  }

  th {
    background: var(--color-surface-raised);
    font-weight: 600;
  }

  .center {
    text-align: center;
  }

  .right {
    text-align: right;
    font-variant-numeric: tabular-nums;
  }

  hr {
    width: 100%;
    margin: var(--space-1) 0;
    border: 0;
    border-top: 1px solid var(--color-border);
  }
</style>
