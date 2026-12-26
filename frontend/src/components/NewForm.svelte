<script lang="ts">
  // A « new … » form folded behind its title: the list above it is the page, the form is a button away. With an empty list even the title is hidden, the
  // page explains itself and its button opens the form (EmptyGuide.svelte, `opened`); it opens by itself when `forceOpen` says so (a task being edited).
  // The form inside keeps its own heading for what the page says; the summary says it too, so the heading is not drawn twice.
  import { tick, type Snippet } from "svelte";

  let { title, empty, forceOpen = false, opened = $bindable(false), children }: { title: string; empty: boolean; forceOpen?: boolean; opened?: boolean; children: Snippet } = $props();

  // Only the title opens and folds it (the open state is drawn from `opened`, never read back from the browser): once a first item is added the form
  // folds again by itself, and so does it when the edit that forced it open ends.
  let box = $state<HTMLDetailsElement | null>(null);
  $effect(() => {
    void empty;
    opened = forceOpen;
  });

  // Opened by a press: the person types at once in its first field.
  $effect(() => {
    if (opened && !forceOpen) void tick().then(() => box?.querySelector<HTMLElement>("form input:not([type=checkbox], [type=radio]), form textarea")?.focus());
  });

  function toggle(event: MouseEvent): void {
    event.preventDefault(); // the details element would flip its own state; it is drawn from `opened`
    opened = !opened;
  }
</script>

<details class="newform" open={opened} hidden={empty && !opened} bind:this={box}>
  <summary onclick={toggle}>{title}</summary>
  {@render children()}
</details>

<style>
  .newform > summary {
    display: inline-flex;
    align-items: center;
    min-height: var(--target);
    padding: 0 var(--space-4);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-surface);
    color: var(--color-accent-text);
    font-weight: 600;
    cursor: pointer;
  }

  .newform[open] > summary {
    margin-bottom: var(--space-3);
    border-color: transparent;
    background: transparent;
    padding-left: 0;
  }

  .newform > :global(form) > :global(h3:first-child) {
    display: none; /* the summary above says it */
  }
</style>
