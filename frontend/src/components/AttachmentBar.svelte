<script lang="ts">
  // The button to attach a file or an image to the next message; AttachmentList.svelte shows what is attached.
  import Icon from "./Icon.svelte";
  import { t } from "../lib/messages";

  let { onadd, disabled = false }: { onadd: (files: File[]) => void; disabled?: boolean } = $props();
  let input = $state<HTMLInputElement | null>(null);

  function chosen(event: Event): void {
    const field = event.currentTarget as HTMLInputElement;
    onadd(Array.from(field.files ?? []));
    field.value = ""; // choosing the same file again must still fire a change
  }
</script>

<input id="file-input" class="visually-hidden" type="file" multiple tabindex="-1" aria-hidden="true" bind:this={input} onchange={chosen} />
<button type="button" class="attach" title={t("chat.attach")} {disabled} onclick={() => input?.click()}><Icon name="attach" /><span class="visually-hidden">{t("chat.attach")}</span></button>

<style>
  .attach {
    display: inline-flex;
    flex: none;
    align-items: center;
    justify-content: center;
    width: var(--target);
    height: var(--target);
    border: 0;
    border-radius: var(--radius-pill);
    background: transparent;
    color: var(--color-text-muted);
    cursor: pointer;
  }

  .attach:hover:not(:disabled) {
    background: var(--color-surface-raised);
    color: var(--color-text);
  }

  .attach:disabled {
    cursor: not-allowed;
    opacity: 0.4;
  }
</style>
