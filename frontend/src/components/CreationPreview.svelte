<script lang="ts">
  // The picture of a creation on its card: a sheet of paper, a small window, a few boxes or some lines of code, drawn from what lib/creation_preview.ts
  // reads. Decorative (the card says the title and the kind in words), and plain elements only: no frame, no script, no picture is loaded.
  import type { CreationKind } from "../lib/creations";
  import { KIND_ICON } from "../lib/creations";
  import { previewOf } from "../lib/creation_preview";
  import Icon from "./Icon.svelte";

  let { kind, start, title }: { kind: CreationKind; start: string; title: string } = $props();
  const picture = $derived(previewOf(kind, start, title));
  const bare = $derived(!picture.lines.length && !picture.boxes.length && !picture.code.some((line) => line.length));
</script>

<div class={"stage " + kind} aria-hidden="true">
  {#if bare}
    <span class="alone"><Icon name={KIND_ICON[kind]} size={40} /></span>
  {:else if kind === "diagram"}
    <div class="boxes" class:slices={picture.boxes[0].share !== null}>
      {#each picture.boxes as box, at (at)}
        {#if box.share !== null}<span class="slice" style:--share={Math.max(0.04, box.share)}><span class="name">{box.label}</span><i></i></span>
        {:else}{#if at}<i class="link"></i>{/if}<span class="box">{box.label}</span>{/if}
      {/each}
    </div>
  {:else}
    <div class="sheet" class:tinted={picture.paper} style:--paper={picture.paper?.background} style:--ink={picture.paper?.ink} style:--lead={picture.paper?.accent} style:--on-lead={picture.paper?.onAccent}>
      {#if kind === "page"}<div class="bar"><i></i><i></i><i></i></div>{/if}
      {#if kind === "code"}
        <div class="code">{#each picture.code as line, at (at)}<span class="number">{at + 1}</span><span class="line">{#each line as piece, place (place)}<span class={piece.tone}>{piece.text}</span>{/each}</span>{/each}</div>
      {:else}
        <div class="written">
          {#each picture.lines as line, at (at)}
            {#if line.kind === "row"}<span class="row">{#each line.cells as cell, place (place)}<span>{cell}</span>{/each}</span>
            {:else if line.kind === "picture"}<span class="image"></span>
            {:else if line.kind === "tick"}<span class="tick" class:done={line.done}>{line.text}</span>
            {:else}<span class={line.kind === "button" ? "press" : line.kind}>{line.text}</span>{/if}
          {/each}
        </div>
      {/if}
    </div>
  {/if}
</div>

<style>
  /* The table the sheet lies on, in the colour of its kind. */
  .stage {
    --kind: var(--color-memory);
    position: relative;
    display: flex;
    justify-content: center;
    height: 10rem;
    padding: var(--space-4) var(--space-5) 0;
    overflow: hidden;
    background: linear-gradient(160deg, color-mix(in oklab, var(--kind) 20%, var(--color-surface-raised)), color-mix(in oklab, var(--kind) 6%, var(--color-surface-raised)));
    color: var(--color-text);
    line-height: 1.45;
    user-select: none;
  }

  .page {
    --kind: var(--color-file);
  }

  .diagram {
    --kind: var(--color-decision);
  }

  .code {
    --kind: var(--color-conversation);
  }

  .document {
    --kind: var(--color-memory);
  }

  .alone {
    align-self: center;
    margin-bottom: var(--space-4);
    color: var(--kind);
  }

  .sheet {
    width: 100%;
    overflow: hidden;
    border: 1px solid color-mix(in srgb, var(--color-text) 10%, transparent);
    border-bottom: 0;
    border-radius: var(--radius-md) var(--radius-md) 0 0;
    background: var(--color-surface);
    box-shadow: var(--shadow-2);
    transition: transform var(--motion-base) var(--ease-standard);
  }

  /* the card is pointed at: the sheet comes out a little (never when movements are reduced: a transform is not among what may change then) */
  :global(.card:hover) .sheet,
  :global(.card a:focus-visible) .sheet {
    transform: translateY(calc(-1 * var(--motion-rise)));
  }

  .written {
    display: flex;
    flex-direction: column;
    gap: 0.3rem;
    padding: var(--space-3) var(--space-4) 0;
    font-size: 0.65rem;
    overflow-wrap: anywhere;
  }

  .written > :global(*) {
    flex: none;
  }

  .title {
    font-size: 0.85rem;
    font-weight: 700;
    line-height: 1.25;
    letter-spacing: var(--tracking-tight);
  }

  .text,
  .item,
  .quote,
  .tick {
    display: -webkit-box;
    overflow: hidden;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: 3;
    line-clamp: 3;
    color: var(--color-text-muted);
  }

  .item,
  .tick {
    position: relative;
    padding-left: 0.9rem;
  }

  .item::before,
  .tick::before {
    content: "";
    position: absolute;
    top: 0.4em;
    left: 0.15rem;
    width: 0.28rem;
    height: 0.28rem;
    border-radius: 50%;
    background: var(--kind);
  }

  .tick::before {
    top: 0.25em;
    left: 0;
    width: 0.55rem;
    height: 0.55rem;
    border: 1px solid var(--kind);
    border-radius: 2px;
    background: transparent;
  }

  .tick.done::before {
    background: var(--kind);
  }

  .quote {
    padding-left: 0.6rem;
    border-left: 2px solid var(--kind);
    font-style: italic;
  }

  .row {
    display: grid;
    grid-auto-columns: minmax(0, 1fr);
    grid-auto-flow: column;
    border-bottom: 1px solid var(--color-border);
    color: var(--color-text-muted);
  }

  .row span {
    overflow: hidden;
    padding: 0.1rem 0.2rem;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .bar {
    display: flex;
    gap: 0.25rem;
    padding: 0.35rem 0.5rem;
    border-bottom: 1px solid var(--color-border);
    background: var(--color-surface-raised);
  }

  .bar i {
    width: 0.4rem;
    height: 0.4rem;
    border-radius: 50%;
    background: color-mix(in srgb, var(--color-text-muted) 55%, transparent);
  }

  .page .written {
    align-items: center;
    min-height: 100%;
    text-align: center;
  }

  .page .title {
    font-size: 1rem;
  }

  .page .item,
  .page .row,
  .page .field {
    align-self: stretch;
    text-align: left;
  }

  .press {
    max-width: 100%;
    padding: 0.2rem 0.75rem;
    overflow: hidden;
    border-radius: var(--radius-pill);
    background: var(--kind);
    color: var(--color-surface);
    font-weight: 600;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .field {
    min-height: 1.35rem;
    padding: 0.15rem 0.5rem;
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-sm);
    color: var(--color-text-muted);
  }

  .image {
    align-self: stretch;
    height: 2.5rem;
    border-radius: var(--radius-sm);
    background: linear-gradient(135deg, color-mix(in oklab, var(--kind) 45%, transparent), color-mix(in oklab, var(--kind) 15%, transparent));
  }

  /* a page that says its colours is drawn in them */
  .tinted .written {
    background: var(--paper);
    color: var(--ink);
  }

  .tinted :is(.text, .item, .row, .field, .quote) {
    color: color-mix(in srgb, var(--ink) 78%, var(--paper));
  }

  .tinted .press {
    background: var(--lead);
    color: var(--on-lead);
  }

  .tinted :is(.item::before) {
    background: var(--lead);
  }

  .tinted .row,
  .tinted .field {
    border-color: color-mix(in srgb, var(--ink) 25%, transparent);
  }

  .tinted .image {
    background: linear-gradient(135deg, var(--lead), color-mix(in srgb, var(--lead) 35%, var(--paper)));
  }

  .code .sheet {
    background: var(--color-code-bg);
  }

  div.code:not(.stage) {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    column-gap: 0.6rem;
    padding: var(--space-3) var(--space-3) 0;
    font-family: var(--font-mono);
    font-size: 0.65rem;
    line-height: 1.6;
  }

  .number {
    color: var(--color-text-muted);
    opacity: 0.6;
    text-align: right;
  }

  .line {
    overflow: hidden;
    white-space: pre;
  }

  .line .number {
    color: var(--color-syntax-number);
    opacity: 1;
  }

  .comment {
    color: var(--color-syntax-comment);
  }

  .string {
    color: var(--color-syntax-string);
  }

  .keyword {
    color: var(--color-syntax-keyword);
  }

  .boxes {
    display: flex;
    flex-direction: column;
    align-items: center;
    width: 100%;
    margin-top: calc(-1 * var(--space-1));
    font-size: 0.65rem;
  }

  .box {
    flex: none;
    max-width: 100%;
    padding: 0.2rem 0.8rem;
    overflow: hidden;
    border: 1px solid var(--kind);
    border-radius: var(--radius-sm);
    background: var(--color-surface);
    box-shadow: var(--shadow-1);
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .box:nth-of-type(even) {
    border-radius: var(--radius-pill);
  }

  .link {
    flex: none;
    width: 1px;
    height: 0.7rem;
    background: var(--kind);
  }

  .slices {
    gap: 0.4rem;
    align-items: stretch;
    padding: var(--space-2);
  }

  .slice {
    display: grid;
    gap: 0.1rem;
  }

  .slice .name {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .slice i {
    width: calc(var(--share) * 100%);
    height: 0.5rem;
    border-radius: var(--radius-pill);
    background: var(--kind);
  }
</style>
