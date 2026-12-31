<script lang="ts">
  // A download as a ring that fills (2.2 step 6.5): two half discs that turn behind a hole, so that only transform moves and the ring goes
  // on smoothly between two readings of the server. With no total known it stays an empty ring with the bytes beside it; the percentage is
  // written in its middle and a <progress> carries the value for a screen reader.
  import { ringTurns, share } from "../lib/first_launch";
  import { formatBytes } from "../lib/format";
  import { language, t } from "../lib/messages";

  let { done, total, label }: { done: number | null | undefined; total: number | null | undefined; label: string } = $props();
  const fraction = $derived(share(done, total));
  const turns = $derived(ringTurns(fraction ?? 0));
  const percent = $derived(fraction === null ? null : Math.floor(fraction * 100));
</script>

<span class="download-ring" data-percent={percent ?? ""}>
  <span class="ring" aria-hidden="true">
    <span class="half right"><span class="fill" style={`transform: rotate(${turns.right}deg)`}></span></span>
    <span class="half left"><span class="fill" style={`transform: rotate(${turns.left}deg)`}></span></span>
    <span class="hole">{percent === null ? "" : t("percent", percent)}</span>
  </span>
  <progress class="visually-hidden" max="100" value={percent ?? undefined} aria-label={label}></progress>
  {#if percent === null && done}<span class="bytes">{formatBytes(done, language())}</span>{/if}
</span>

<style>
  .download-ring {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
  }

  .ring {
    position: relative;
    display: block;
    inline-size: 2.75rem;
    block-size: 2.75rem;
    flex: none;
    border-radius: var(--radius-pill);
    background: var(--color-surface-raised);
    overflow: hidden;
  }

  /* Each half shows its own side only; the disc inside it turns into view around the centre. */
  .half {
    position: absolute;
    inset-block: 0;
    inline-size: 50%;
    overflow: hidden;
  }

  .half.right {
    inset-inline-start: 50%;
  }

  .half.left {
    inset-inline-start: 0;
  }

  .fill {
    position: absolute;
    inset-block: 0;
    inline-size: 100%;
    background: var(--color-accent);
    transition: transform var(--motion-slow) var(--ease-standard);
  }

  /* The right half: its disc waits on the left of the centre and turns clockwise into view. */
  .right .fill {
    inset-inline-start: -100%;
    border-radius: var(--radius-pill) 0 0 var(--radius-pill);
    transform-origin: 100% 50%;
  }

  .left .fill {
    inset-inline-start: 100%;
    border-radius: 0 var(--radius-pill) var(--radius-pill) 0;
    transform-origin: 0 50%;
  }

  .hole {
    position: absolute;
    inset: 0.3rem;
    display: grid;
    place-items: center;
    border-radius: var(--radius-pill);
    background: var(--color-surface);
    font-size: 0.6rem;
    font-weight: var(--weight-strong);
    font-variant-numeric: tabular-nums;
    color: var(--color-text);
  }

  .bytes {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    font-variant-numeric: tabular-nums;
  }
</style>
