<script lang="ts">
  // The microphone, at the end of the field: starts a dictation, or ends it. It costs no room in the row of the choices, already full on a phone.
  import type { createDictation } from "../lib/dictation.svelte";
  import { t } from "../lib/messages";
  import Icon from "./Icon.svelte";

  let { dictation }: { dictation: ReturnType<typeof createDictation> } = $props();
  const listening = $derived(dictation.step === "recording");
  const words = $derived(listening ? t("voice.finish_long") : t("voice.dictate"));
</script>

<button type="button" class="dictate" class:listening title={words} aria-disabled={dictation.step === "asking" || dictation.step === "writing"} onclick={dictation.press}><Icon name={listening ? "stop" : "mic"} /><span class="visually-hidden">{words}</span></button>

<style>
  .dictate {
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

  .dictate:hover {
    background: var(--color-surface-raised);
    color: var(--color-text);
  }

  .dictate.listening {
    background: var(--color-danger-soft);
    color: var(--color-danger);
  }

  .dictate[aria-disabled="true"] {
    opacity: 0.4;
    cursor: progress;
  }
</style>
