<script lang="ts">
  // Settings › General › Voice: the voice that reads the answers, one per language of Lutin, and its speed. Kept in this browser (lib/voices.ts).
  import { onDestroy, onMount } from "svelte";
  import { formatNumber, language, loadTexts, t, translate, type Language, type MessageKey } from "../lib/messages";
  import { readAloud, reader, stopReading, watchVoices } from "../lib/reader.svelte";
  import { canSpeak, codeOf, keepChoice, RATES, readChoice, voiceFor } from "../lib/voices";

  const LANGUAGES: readonly Language[] = language() === "fr" ? ["fr", "en"] : ["en", "fr"];
  let choice = $state(readChoice());
  onMount(watchVoices);
  onDestroy(stopReading);

  function keep(next: typeof choice): void {
    choice = next;
    keepChoice(next);
  }

  async function listen(lang: Language): Promise<void> {
    await loadTexts(lang);
    void readAloud("voice-" + lang, translate(lang, "voice.sample"));
  }
</script>

{#if !canSpeak() || !reader.voices.length}
  <p class="none">{t(canSpeak() ? "voice.none" : "voice.cannot")}</p>
{:else}
  <p class="help">{t("voice.help")}</p>
  {#each LANGUAGES as lang (lang)}
    {@const able = reader.voices.filter((voice) => codeOf(voice) === lang)}
    <div class="line">
      <label for={"voice-" + lang}>{t(("voice.of_language." + lang) as MessageKey)}</label>
      {#if able.length}
        <select id={"voice-" + lang} value={voiceFor(reader.voices, lang, choice)?.voiceURI} onchange={(event) => keep({ ...choice, voices: { ...choice.voices, [lang]: event.currentTarget.value } })}>
          {#each able as voice (voice.voiceURI)}<option value={voice.voiceURI}>{voice.name}</option>{/each}
        </select>
        <button type="button" class="button quiet" onclick={() => (reader.key === "voice-" + lang ? stopReading() : void listen(lang))}>{reader.key === "voice-" + lang ? t("voice.stop") : t("voice.listen")}<span class="visually-hidden">{" " + t(("voice.of_language." + lang) as MessageKey)}</span></button>
      {:else}
        <span class="none" id={"voice-" + lang}>{t("voice.none_of_language")}</span>
      {/if}
    </div>
  {/each}
  <div class="line">
    <label for="voice-rate">{t("voice.rate")}</label>
    <select id="voice-rate" value={String(choice.rate)} onchange={(event) => keep({ ...choice, rate: Number(event.currentTarget.value) })}>
      {#each RATES as rate (rate)}<option value={String(rate)}>{rate === 1 ? t("voice.rate_normal") : "× " + formatNumber(rate)}</option>{/each}
    </select>
  </div>
{/if}

<style>
  .line {
    display: grid;
    grid-template-columns: minmax(8rem, 12rem) minmax(0, 20rem) auto;
    align-items: center;
    justify-content: start;
    gap: var(--space-2) var(--space-3);
  }

  select {
    width: 100%;
    min-width: 0;
    min-height: var(--target);
  }

  .help,
  .none {
    margin: 0;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  @media (max-width: 40rem) {
    .line {
      grid-template-columns: minmax(0, 1fr) auto;
    }

    .line label {
      grid-column: 1 / -1;
    }
  }
</style>
