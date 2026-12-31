<script lang="ts">
  // The « × » of what stands over the field. The focus goes on to the field: the button leaves with its note.
  import { t } from "../lib/messages";
  import Icon from "./Icon.svelte";

  let { what, onclose }: { what: string; onclose: () => void } = $props();

  function close(): void {
    onclose();
    document.querySelector<HTMLElement>("#message")?.focus({ preventScroll: true });
  }
</script>

<button type="button" class="close-note" title={t("dock.close")} onclick={close}><Icon name="close" size={16} /><span class="visually-hidden">{t("dock.close_what", what)}</span></button>

<style>
  .close-note {
    display: inline-flex;
    flex: none;
    align-items: center;
    justify-content: center;
    width: 2rem;
    height: 2rem;
    margin-left: auto;
    padding: 0;
    border: 0;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--color-text-muted);
    cursor: pointer;
  }

  .close-note:hover {
    background: var(--color-surface-raised);
    color: var(--color-text);
  }

  @media (pointer: coarse) {
    .close-note {
      width: var(--target);
      height: var(--target);
    }
  }
</style>
