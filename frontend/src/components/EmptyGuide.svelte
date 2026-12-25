<script lang="ts" module>
  /** A ready-made start: one press fills the form that opens. */
  export type Start = { label: string; use: () => void };
</script>

<script lang="ts">
  // What a list with nothing in it shows: a picture, what it is for in one sentence, a few ready-made starts and one button. The form comes when it is
  // asked for (NewForm.svelte), instead of ten empty fields under a line that says « nothing yet ».
  import type { Snippet } from "svelte";
  import Icon, { type IconName } from "./Icon.svelte";
  import { t } from "../lib/messages";

  let { icon, text, mark = "", action = "", onaction, starts = [], children }: {
    icon: IconName;
    text: string;
    /** A class of its own on the sentence. */
    mark?: string;
    /** The button, when this session may add something. */
    action?: string;
    onaction?: () => void;
    starts?: readonly Start[];
    children?: Snippet;
  } = $props();
</script>

<div class="guide">
  <span class="picture" aria-hidden="true"><Icon name={icon} size={30} /></span>
  <p class={"said " + mark}>{text}</p>
  {#if action && starts.length}
    <ul aria-label={t("guide.starts")}>
      {#each starts as start (start.label)}
        <li><button type="button" class="start" onclick={() => { start.use(); onaction?.(); }}><Icon name="spark" size={16} /><span>{start.label}</span></button></li>
      {/each}
    </ul>
  {/if}
  {#if action}<button type="button" class="button primary" onclick={() => onaction?.()}>{action}</button>{/if}
  {@render children?.()}
</div>

<style>
  .guide {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--space-4);
    padding: var(--space-6) var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background:
      radial-gradient(28rem 14rem at 50% 0, color-mix(in srgb, var(--color-accent) 12%, transparent), transparent 75%),
      var(--color-surface);
    text-align: center;
    animation: guide-in var(--motion-base) var(--ease-standard) both;
  }

  .picture {
    display: grid;
    place-items: center;
    width: 4rem;
    height: 4rem;
    border: 1px solid color-mix(in srgb, var(--color-accent) 35%, transparent);
    border-radius: 50%;
    background: color-mix(in srgb, var(--color-accent) 14%, transparent);
    color: var(--color-accent-text);
  }

  .said {
    max-width: 32rem;
    margin: 0;
    font-size: var(--text-md);
    text-wrap: balance;
  }

  ul {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .start {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target);
    padding: 0 var(--space-4);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
    background: var(--color-bg);
    color: var(--color-text);
    font: inherit;
    font-size: var(--text-sm);
    cursor: pointer;
  }

  .start :global(.icon) {
    color: var(--color-accent-text);
  }

  .start:hover {
    border-color: var(--color-accent);
    background: var(--color-surface-raised);
  }

  @keyframes guide-in {
    from {
      opacity: 0;
      transform: translateY(var(--motion-rise));
    }
  }
</style>
