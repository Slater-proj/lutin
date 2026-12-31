<script lang="ts">
  // « Deep research » (ADR 0063): the next message becomes a question to look into, instead of a message to answer. A switch, as « This time online ».
  import { t } from "../lib/messages";
  import Icon from "./Icon.svelte";

  let { on = $bindable(false), disabled = false }: { on?: boolean; disabled?: boolean } = $props();

  function toggle(): void {
    on = !on;
    if (on) document.getElementById("message")?.focus(); // what is typed next is the question
  }
</script>

<button type="button" class="deep-switch" aria-pressed={on} {disabled} title={t("research.switch_help")} onclick={toggle}>
  <Icon name="research" size={18} /><span class="words">{t("research.switch")}</span>
</button>

<style>
  .deep-switch {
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
    transition: background-color var(--motion-fast) var(--ease-standard), color var(--motion-fast) var(--ease-standard);
  }

  .deep-switch:hover:not(:disabled) {
    background: var(--color-surface-raised);
    color: var(--color-text);
  }

  .deep-switch[aria-pressed="true"] {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
  }

  .deep-switch:disabled {
    opacity: 0.5;
    cursor: default;
  }

  @container (max-width: 40rem) {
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
