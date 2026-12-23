<script lang="ts">
  // The frame of a screen: its title, one line saying what it is for, its content, at the same widths everywhere (INTERFACE.md, « Layout and widths »).
  import type { Snippet } from "svelte";

  let { name, title, intro = "", aside, children }: {
    /** The class of the frame, by which the browser tests find the screen. */
    name: string;
    title: string;
    intro?: string;
    /** What sits at the end of the title's line: a choice, a button. */
    aside?: Snippet;
    children: Snippet;
  } = $props();
</script>

<div class={"screen " + name}>
  <header>
    <div class="title">
      <h1>{title}</h1>
      {@render aside?.()}
    </div>
    {#if intro}<p>{intro}</p>{/if}
  </header>
  {@render children()}
</div>

<style>
  .screen {
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
    width: 100%;
    max-width: var(--page-max);
    margin: 0 auto;
    padding: var(--space-5) var(--space-4) var(--space-6);
  }

  .title {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3);
  }

  h1 {
    font-size: var(--text-xl);
    line-height: var(--line-tight);
    letter-spacing: var(--tracking-tight);
  }

  p {
    margin-top: var(--space-1);
    color: var(--color-text-muted);
  }
</style>
