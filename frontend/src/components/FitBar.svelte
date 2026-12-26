<script lang="ts">
  // Where a model goes, in one line for a list: the share of the video memory, of the memory and of the disk, and its speed. The large view is
  // PlacementPanel.
  import { language, t } from "../lib/messages";
  import Icon from "./Icon.svelte";
  import { memoryText, speedText, type Compact } from "../lib/placement";

  let { placement }: { placement: Compact } = $props();

  const lang = language();
  const parts = $derived(
    ([["vram", placement.vram], ["ram", placement.ram], ["disk", placement.disk]] as const).filter(([, bytes]) => bytes > 0),
  );
  // billions of bytes, as the size written on the card
  const fileText = (bytes: number): string => (bytes / 1e9).toLocaleString(lang, { maximumFractionDigits: bytes < 1e10 ? 1 : 0 });
  const LABELS = { vram: "placement.tank.vram", ram: "placement.tank.ram", disk: "placement.tank.disk" } as const;
</script>

{#if parts.length && placement.speed}
  <div class="fit-bar">
    <span class="bar" aria-hidden="true">{#each parts as [place, bytes] (place)}<i class={place} style:flex-grow={bytes}></i>{/each}</span>
    <span class="words">
      {#each parts as [place, bytes] (place)}<span><i class={place} aria-hidden="true"></i>{t(LABELS[place])} {t("placement.gb", memoryText(bytes, lang))}</span>{/each}
      <span class="pace">{speedText(placement.measured ? [placement.measured, placement.measured] : placement.speed, lang)} {t("placement.tokens_short")}{placement.measured ? ", " + t("placement.measured_here") : ""}</span>
    </span>
  </div>
{/if}
{#if placement.disk_short}
  <p class="disk-short"><Icon name="info" size={16} /><span>{t("placement.disk_short", fileText(placement.disk_short.size), fileText(placement.disk_short.free))}</span></p>
{/if}

<style>
  .disk-short {
    display: flex;
    align-items: flex-start;
    gap: var(--space-2);
    margin: var(--space-1) 0 0;
    padding: var(--space-1) var(--space-2);
    border-radius: var(--radius-sm);
    background: var(--color-warning-soft);
    font-size: var(--text-sm);
  }

  .fit-bar {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
  }

  .bar {
    display: flex;
    gap: 2px;
    height: 0.5rem;
    overflow: hidden;
    border-radius: var(--radius-pill);
  }

  .bar i {
    flex: 0 1 0;
    min-width: 3px;
  }

  .vram {
    background: var(--color-vram);
  }

  .ram {
    background: var(--color-ram);
  }

  .disk {
    background: var(--color-ssd);
  }

  .words {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1) var(--space-3);
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    font-variant-numeric: tabular-nums;
  }

  .words span {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
  }

  .words i {
    width: 0.5rem;
    height: 0.5rem;
    border-radius: var(--radius-pill);
  }

  .words .pace {
    margin-inline-start: auto;
    color: var(--color-text);
    font-weight: var(--weight-strong);
  }
</style>
