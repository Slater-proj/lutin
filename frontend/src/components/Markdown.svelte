<script lang="ts">
  // An answer written in Markdown, drawn with real elements from the tree of lib/markdown.ts. Nothing here interprets HTML.
  import { t } from "../lib/messages";
  import { parseMarkdown, type Block, type Inline } from "../lib/markdown";
  import { highlight } from "../lib/highlight";
  import { sentenceBefore, siteOf, type WebSource } from "../lib/web_sources";
  import { worthOpening } from "../lib/creations";
  import { isDiagram } from "../lib/diagram";
  import Diagram from "./Diagram.svelte";
  import Formula from "./Formula.svelte";

  // `fresh`: the answer is being written; each block (a paragraph, a list, a code block) fades in once when it appears, never letter by letter.
  // `cites`: the numbered web pages of the answer; `oncite`: one of them was chosen, with the sentence it follows.
  let { source, fresh = false, cites, oncite, onbeside }: { source: string; fresh?: boolean; cites?: Map<number, WebSource>; oncite?: (source: WebSource, sentence: string) => void; onbeside?: (language: string, text: string) => void } = $props();

  const blocks = $derived(parseMarkdown(source));
  const canCopy = typeof navigator !== "undefined" && !!navigator.clipboard; // absent on a page served over plain HTTP from another machine
  let copied = $state("");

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

  async function copy(text: string): Promise<void> {
    try {
      await navigator.clipboard.writeText(text);
      copied = text;
      setTimeout(() => {
        if (copied === text) copied = "";
      }, 1500);
    } catch {
      copied = "";
    }
  }
</script>

{#snippet inline(nodes: Inline[])}
  <!-- On one line on purpose: a line break between two pieces would become a space inside a word. -->
  {#each nodes as node, index (index)}{#if node.kind === "text"}{node.text}{:else if node.kind === "code"}<code>{node.text}</code>{:else if node.kind === "strong"}<strong>{@render inline(node.children)}</strong>{:else if node.kind === "em"}<em>{@render inline(node.children)}</em>{:else if node.kind === "link"}<a href={node.href} target="_blank" rel="noopener noreferrer">{@render inline(node.children)}</a>{:else if node.kind === "math"}<Formula source={node.text} display={node.display} />{:else if node.kind === "cite"}{#if oncite && node.numbers.some((n) => cites?.has(n))}<span class="cites">{#each node.numbers as n, at (at)}{@const page = cites?.get(n)}{#if page}<button type="button" class="cite" title={page.title || siteOf(page.url)} aria-label={t("sources.cite", n, page.title || siteOf(page.url))} onclick={(event) => openCite(event, page)}>{n}</button>{/if}{/each}</span>{:else}{node.text}{/if}{/if}{/each}
{/snippet}

{#snippet code(node: Extract<Block, { kind: "code" }>)}
  <figure class="code">
    <figcaption>
      <span>{node.language || t("md.code")}</span>
      {#if onbeside && node.closed && worthOpening(node.language, node.text)}<button type="button" class="beside" onclick={() => onbeside(node.language, node.text)}>{t("creation.open_beside")}</button>{/if}
      {#if canCopy}<button type="button" onclick={() => copy(node.text)}>{copied === node.text ? t("md.copied") : t("md.copy")}</button>{/if}
    </figcaption>
    <!-- A long line makes this block scroll sideways: it takes the keyboard focus, so that the arrow keys can scroll it (WCAG 2.1.1). -->
    <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
    <pre tabindex="0"><code>{#each highlight(node.text, node.language) as run, at (at)}{#if run.kind === "plain"}{run.text}{:else}<span class={run.kind}>{run.text}</span>{/if}{/each}</code></pre>
  </figure>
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
          {#each node.items as item, at (at)}<li>{@render block(item)}</li>{/each}
        </ol>
      {:else}
        <ul>
          {#each node.items as item, at (at)}<li>{@render block(item)}</li>{/each}
        </ul>
      {/if}
    {:else if node.kind === "quote"}
      <blockquote>{@render block(node.children)}</blockquote>
    {:else if node.kind === "table"}
      <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
      <div class="table" tabindex="0">
        <table>
          <thead>
            <tr>{#each node.head as cell, at (at)}<th scope="col">{@render inline(cell)}</th>{/each}</tr>
          </thead>
          <tbody>
            {#each node.rows as row, at (at)}
              <tr>{#each row as cell, column (column)}<td>{@render inline(cell)}</td>{/each}</tr>
            {/each}
          </tbody>
        </table>
      </div>
    {:else if node.kind === "math"}
      <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
      <div class="math" tabindex="0"><Formula source={node.text} display /></div>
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

  .code {
    margin: 0;
    overflow: hidden;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-code-bg);
  }

  figcaption {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-2);
    padding: var(--space-1) var(--space-1) var(--space-1) var(--space-3);
    border-bottom: 1px solid var(--color-border);
    font-size: var(--text-xs);
    color: var(--color-text-muted);
  }

  figcaption button {
    min-height: 2rem;
    padding: 0 var(--space-3);
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--color-text-muted);
    cursor: pointer;
  }

  figcaption button:hover {
    background: var(--color-surface-raised);
    color: var(--color-text);
  }

  .comment { color: var(--color-syntax-comment); font-style: italic; }
  .string { color: var(--color-syntax-string); }
  .number, .literal { color: var(--color-syntax-number); }
  .keyword { color: var(--color-syntax-keyword); font-weight: 600; }

  pre {
    margin: 0;
    padding: var(--space-3);
    position: relative; /* the positioned texts inside (hidden for the eyes) scroll with it, never lengthen an outer area */
    overflow-x: auto;
    line-height: 1.45;
    tab-size: 4;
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

  .table,
  .math {
    position: relative; /* the positioned texts inside (hidden for the eyes) scroll with it, never lengthen an outer area */
    overflow-x: auto;
  }

  .math {
    text-align: center;
  }

  table {
    border-collapse: collapse;
    font-size: var(--text-sm);
  }

  th,
  td {
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border);
    text-align: left;
    vertical-align: top;
  }

  th {
    background: var(--color-surface-raised);
    font-weight: 600;
  }

  hr {
    width: 100%;
    margin: var(--space-1) 0;
    border: 0;
    border-top: 1px solid var(--color-border);
  }
</style>
