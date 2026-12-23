<script lang="ts" module>
  // Lutin's logo with living eyes (maintainer, 2026-11-21: « something fluid, not two dry images, that gives the feeling that Lutin is alive »). The hat
  // and the sparkle are the logo's (src/lutin/web/logo.svg); each eye has a pupil that moves, an upper lid and a lower lid in the colour of the hat.
  // The mood moves them with CSS animations: nothing to download, no script running in a loop. Only « thinking » loops, while Lutin works: a mood that
  // lasts while Lutin waits (idle, asleep, worried) moves a few times when it begins, then stays still (docs/v2/PLAN_2_2.md §3.8: nothing loops at
  // rest, every frame counts through a remote desktop). The setting « Animations » stops all of it (styles/base.css).
  export type Mood = "idle" | "thinking" | "happy" | "worried" | "sad" | "angry" | "sleep";
  export const MOODS: readonly Mood[] = ["idle", "thinking", "happy", "worried", "sad", "angry", "sleep"];
  let made = 0;
  const EYE_Y = 118.2;
  const EYES: readonly (readonly ["left" | "right", number])[] = [["left", 61.4], ["right", 86.9]];
</script>

<script lang="ts">
  let { mood = "idle", size = 30, label = "", tile = false }: { mood?: Mood; size?: number; label?: string; tile?: boolean } = $props(); // `tile`: on its rounded square (the navigation)
  const id = "lutin-face-" + ++made; // each face has its own clipping of the eyes
</script>

