<script lang="ts">
  // What a dictation is doing, above the field: it listens (time and loudness), it writes the words down, or why it cannot and what to do about it.
  import { clock, LONGEST_S, type createDictation } from "../lib/dictation.svelte";
  import { t, type MessageKey } from "../lib/messages";
  import Icon from "./Icon.svelte";

  let { dictation }: { dictation: ReturnType<typeof createDictation> } = $props();
  const listening = $derived(dictation.step === "recording");
  const PLACES: Partial<Record<NonNullable<typeof dictation.why>, [string, MessageKey][]>> = {
    nothing_hears: [["#/models/search", "voice.find_model"], ["#/extensions/addons", "voice.find_addon"]],
  };
</script>

<!-- the live region is always there: a text that comes with its region is not read by every screen reader -->
<p class="visually-hidden" role="status">{dictation.step === "recording" ? t("voice.listening") : dictation.step === "writing" ? t("voice.writing") : ""}</p>
{#if dictation.step !== "idle"}
  <div class="strip" class:listening role="group" aria-label={t("voice.dictation")}>
    {#if listening}
      <span class="dot" aria-hidden="true"></span>
      <span class="time">{clock(dictation.seconds)}<span class="visually-hidden">{" " + t("voice.of", clock(LONGEST_S))}</span></span>
      <span class="level" aria-hidden="true"><span style:width={Math.round(dictation.level * 100) + "%"}></span></span>
    {:else}
      <span class="busy" aria-hidden="true"><i></i><i></i><i></i></span>
      <span class="doing" aria-hidden="true">{t(dictation.step === "asking" ? "voice.asking" : "voice.writing")}</span>
    {/if}
    <button type="button" class="button quiet cancel" onclick={dictation.cancel}>{t("voice.cancel")}</button>
    {#if listening}<button type="button" class="button primary finish" onclick={dictation.press}>{t("voice.finish")}</button>{/if}
  </div>
{:else if dictation.why || dictation.problem}
  <div class="strip told" role="alert">
    <p>
      {dictation.why ? t(("voice.why." + dictation.why) as MessageKey) : dictation.problem}
      {#each PLACES[dictation.why ?? "silence"] ?? [] as [address, words] (address)}{" "}<a href={address}>{t(words)}</a>{/each}
    </p>
    <button type="button" class="close" onclick={dictation.close}><Icon name="close" size={16} /><span class="visually-hidden">{t("voice.close")}</span></button>
  </div>
{/if}

<style>
  .strip {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target);
    padding: var(--space-1) var(--space-1) var(--space-1) var(--space-3);
    border-radius: var(--radius-lg);
    background: var(--color-surface-raised);
    font-size: var(--text-sm);
  }

  .listening {
    background: var(--color-danger-soft);
  }

  .told {
    align-items: flex-start;
    background: var(--color-warning-soft);
  }

  .told p {
    flex: 1;
    min-width: 0;
    margin: 0;
    padding: var(--space-2) 0;
    overflow-wrap: anywhere;
  }

  .told a {
    display: inline-block;
    padding: var(--space-1) 0;
    margin-inline-end: var(--space-2);
  }

  .dot {
    flex: none;
    width: 10px;
    height: 10px;
    border-radius: var(--radius-pill);
    background: var(--color-danger);
    animation: beat var(--motion-working) ease-in-out infinite;
  }

  .time {
    font-variant-numeric: tabular-nums;
    font-weight: var(--weight-strong);
  }

  .level {
    flex: 1;
    min-width: 1rem;
    max-width: 10rem;
    height: 6px;
    border-radius: var(--radius-pill);
    background: color-mix(in srgb, var(--color-danger) 20%, transparent);
    overflow: hidden;
  }

  .level span {
    display: block;
    height: 100%;
    border-radius: inherit;
    background: var(--color-danger);
  }

  .doing {
    min-width: 0;
  }

  .cancel {
    margin-inline-start: auto;
  }

  .busy {
    display: inline-flex;
    flex: none;
    gap: 4px;
  }

  .busy i {
    width: 6px;
    height: 6px;
    border-radius: var(--radius-pill);
    background: var(--color-accent);
    animation: beat var(--motion-working) ease-in-out infinite;
  }

  .busy i:nth-child(2) {
    animation-delay: var(--motion-stagger);
  }

  .busy i:nth-child(3) {
    animation-delay: calc(2 * var(--motion-stagger));
  }

  @keyframes beat {
    50% {
      opacity: 0.35;
    }
  }

  .close {
    display: inline-flex;
    flex: none;
    align-items: center;
    justify-content: center;
    width: var(--target);
    height: var(--target);
    border: 0;
    border-radius: var(--radius-pill);
    background: transparent;
    color: inherit;
    cursor: pointer;
  }
</style>
