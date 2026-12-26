<script lang="ts">
  // A creation in the thread (ADR 0062): what the tool made, as one thing to open, instead of the text it was sent.
  import { t } from "../lib/messages";
  import Icon from "./Icon.svelte";

  let { made, open, onopen }: { made: { id: string; title: string; version: number }; open: boolean; onopen: (id: string) => void } = $props();
</script>

<button type="button" class="creation-card" aria-pressed={open} data-creation={made.id} onclick={() => onopen(made.id)}>
  <span class="mark"><Icon name="write" size={20} /></span>
  <span class="names"><span class="title">{made.title}</span><span class="about">{made.version === 1 ? t("creation.made") : t("creation.changed", made.version)}</span></span>
  <span class="go">{t(open ? "creation.is_open" : "creation.open")}<Icon name="right" size={16} /></span>
</button>

<style>
  .creation-card {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    width: 100%;
    min-height: 3.75rem;
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: linear-gradient(100deg, var(--color-accent-soft), var(--color-surface) 55%);
    color: var(--color-text);
    font: inherit;
    text-align: left;
    cursor: pointer;
    transition: border-color var(--motion-fast) var(--ease-standard);
  }

  .creation-card:hover,
  .creation-card[aria-pressed="true"] {
    border-color: var(--color-accent);
    box-shadow: var(--shadow-1);
  }

  .mark {
    display: inline-flex;
    flex: none;
    align-items: center;
    justify-content: center;
    width: 2.5rem;
    height: 2.5rem;
    border-radius: var(--radius-md);
    background: var(--color-accent);
    color: var(--color-on-accent);
  }

  .names {
    display: flex;
    flex: 1;
    flex-direction: column;
    min-width: 0;
  }

  .title {
    overflow: hidden;
    font-weight: var(--weight-strong);
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .about {
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  .go {
    display: inline-flex;
    flex: none;
    align-items: center;
    gap: var(--space-1);
    color: var(--color-accent-text);
    font-size: var(--text-sm);
  }
</style>
