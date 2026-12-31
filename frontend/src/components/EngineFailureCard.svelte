<script lang="ts">
  // The engine could not start the model: why, in plain words, and the ways out in one click. The request is kept: « try again » sends it as it was.
  import CloseNote from "./CloseNote.svelte";
  import Icon from "./Icon.svelte";
  import { offersOf, type EngineFailure } from "../lib/engine_failure";
  import { t, typeset } from "../lib/messages";

  let { message, failure, onretry, onclose }: { message: string; failure: EngineFailure; onretry?: (() => void) | undefined; onclose?: (() => void) | undefined } = $props();
  const offers = $derived(offersOf(failure));
</script>

<div class="failure" role="alert">
  <Icon name="info" size={20} />
  <div class="body">
    <p class="title">{t("failure.title")}</p>
    <p>{typeset(message)}</p>
    <p class="ways">
      {#each offers as offer, index (offer.href)}<a class="button" class:primary={index === 0} href={offer.href}>{t(offer.label)}</a>{/each}
      {#if onretry}<button type="button" class="button quiet" onclick={onretry}>{t("failure.retry")}</button>{/if}
    </p>
  </div>
  {#if onclose}<CloseNote what={t("dock.problem")} {onclose} />{/if}
</div>

<style>
  .failure {
    display: flex;
    gap: var(--space-3);
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-warning-soft);
  }

  .failure > :global(svg) {
    flex: none;
    margin-top: 0.1em;
  }

  .body {
    display: grid;
    flex: 1;
    gap: var(--space-2);
    min-width: 0;
    overflow-wrap: anywhere;
  }

  .body p {
    margin: 0;
  }

  .title {
    font-weight: 600;
  }

  .ways {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    margin-top: var(--space-1);
  }
</style>
