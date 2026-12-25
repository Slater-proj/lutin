<script lang="ts">
  // A « new … » form folded behind its title once the list above it has something in it: the list is the page, the form is a button away. With
  // an empty list the form is open (it is the one thing to do), and it opens by itself when `forceOpen` says so (a task being edited). The form
  // inside keeps its own heading for what the page says; the summary says it too, so the heading is not drawn twice.
  import type { Snippet } from "svelte";

  let { title, empty, forceOpen = false, children }: { title: string; empty: boolean; forceOpen?: boolean; children: Snippet } = $props();

  // Only the title opens and folds it (the open state is drawn from `opened`, never read back from the browser): once a first item is added the form
  // folds again by itself, and so does it when the edit that forced it open ends.
  let opened = $state(false);
  $effect(() => {
    opened = forceOpen;
  });

  function toggle(event: MouseEvent): void {
    event.preventDefault(); // the details element would flip its own state; it is drawn from `opened`
    if (!empty) opened = !opened;
  }
</script>

<details class="newform" open={opened || empty}>
  <summary class:fixed={empty} tabindex={empty ? -1 : undefined} onclick={toggle}>{title}</summary>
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

  /* an empty list: the form cannot be folded, so its title is a title, without the angle that says it can */
  .newform > summary.fixed {
    cursor: default;
  }

  .newform > summary.fixed::before {
    display: none;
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
