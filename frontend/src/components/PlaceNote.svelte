<script lang="ts">
  // One line by the field: an online model was asked for and does not answer, why, and where that is settled.
  import { SETTLED_IN, type PlaceReason } from "../lib/answer_place";
  import { t, type MessageKey } from "../lib/messages";
  import { closeNote, isClosed } from "../lib/dock_notes.svelte";
  import CloseNote from "./CloseNote.svelte";
  import Icon from "./Icon.svelte";

  let { why, nowhere, conversation }: { why: Exclude<PlaceReason, "">; nowhere: boolean; conversation: string } = $props();
</script>

{#if !isClosed(conversation, "place", why)}
<p class="place-note" role="status">
  <Icon name={nowhere ? "cloud" : "models"} size={16} />
  <span>{t(nowhere ? "place.nowhere" : "place.instead")} {t(`place.why_${why}` as MessageKey)} <a href={SETTLED_IN[why]}>{t(`place.settle_${why}` as MessageKey)}</a></span>
  <CloseNote what={t("dock.place")} onclose={() => closeNote(conversation, "place", why)} />
</p>
{/if}

<style>
  .place-note {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    margin: 0;
    padding: 0 var(--space-2);
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .place-note :global(svg) {
    flex: none;
  }
</style>
