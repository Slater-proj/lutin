<script lang="ts">
  // « This time online » (or « this time here »): the next message alone goes to the other place. It is a switch, not a second « send »: what will happen is
  // read before the message leaves, and the button goes back to rest once it has.
  import { t } from "../lib/messages";
  import Icon from "./Icon.svelte";

  let { to, model, on = $bindable(false), disabled = false }: { to: "online" | "here"; model: string; on?: boolean; disabled?: boolean } = $props();
</script>

<button type="button" class="other-place" aria-pressed={on} {disabled} title={t(to === "online" ? "place.once_online_help" : "place.once_here_help", model)} onclick={() => (on = !on)}>
  <Icon name={to === "online" ? "cloud" : "models"} size={18} /><span class="words">{t(to === "online" ? "place.once_online" : "place.once_here")}</span>
</button>

<style>
  .other-place {
    display: inline-flex;
    flex: none;
    align-items: center;
    justify-content: center;
    gap: var(--space-1);
    min-width: var(--target);
    min-height: var(--target);
    padding: 0 var(--space-2);
    border: 1px solid transparent;
    border-radius: var(--radius-pill);
    background: transparent;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    cursor: pointer;
    transition:
      background-color var(--motion-fast) var(--ease-standard),
      color var(--motion-fast) var(--ease-standard);
  }

  .other-place:hover:not(:disabled) {
    background: var(--color-surface-raised);
    color: var(--color-text);
  }

  .other-place[aria-pressed="true"] {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
  }

  .other-place:disabled {
    opacity: 0.5;
    cursor: default;
  }

  /* At rest the drawing is enough; switched on, it says what the next message does. */
  .other-place:not([aria-pressed="true"]) .words {
    position: absolute;
    width: 1px;
    height: 1px;
    overflow: hidden;
    clip-path: inset(50%);
    white-space: nowrap;
  }

  @container (max-width: 34rem) {
    .words {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
      white-space: nowrap;
    }
  }
</style>
