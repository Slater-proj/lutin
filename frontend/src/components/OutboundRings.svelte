<script lang="ts">
  // How far the texts went, at a glance: this machine at the centre, a ring for each farther place, a dot for each send of the last 30 days (now at the
  // top, time going back clockwise). The drawing is for the eyes only: the legend beside it says the same in words, and each of its lines filters the list.
  import { countByPlace, dots, PLACES, RADIUS, recent, type Place, type SendEntry } from "../lib/outbound";
  import { t } from "../lib/messages";
  import Icon from "./Icon.svelte";

  let { entries, offline, chosen, onchoose }: { entries: readonly SendEntry[]; offline: boolean; chosen: Place | ""; onchoose: (place: Place | "") => void } = $props();

  const now = Date.now();
  const lately = $derived(recent(entries, now));
  const counts = $derived(countByPlace(lately));
  const drawn = $derived(dots(entries, now));
</script>

<div class="rings">
  <svg viewBox="-120 -120 240 240" aria-hidden="true">
    {#each [...PLACES].reverse() as place (place)}
      <circle class={"ring " + place} class:dim={chosen && chosen !== place} r={RADIUS[place]} />
    {/each}
    <line class="now" x1="0" x2="0" y1="-118" y2="-26" />
    {#each drawn as dot, index (dot.key)}
      <circle class={"dot " + dot.place} class:dim={chosen && chosen !== dot.place} cx={dot.x} cy={dot.y} r="3.4" style:--turn={Math.min(index, 40)} />
    {/each}
    <circle class="here" r="24" />
    <rect class="screen" x="-10" y="-9" width="20" height="13" rx="2" />
    <path class="foot" d="M-5 9h10M0 4v5" />
  </svg>
  <div class="told">
    <p class="headline">{lately.length ? t("journal.headline", lately.length) : t("journal.nothing")}</p>
    <p class="muted">{offline ? t("journal.offline") : lately.length ? t("journal.headline_help") : t("journal.nothing_help")}</p>
    <ul aria-label={t("journal.by_place")}>
      {#each PLACES as place (place)}
        <li>
          <button type="button" class={place} aria-pressed={chosen === place} onclick={() => onchoose(chosen === place ? "" : place)}>
            <span class="mark" aria-hidden="true"></span>
            <span class="place">{t(`journal.place.${place}`)}</span>
            <strong>{counts[place]}</strong>
            {#if chosen === place}<Icon name="close" size={16} />{/if}
          </button>
        </li>
      {/each}
    </ul>
  </div>
</div>

<style>
  .rings {
    --tone: var(--color-accent);
    display: grid;
    grid-template-columns: minmax(12rem, 18rem) minmax(0, 1fr);
    gap: var(--space-5);
    align-items: center;
  }

  .paired_machine {
    --tone: var(--color-accent);
  }

  .local_network {
    --tone: var(--color-file);
  }

  .internet {
    --tone: var(--color-warning);
  }

  svg {
    display: block;
    width: 100%;
  }

  .ring {
    fill: color-mix(in srgb, var(--tone) 5%, transparent);
    stroke: color-mix(in srgb, var(--tone) 45%, transparent);
    stroke-width: 1;
    transition: opacity var(--motion-base) var(--ease-standard);
  }

  .now {
    stroke: var(--color-border-strong);
    stroke-dasharray: 2 4;
  }

  .dot {
    fill: var(--tone);
    stroke: var(--color-surface);
    stroke-width: 1;
    transform-box: fill-box;
    transform-origin: center;
    transition: opacity var(--motion-base) var(--ease-standard);
    animation: land var(--motion-slow) var(--ease-spring) calc(var(--turn) * 12ms) backwards;
  }

  .dim {
    opacity: 0.2;
  }

  .here {
    fill: var(--color-accent-soft);
    stroke: var(--color-accent);
    stroke-width: 1.5;
  }

  .screen,
  .foot {
    fill: none;
    stroke: var(--color-accent-text);
    stroke-width: 1.8;
    stroke-linecap: round;
  }

  /* A send lands on its ring, once, when the screen opens. */
  @keyframes land {
    from {
      opacity: 0;
      transform: scale(0.2);
    }
  }

  .told {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    min-width: 0;
  }

  p {
    margin: 0;
  }

  .headline {
    font-size: var(--text-xl);
    font-weight: var(--weight-strong);
    line-height: var(--line-tight);
    letter-spacing: var(--tracking-tight);
  }

  .muted {
    max-width: var(--measure);
    color: var(--color-text-muted);
  }

  ul {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    margin: var(--space-2) 0 0;
    padding: 0;
    list-style: none;
  }

  button {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target);
    padding: var(--space-1) var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-pill);
    background: var(--color-surface);
    color: var(--color-text);
    font: inherit;
    cursor: pointer;
    transition: background-color var(--motion-fast) var(--ease-standard), border-color var(--motion-fast) var(--ease-standard);
  }

  button:hover {
    background: var(--color-surface-raised);
  }

  button[aria-pressed="true"] {
    border-color: var(--tone);
    background: color-mix(in srgb, var(--tone) 12%, var(--color-surface));
  }

  .mark {
    width: 0.7rem;
    height: 0.7rem;
    border-radius: 50%;
    background: var(--tone);
  }

  /* the width of the journal (OutboundSends.svelte), not that of the window */
  @container (max-width: 40rem) {
    .rings {
      grid-template-columns: minmax(0, 1fr);
      gap: var(--space-3);
    }

    svg {
      max-width: 14rem;
      margin: 0 auto;
    }
  }
</style>
