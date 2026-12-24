<script lang="ts">
  // The speed predicted for a model, or the one measured here once there is one, on a dial: red under 2 tokens a second, amber up to a comfortable pace, green beyond. The needle points at the
  // middle of the range, which is written under it with what it feels like to a person who reads.
  import { language, t, type MessageKey } from "../lib/messages";
  import { dial, middle, pace, speedText, waitText, type Measured, type Speed } from "../lib/placement";

  let { speed: predicted, estimated = false, measured = null }: { speed: Speed | null; estimated?: boolean; measured?: Measured | null } = $props();

  const speed = $derived<Speed | null>(measured && predicted ? [measured.speed, measured.speed] : predicted);

  const lang = language();
  const day = (when: string): string => {
    const date = new Date(when.replace(" ", "T"));
    return Number.isNaN(date.getTime()) ? when : new Intl.DateTimeFormat(lang, { dateStyle: "medium" }).format(date);
  };
  const turn = $derived(speed ? dial(middle(speed)) * 180 - 90 : -90);
  const point = (share: number): string => {
    const angle = Math.PI * (1 - share);
    return `${(100 + 80 * Math.cos(angle)).toFixed(1)} ${(100 - 80 * Math.sin(angle)).toFixed(1)}`;
  };
  const arc = (from: number, to: number): string => `M ${point(from)} A 80 80 0 0 1 ${point(to)}`;
</script>

<div class="speed" class:none={!speed}>
  <svg viewBox="0 0 200 112" aria-hidden="true">
    <path class="slow" d={arc(0, dial(2) - 0.008)} />
    <path class="fair" d={arc(dial(2) + 0.008, dial(12) - 0.008)} />
    <path class="fast" d={arc(dial(12) + 0.008, 1)} />
    <g class="needle" style:transform={`rotate(${turn}deg)`}><line x1="100" y1="100" x2="100" y2="36" /><circle cx="100" cy="100" r="6" /></g>
  </svg>
  {#if speed}
    <p class="value"><b>{speedText(speed, lang)}</b> {t("placement.tokens_per_second")}</p>
    <p class="muted">{t(("placement.pace." + pace(speed)) as MessageKey)}{estimated && !measured ? " " + t("placement.estimated") : ""}</p>
    {#if measured?.reading}<p class="muted">{t("placement.reading", measured.reading.tokens, waitText(measured.reading.seconds, lang))}</p>{/if}
    {#if measured && predicted}<p class="muted measured">{t("placement.measured", day(measured.when))}{predicted[0] < measured.speed ? " " + t("placement.measured_long", speedText([predicted[0], predicted[0]], lang)) : ""}</p>{/if}
  {:else}
    <p class="muted">{t("placement.no_speed")}</p>
  {/if}
</div>

<style>
  .speed {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--space-1);
    text-align: center;
  }

  svg {
    width: 100%;
    max-width: 12rem;
    overflow: visible;
  }

  path {
    fill: none;
    stroke-width: 12;
  }

  .slow {
    stroke: var(--color-danger);
  }

  .fair {
    stroke: var(--color-warning);
  }

  .fast {
    stroke: var(--color-accent);
  }

  .none path {
    stroke: var(--color-border);
  }

  .needle {
    transform-origin: 100px 100px;
    transition: transform var(--motion-slow) var(--ease-spring);
  }

  .needle line {
    stroke: var(--color-text);
    stroke-width: 3;
    stroke-linecap: round;
  }

  .needle circle {
    fill: var(--color-text);
  }

  p {
    margin: 0;
  }

  .value {
    font-size: var(--text-sm);
  }

  .value b {
    font-size: var(--text-lg);
    font-variant-numeric: tabular-nums;
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  @media (prefers-reduced-motion: reduce) {
    .needle {
      transition: none;
    }
  }
</style>
