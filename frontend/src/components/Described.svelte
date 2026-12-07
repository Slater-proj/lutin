<script lang="ts">
  // A description of something in the store, kept to a few lines with a « Show more » for the rest. It says in which language it is written (`lang`): a browser that translates pages then offers
  // to translate it by itself, and when that language is not the one of the interface a « Translate » button appears. The button translates on the device when the browser can (nothing leaves
  // the machine); when it cannot, it says it asks the model, and does so only when pressed.
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { language, t } from "../lib/messages";
  import { chooseTranslation, deviceAvailability, deviceTranslate, type Choice } from "../lib/translate";

  let { text, lang = "", lines = 3 }: { text: string; lang?: string; lines?: number } = $props();

  const iface = language();
  let open = $state(false);
  // A text that fits the lines needs no button: about 90 characters make a line on a card.
  const long = $derived(text.length > lines * 90);

  let choice = $state<Choice>({ kind: "none" });
  let translated = $state("");
  let by = $state<"device" | "model">("device");
  let original = $state(false); // showing the original of a translated text
  let busy = $state(false);
  let problem = $state("");

  const shown = $derived(translated && !original ? translated : text);
  const shownLang = $derived(translated && !original ? iface : lang);

  async function translate(): Promise<void> {
    if (busy) return;
    busy = true;
    problem = "";
    try {
      if (choice.kind === "device") {
        try {
          translated = await deviceTranslate(text, lang, iface);
          by = "device";
        } catch {
          // the browser refused (no gesture, a pack that did not come): the model is the other way, and the page says so
          choice = { kind: "model" };
          problem = t("store.tr.device_failed");
        }
      } else {
        translated = (await api<{ text: string }>("POST", "/translate", { text, target: iface })).text;
        by = "model";
      }
      original = false;
    } catch (cause) {
      problem = t("store.tr.failed", cause instanceof ApiError && cause.message ? cause.message : t("error.unreachable"));
    }
    busy = false;
  }

  onMount(() => {
    if (!lang) return;
    // Asking the browser what it can do reads nothing from the network.
    void deviceAvailability(lang, iface).then((availability) => (choice = chooseTranslation(lang, iface, availability)));
  });
</script>

<div class="described">
  <p class="text" class:clamped={long && !open} lang={shownLang || undefined} style:--lines={lines}>{shown}</p>
  <div class="row">
    {#if long}
      <button type="button" class="more" aria-expanded={open} onclick={() => (open = !open)}>{open ? t("store.less") : t("store.more")}</button>
    {/if}
    {#if translated}
      <button type="button" class="more" aria-pressed={original} onclick={() => (original = !original)}>{original ? t("store.tr.show_translation") : t("store.tr.original")}</button>
      {#if !original}<span class="note">{by === "device" ? t("store.tr.by_device") : t("store.tr.by_model")}</span>{/if}
    {:else if choice.kind !== "none"}
      <button type="button" class="more" disabled={busy} title={choice.kind === "device" ? t("store.tr.device_help") : t("store.tr.model_help")} onclick={translate}>
        {busy ? t("store.tr.working") : choice.kind === "device" ? (choice.download ? t("store.tr.translate_download") : t("store.tr.translate")) : t("store.tr.translate_model")}
      </button>
    {/if}
  </div>
  {#if problem}<p class="note problem" role="alert">{problem}</p>{/if}
</div>

<style>
  .described {
    display: flex;
    flex-direction: column;
    align-items: flex-start;
    gap: var(--space-1);
    min-width: 0;
  }

  .text {
    margin: 0;
    overflow-wrap: anywhere;
    font-size: var(--text-sm);
  }

  .clamped {
    display: -webkit-box;
    -webkit-box-orient: vertical;
    -webkit-line-clamp: var(--lines);
    line-clamp: var(--lines);
    overflow: hidden;
  }

  .row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-1) var(--space-3);
  }

  .more {
    min-height: var(--target);
    padding: 0 var(--space-1);
    border: 0;
    background: none;
    color: var(--color-accent-text);
    font: inherit;
    font-size: var(--text-sm);
    text-decoration: underline;
    cursor: pointer;
  }

  .more:disabled {
    cursor: default;
    opacity: 0.7;
  }

  .note {
    margin: 0;
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  .problem {
    color: var(--color-danger);
  }
</style>
