<script lang="ts">
  // The changes proposed under what Lutin says of a problem: before → after, what it does, and one button that makes the change and goes on. Nothing changes
  // before that button is pressed.
  import { t, typeset } from "../lib/messages";
  import { valueText, type Offer } from "../lib/offers";
  import { may } from "../lib/rights.svelte";
  import Icon from "./Icon.svelte";

  let { offers, onapply }: {
    offers: readonly Offer[];
    /** Makes the change; true once it is kept. Absent: the offer is over, or belongs to an older answer. */
    onapply?: ((offer: Offer) => Promise<boolean>) | undefined;
  } = $props();

  let busy = $state(false);
  let done = $state<number[]>([]);

  async function apply(offer: Offer, index: number): Promise<void> {
    busy = true;
    if (await onapply?.(offer)) done = [...done, index];
    busy = false;
  }
</script>

{#each offers as offer, index (index)}
  <div class="offer">
    <p class="what"><Icon name="settings" size={16} /><strong>{offer.name}</strong> <span class="values"><span class="visually-hidden">{t("offer.from")} </span>{valueText(offer.setting, offer.before)}<span class="arrow" aria-hidden="true">→</span><span class="visually-hidden"> {t("offer.to")} </span><b>{valueText(offer.setting, offer.value)}</b></span></p>
    <p class="why">{typeset(offer.why)} {t(offer.scope === "conversation" ? "offer.this_conversation" : offer.scope === "model" ? "offer.this_model" : "offer.everywhere")}</p>
    {#if done.includes(index)}
      <p class="done" role="status"><Icon name="check" size={16} />{t("offer.done")}</p>
    {:else if onapply && (offer.scope === "conversation" || may())}
      <button type="button" class="button primary" disabled={busy} onclick={() => void apply(offer, index)}>{t(offer.then === "continue" ? "offer.apply_continue" : offer.then === "again" ? "offer.apply_again" : "offer.apply")}</button>
    {/if}
  </div>
{/each}

<style>
  .offer {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    align-items: center;
    gap: var(--space-1) var(--space-3);
    margin-top: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-surface);
    color: var(--color-text);
  }

  p {
    margin: 0;
  }

  .what {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-1) var(--space-2);
  }

  .values {
    font-variant-numeric: tabular-nums;
  }

  .arrow {
    margin: 0 var(--space-2);
    color: var(--color-text-muted);
  }

  .why {
    grid-column: 1;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .button,
  .done {
    grid-column: 2;
    grid-row: 1 / span 2;
  }

  .done {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    color: var(--color-accent-text);
    font-weight: var(--weight-strong);
  }

  @media (max-width: 720px) {
    .offer {
      grid-template-columns: minmax(0, 1fr);
    }

    .button,
    .done {
      grid-column: 1;
      grid-row: auto;
      justify-self: start;
    }
  }
</style>
