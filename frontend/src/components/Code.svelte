<script lang="ts">
  // A block of code of an answer: its language, a button to copy it, and its text in colours. The colours come after the text (lib/highlight.ts): line by line
  // while the answer is written, never moving anything, since a colour does not change the width of a letter of this font.
  import { untrack } from "svelte";
  import { t } from "../lib/messages";
  import { Colouring, grammarOf, MAX_LENGTH } from "../lib/highlight";

  // `whole`: nothing will be added to the code. `onbeside`: it can be opened as a creation (ADR 0062).
  let { text, language = "", whole = true, onbeside }: { text: string; language?: string; whole?: boolean; onbeside?: (language: string, text: string) => void } = $props();

  const canCopy = typeof navigator !== "undefined" && !!navigator.clipboard; // absent on a page served over plain HTTP from another machine
  let copied = $state(false);

  async function copy(): Promise<void> {
    try {
      await navigator.clipboard.writeText(text);
      copied = true;
      setTimeout(() => (copied = false), 1500);
    } catch {
      copied = false;
    }
  }

  const grammar = $derived(text.length > MAX_LENGTH ? null : grammarOf(language));
  let colouring = $state.raw<Colouring | null>(null);
  let turn = $state(0); // more lines have taken their colours

  $effect.pre(() => {
    const wanted = grammar;
    if (wanted === null) return;
    const work = new Colouring(wanted, () => untrack(() => (turn += 1)));
    colouring = work;
    return () => {
      colouring = null;
      work.close();
    };
  });

  $effect.pre(() => colouring?.write(text, whole));

  // A long file is folded: the page keeps one scroll, the one of the conversation. While it is written its last lines show, then its first ones.
  const FOLDED = 24; // lines
  let open = $state(false);
  const count = $derived(text.replace(/\n$/, "").split("\n").length);
  const long = $derived(count > FOLDED + 4);
  let figure = $state<HTMLElement | null>(null);

  function fold(): void {
    open = !open;
    if (!open) figure?.scrollIntoView({ block: "nearest" }); // the end of the code is gone from under the eyes: back to its start
  }

  const coloured = $derived.by(() => {
    void turn;
    return colouring?.shown(text) ?? { lines: [], rest: text };
  });
</script>

<figure class="code" bind:this={figure}>
  <figcaption>
    <span>{language || t("md.code")}</span>
    {#if onbeside}<button type="button" class="beside" onclick={() => onbeside(language, text)}>{t("creation.open_beside")}</button>{/if}
    {#if canCopy}<button type="button" onclick={copy}>{copied ? t("md.copied") : t("md.copy")}</button>{/if}
  </figcaption>
  <!-- A long line makes this block scroll sideways: it takes the keyboard focus, so that the arrow keys can scroll it (WCAG 2.1.1). -->
  <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
  <div class="view" class:folded={long && !open} class:growing={!whole}>
  <pre tabindex="0"><code>{#each coloured.lines as line, at (at)}{at ? "\n" : ""}{#each line as run, index (index)}{#if run.kind === "plain"}{run.text}{:else}<span class={run.kind}>{run.text}</span>{/if}{/each}{/each}{coloured.rest}</code></pre>
  </div>
  {#if long}<button type="button" class="fold" aria-expanded={open} onclick={fold}>{open ? t("md.fold") : t("md.unfold", count)}</button>{/if}
</figure>

<style>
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

  .beside {
    margin-left: auto;
  }

  .view.folded {
    display: flex;
    flex-direction: column;
    max-height: 26rem;
    overflow: hidden;
    -webkit-mask-image: linear-gradient(black calc(100% - 4rem), transparent);
    mask-image: linear-gradient(black calc(100% - 4rem), transparent);
  }

  .view.folded.growing {
    justify-content: flex-end;
    -webkit-mask-image: linear-gradient(transparent, black 4rem);
    mask-image: linear-gradient(transparent, black 4rem);
  }

  .view.folded pre {
    flex: none;
  }

  .fold {
    display: block;
    width: 100%;
    min-height: 2.25rem;
    border: 0;
    border-top: 1px solid var(--color-border);
    background: transparent;
    color: var(--color-accent-text);
    font: inherit;
    font-size: var(--text-sm);
    font-weight: var(--weight-strong);
    cursor: pointer;
  }

  .fold:hover {
    background: var(--color-surface-raised);
  }

  @media (pointer: coarse) {
    .fold {
      min-height: var(--target);
    }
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

  pre {
    margin: 0;
    padding: var(--space-3);
    position: relative; /* the positioned texts inside (hidden for the eyes) scroll with it, never lengthen an outer area */
    overflow-x: auto;
    line-height: 1.45;
    tab-size: 4;
  }

  .comment { color: var(--color-syntax-comment); font-style: italic; }
  .string { color: var(--color-syntax-string); }
  .number { color: var(--color-syntax-number); }
  .keyword { color: var(--color-syntax-keyword); font-weight: 600; }
  .function { color: var(--color-syntax-function); }
  .type { color: var(--color-syntax-type); }
  .inserted { color: var(--color-syntax-inserted); }
  .deleted { color: var(--color-syntax-deleted); }
</style>
