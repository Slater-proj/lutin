<script lang="ts">
  // What « Deep research » will do with the next message, and how far it goes.
  import { t } from "../lib/messages";
  import { DEPTHS, type Depth } from "../lib/research";

  let { depth = $bindable("normal"), offline = false }: { depth?: Depth; offline?: boolean } = $props();
</script>

<div class="deep-note">
  <p>{t(offline ? "research.note_offline" : "research.note")}</p>
  <div class="depths" role="radiogroup" aria-label={t("research.depth")}>
    {#each Object.entries(DEPTHS) as [name, limits] (name)}
      <label><input type="radio" name="research-depth" value={name} bind:group={depth} /><span>{t(`research.depth_${name as Depth}`)}<small>{t("research.depth_help", limits.pages, limits.minutes)}</small></span></label>
    {/each}
  </div>
</div>

<style>
  .deep-note {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--color-accent);
    border-radius: var(--radius-lg);
    background: linear-gradient(100deg, var(--color-accent-soft), var(--color-surface) 70%);
    font-size: var(--text-sm);
    animation: note-in var(--motion-base) var(--ease-standard);
  }

  @keyframes note-in {
    from {
      opacity: 0;
      transform: translateY(var(--motion-rise));
    }
  }

  p {
    margin: 0;
  }

  .depths {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: var(--space-2);
  }

  label {
    position: relative;
    display: flex;
    min-height: var(--target);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-surface);
    font-weight: var(--weight-strong);
    cursor: pointer;
  }

  label:hover,
  label:has(input:checked) {
    border-color: var(--color-accent);
  }

  label:has(input:checked) {
    background: var(--color-accent-soft);
  }

  label:has(input:focus-visible) {
    outline: 2px solid var(--color-focus);
    outline-offset: 2px;
  }

  input {
    position: absolute;
    opacity: 0;
    inset: 0;
    margin: 0;
    cursor: pointer;
  }

  small {
    display: block;
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    font-weight: 400;
  }

  label:has(input:checked) small {
    color: var(--color-text);
  }

  @media (max-width: 600px) {
    .depths {
      gap: var(--space-1);
    }

    label {
      padding: var(--space-2);
    }
  }
</style>
