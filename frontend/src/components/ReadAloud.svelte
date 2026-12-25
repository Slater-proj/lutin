<script lang="ts">
  // « Read aloud » under an answer: starts, pauses, goes on, stops. Not shown on a device without a voice of its own (Settings › General says why).
  import { onMount, tick } from "svelte";
  import { t } from "../lib/messages";
  import { pauseReading, readAloud, reader, resumeReading, stopReading, watchVoices } from "../lib/reader.svelte";
  import Icon from "./Icon.svelte";

  let { id, text }: { id: string; text: string } = $props();
  const now = $derived(reader.key === id ? reader.state : "");
  const words = $derived(now === "reading" ? t("voice.pause") : now === "paused" ? t("voice.resume") : t("voice.read"));
  let main = $state<HTMLButtonElement | null>(null);
  onMount(watchVoices);

  function press(): void {
    if (now === "reading") pauseReading();
    else if (now === "paused") resumeReading();
    else void readAloud(id, text);
  }

  async function stop(): Promise<void> {
    stopReading();
    await tick();
    main?.focus(); // « Stop » goes away: whoever uses the keyboard stays there
  }
</script>

{#if reader.voices.length}
  <button type="button" class="quiet-action read" class:on={now !== ""} bind:this={main} onclick={press}><Icon name={now === "reading" ? "pause" : now === "paused" ? "play" : "aloud"} size={16} />{words}</button>
  {#if now}
    <button type="button" class="quiet-action read-stop" onclick={stop}><Icon name="stop" size={14} />{t("voice.stop")}</button>
    <a class="read-choice" href="#/settings/general">{t("voice.choose")}</a>
    {#if reader.other}<span class="read-note" role="status">{t("voice.other", reader.other)}</span>{/if}
  {:else if reader.failed === id}<span class="read-note" role="status">{t("voice.failed")}</span>{/if}
{/if}

<style>
  /* Drawn as small as the actions beside them, and touched on 44 px: the area goes over the edge of the drawing. */
  .read,
  .read-stop,
  .read-choice {
    position: relative;
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
  }

  .read::after,
  .read-stop::after,
  .read-choice::after {
    position: absolute;
    inset: 50% 0 auto;
    height: var(--target);
    translate: 0 -50%;
    content: "";
  }

  .read.on {
    border-color: var(--color-accent);
    color: var(--color-accent-text);
  }

  .read-choice {
    min-height: 2rem;
    padding: 0 var(--space-1);
    font-size: var(--text-xs);
  }

  .read-note {
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }
</style>
