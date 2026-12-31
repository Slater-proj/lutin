<script lang="ts">
  // A formula of an answer. Its source is shown until what draws formulas is here (lib/math.ts), and for good when the formula cannot be read.
  import type { Attachment } from "svelte/attachments";
  import { inTurn, loadMath, mathNow } from "../lib/math";

  // `display`: on lines of its own, in a box that scrolls sideways when the formula is wider than the answer.
  let { source, display = false }: { source: string; display?: boolean } = $props();

  let draw = $state.raw(mathNow());
  if (!mathNow()) void loadMath().then((ready) => (draw = ready));
  let drawn = $state.raw<Element | null>(null);
  $effect.pre(() => {
    const [make, tex, block] = [draw, source, display];
    if (make) return inTurn(() => (drawn = make(tex, block)));
  });

  let wide = $state(false); // a formula inside a sentence breaks between its terms; one term wider than the line gets a box of its own

  function put(element: Element): Attachment<HTMLElement> {
    return (host) => {
      host.replaceChildren(element);
      const line = host.closest("p, li, td, th, h3, h4, h5, .markdown");
      if (display || !line) return;
      const watcher = new ResizeObserver(() => {
        wide = [...host.querySelectorAll<HTMLElement>(".katex-base")].some((term) => term.offsetWidth > line.clientWidth);
      });
      watcher.observe(line);
      return () => watcher.disconnect();
    };
  }
</script>

{#snippet formula()}{#if drawn}<!-- svelte-ignore a11y_no_noninteractive_tabindex --><span class="formula" class:wide tabindex={wide ? 0 : undefined} {@attach put(drawn)}></span>{:else}<code class="formula-source">{source.trim()}</code>{/if}{/snippet}

<!-- A long formula makes this box scroll sideways: it takes the keyboard focus, so that the arrow keys can scroll it (WCAG 2.1.1). -->
<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
{#if display}<span class="display" tabindex="0">{@render formula()}</span>{:else}{@render formula()}{/if}

<style>
  .display,
  .wide {
    position: relative; /* the positioned texts inside (hidden for the eyes) scroll with it, never lengthen an outer area */
    max-width: 100%;
    overflow: auto hidden;
  }

  .display {
    display: block;
    padding: var(--space-1) 0; /* what stands out of the line, above and below, is not cut */
    text-align: center;
  }

  .wide {
    display: inline-block;
    vertical-align: middle;
  }

  .formula {
    position: relative;
  }

  .formula :global(.katex-display) {
    margin: 0;
  }

  .formula-source {
    padding: 0.1em 0.35em;
    border-radius: var(--radius-sm);
    background: var(--color-code-bg);
    font-size: 0.9em;
  }
</style>
