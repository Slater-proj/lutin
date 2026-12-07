<script lang="ts">
  // A description of something in the store, kept to a few lines with a « Show more » for the rest. It says in which language it is written (`lang`), so that a browser
  // that translates pages offers to translate it.
  import { t } from "../lib/messages";

  let { text, lang = "", lines = 3 }: { text: string; lang?: string; lines?: number } = $props();

  let open = $state(false);
  // A text that fits the lines needs no button: about 90 characters make a line on a card.
  const long = $derived(text.length > lines * 90);
</script>

<div class="described">
  <p class="text" class:clamped={long && !open} lang={lang || undefined} style:--lines={lines}>{text}</p>
  {#if long}
    <button type="button" class="more" aria-expanded={open} onclick={() => (open = !open)}>{open ? t("store.less") : t("store.more")}</button>
  {/if}
</div>

<style>
  .described {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: var(--space-1);
    min-width: 0;
  }

  .text {
    margin: 0;
    overflow-wrap: anywhere;
    font-size: var(--text-sm);
  }

  .clamped {
    display: -webkit-box;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: var(--lines);
    line-clamp: var(--lines);
    overflow: hidden;
  }

  .more {
    min-height: var(--target);
    padding: 0 var(--space-1);
    border: 0;
    background: none;
    color: var(--color-accent-text);
    font: inherit;
    font-size: var(--text-sm);
    text-decoration: underline;
    cursor: pointer;
  }
</style>