<!-- The drawing is the logo's, 2.317 times larger so that the eyes keep the size their movements were tuned for (radius 9.5). -->
<svg class={"lutin-face " + mood} viewBox={tile ? "0 0 148.3 148.3" : "16.2 8.1 125.1 129.8"} width={size} height={size} role={label ? "img" : undefined} aria-label={label || undefined} aria-hidden={label ? undefined : "true"} data-mood={mood}>
  <defs>
    <linearGradient id={id + "-hat"} x1="0.15" y1="0" x2="0.85" y2="1">
      <stop offset="0" class="hat-light" />
      <stop offset="0.55" class="hat" />
      <stop offset="1" class="hat-dark" />
    </linearGradient>
    <linearGradient id={id + "-brim"} x1="0" y1="0" x2="1" y2="0">
      <stop offset="0" class="hat-dark" />
      <stop offset="0.5" class="hat-light" />
      <stop offset="1" class="hat-dark" />
    </linearGradient>
    {#if tile}
      <linearGradient id={id + "-tile"} x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" class="tile-top" />
        <stop offset="1" class="tile-bottom" />
      </linearGradient>
      <radialGradient id={id + "-glow"}>
        <stop offset="0" stop-color="#ffd98a" stop-opacity="0.95" />
        <stop offset="0.5" stop-color="#ffb347" stop-opacity="0.3" />
        <stop offset="1" stop-color="#ffb347" stop-opacity="0" />
      </radialGradient>
    {/if}
    <clipPath id={id + "-left"}><circle cx={EYES[0][1]} cy={EYE_Y} r="9.5" /></clipPath>
    <clipPath id={id + "-right"}><circle cx={EYES[1][1]} cy={EYE_Y} r="9.5" /></clipPath>
  </defs>
  {#if tile}
    <rect width="148.3" height="148.3" rx="37" fill={"url(#" + id + "-tile)"} />
    <circle cx="117" cy="29" r="27.8" fill={"url(#" + id + "-glow)"} opacity="0.6" />
  {/if}
  <g class="body">
    <g transform="scale(2.317)">
      <path d="M16.5 43H47.5C47.5 52.5 40.5 58.5 32 58.5S16.5 52.5 16.5 43Z" fill="#0f1b24" />
      <path d="M14 43C15.5 30 22 18.5 33.5 14C40.5 11.4 46.5 12.2 50.5 15.6C44.8 16.4 41.6 21 42 28.4C42.3 34.4 44.4 39.2 48.6 43Z" fill={"url(#" + id + "-hat)"} />
      <path d="M42 28.4C42.3 34.4 44.4 39.2 48.6 43H37.5C40.6 38.5 41.8 33.8 42 28.4Z" fill="#062c26" opacity="0.28" />
      <path d="M15.3 35.6C24 38.4 36 38.4 43.7 35.6C44.4 37.3 45.2 38.8 46.2 40.4C37.5 43.2 24.5 43.2 14.4 40.4Z" fill="#0b1720" opacity="0.5" />
      <path d="M12.8 40.5H51.2A3.3 3.3 0 0 1 51.2 47.1H12.8A3.3 3.3 0 0 1 12.8 40.5Z" fill={"url(#" + id + "-brim)"} />
    </g>
  </g>
  {#each EYES as [side, x] (side)}
    <g class={"eye " + side} clip-path={"url(#" + id + "-" + side + ")"}>
      <circle cx={x} cy={EYE_Y} r="9.5" fill="#f4fff9" />
      <g class="pupil">
        <circle cx={x + 2.5} cy={EYE_Y + 1.8} r="4.9" fill="#0b0f14" />
        <circle cx={x + 4.4} cy={EYE_Y - 0.2} r="1.7" fill="#ffffff" />
      </g>
      <rect class="lid top" x={x - 12} y={EYE_Y - 22} width="24" height="12.5" rx="2" style={"transform-origin: " + x + "px " + EYE_Y + "px"} />
      <ellipse class="lid bottom" cx={x} cy={EYE_Y + 16} rx="13" ry="7" style={"transform-origin: " + x + "px " + EYE_Y + "px"} />
    </g>
  {/each}
  <g class="sparkle">
    <path d="M117 10.4L120.7 25.3L135.5 29L120.7 32.7L117 47.5L113.3 32.7L98.5 29L113.3 25.3Z" class="spark-fill" />
    <circle cx="117" cy="29" r="3.9" fill="#fff6dc" />
  </g>
  {#if mood === "sleep"}<text class="zzz" x="118" y="72" font-size="16" font-weight="700">z</text>{/if}
</svg>

<style>
  .lutin-face {
    flex: none;
    overflow: visible;
  }

  /* The drawing in the colours of the theme (tokens): classes, since the policy of the page refuses a style written in the markup. */
  .hat-light {
    stop-color: var(--logo-hat-light);
  }

  .hat {
    stop-color: var(--logo-hat);
  }

  .hat-dark {
    stop-color: var(--logo-hat-dark);
  }

  .tile-top {
    stop-color: var(--logo-tile-top);
  }

  .tile-bottom {
    stop-color: var(--logo-tile-bottom);
  }

  .spark-fill {
    fill: var(--logo-spark);
  }

  .lid {
    fill: var(--logo-hat-dark);
  }

  .zzz {
    fill: var(--logo-hat);
  }

  .pupil,
  .lid,
  .sparkle,
  .body,
  .zzz {
    transform-box: view-box;
    transition: transform 0.45s cubic-bezier(0.3, 0.7, 0.3, 1.2);
  }

  .sparkle {
    transform-origin: 117px 29px;
  }

  .body {
    transform-origin: 74px 104px;
  }

  /* idle: two blinks and one look around when Lutin turns idle, then still */
  .idle .lid.top {
    animation: blink 5.2s 2;
  }

  .idle .pupil {
    animation: glance 11s ease-in-out 1;
  }

  /* thinking: the eyes go up and search, the sparkle twinkles */
  .thinking .pupil {
    animation: search 2.6s ease-in-out infinite;
  }

  .thinking .lid.top {
    animation: blink 3.1s infinite;
  }

  .thinking .sparkle {
    animation: twinkle 1.3s ease-in-out infinite;
  }

  /* happy: the lower lids rise into smiling eyes, a small hop */
  .happy .lid.bottom {
    transform: translateY(-9px);
  }

  .happy .pupil {
    transform: translateY(-1.5px);
  }

  .happy .body {
    animation: hop 0.9s ease-in-out 2;
  }

  .happy .sparkle {
    animation: twinkle 0.8s ease-in-out 3;
  }

  /* worried: lids a little down on the outside, eyes that move fast */
  .worried .left .lid.top {
    transform: translateY(5px) rotate(-10deg);
  }

  .worried .right .lid.top {
    transform: translateY(5px) rotate(10deg);
  }

  .worried .pupil {
    animation: fidget 1.6s ease-in-out 3;
  }

  /* sad: lids low on the outside, eyes down */
  .sad .left .lid.top {
    transform: translateY(8px) rotate(-18deg);
  }

  .sad .right .lid.top {
    transform: translateY(8px) rotate(18deg);
  }

  .sad .pupil {
    transform: translate(-1px, 2.5px);
  }

  /* angry: lids low on the inside (a frown) */
  .angry .left .lid.top {
    transform: translateY(8px) rotate(22deg);
  }

  .angry .right .lid.top {
    transform: translateY(8px) rotate(-22deg);
  }

  .angry .sparkle {
    animation: shake 0.5s ease-in-out 3;
  }

  /* asleep (the model is not loaded): eyes closed, three slow breaths, three « z » that float away, then a « z » that stays */
  .sleep .lid.top {
    transform: translateY(19px);
  }

  .sleep .body {
    animation: breathe 3.6s ease-in-out 3;
  }

  .zzz {
    animation: float 2.4s ease-out 3;
  }

  @keyframes blink {
    0%,
    92%,
    100% {
      transform: translateY(0);
    }
    95% {
      transform: translateY(19px);
    }
  }

  @keyframes glance {
    0%,
    30%,
    100% {
      transform: translate(0, 0);
    }
    38%,
    52% {
      transform: translate(-3.5px, -0.5px);
    }
    60%,
    74% {
      transform: translate(1.5px, 1px);
    }
  }

  @keyframes search {
    0%,
    100% {
      transform: translate(-2.5px, -3px);
    }
    50% {
      transform: translate(2px, -3.5px);
    }
  }

  @keyframes fidget {
    0%,
    100% {
      transform: translate(-2px, 0);
    }
    50% {
      transform: translate(1.5px, 0.5px);
    }
  }

  @keyframes twinkle {
    0%,
    100% {
      transform: scale(1) rotate(0deg);
      opacity: 1;
    }
    50% {
      transform: scale(1.25) rotate(20deg);
      opacity: 0.75;
    }
  }

  @keyframes hop {
    0%,
    100% {
      transform: translateY(0);
    }
    40% {
      transform: translateY(-4px);
    }
  }

  @keyframes shake {
    0%,
    100% {
      transform: rotate(0deg);
    }
    25% {
      transform: rotate(-12deg);
    }
    75% {
      transform: rotate(12deg);
    }
  }

  @keyframes breathe {
    0%,
    100% {
      transform: scale(1);
    }
    50% {
      transform: scale(1.03);
    }
  }

  @keyframes float {
    0% {
      transform: translate(0, 0);
      opacity: 0;
    }
    20% {
      opacity: 1;
    }
    100% {
      transform: translate(6px, -14px);
      opacity: 0;
    }
  }

</style>
