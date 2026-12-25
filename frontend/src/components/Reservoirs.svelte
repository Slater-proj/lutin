<script lang="ts">
  // The three tanks of the machine and what a model puts in each (ROADMAP_V3 E.3, the mock-up « Modèles »): the video memory and the memory at one
  // scale, the disk at its own. The hatched top of a tank is what the rest of the PC keeps. Everything drawn is also written: a figure under each
  // tank, a legend, and one sentence per tank for a screen reader.
  import { language, t, type MessageKey } from "../lib/messages";
  import { memoryText, tanks, type Part, type Plan, type Tank } from "../lib/placement";

  let { plan }: { plan: Plan } = $props();

  const lang = language();
  const drawn = $derived(tanks(plan));
  const legend = $derived([...new Set(drawn.flatMap((tank) => tank.layers.map((layer) => layer.part)))]);
  const partName = (part: Part): string => t(("placement.part." + part) as MessageKey);
  const size = (bytes: number): string => t("placement.gb", memoryText(bytes, lang));

  /** A layer has the size of the tank; it is squeezed to its share and lifted on those under it, so that a change slides without a new layout. */
  function stacked(tank: Tank, index: number): string {
    const under = tank.layers.slice(0, index).reduce((sum, layer) => sum + layer.share, 0);
    return `translateY(${(-100 * under).toFixed(2)}%) scaleY(${Math.max(0.012, tank.layers[index].share - 0.006).toFixed(4)})`;
  }

  function said(tank: Tank): string {
    const parts = tank.layers.map((layer) => `${partName(layer.part)} ${size(layer.bytes)}`).join(", ");
    return t("placement.tank_said", t(("placement.tank." + tank.place) as MessageKey), size(tank.used), size(tank.room), parts || t("placement.tank_empty"));
  }
</script>

<div class="reservoirs">
  <ul class="tanks">
    {#each drawn as tank (tank.place)}
      <li class={tank.place}>
        <p class="name" aria-hidden="true"><b><i class="dot"></i><span>{t(("placement.tank." + tank.place) as MessageKey)}</span></b><small>{t(("placement.tank_role." + tank.place) as MessageKey)}</small></p>
        <div class="well" aria-hidden="true">
          <div class="tank" class:over={tank.used > tank.total} style:height={tank.height * 100 + "%"}>
            {#if tank.reserve > 0}<span class="reserve" style:height={tank.reserve * 100 + "%"}></span>{/if}
            <span class="liquid">
              {#each tank.layers as layer, index (layer.part)}
                <span class={"layer " + layer.part} style:transform={stacked(tank, index)}></span>
              {/each}
            </span>
          </div>
        </div>
        <p class="figures" aria-hidden="true"><b>{memoryText(tank.used, lang)}</b> / {size(tank.room)}</p>
        <span class="visually-hidden">{said(tank)}</span>
      </li>
    {/each}
  </ul>
  <ul class="legend" aria-hidden="true">
    {#each legend as part (part)}<li><i class={"layer " + part}></i>{partName(part)}</li>{/each}
    <li><i class="reserve"></i>{t("placement.reserve")}</li>
  </ul>
</div>

<style>
  .reservoirs {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
    min-width: 0;
  }

  ul {
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .tanks {
    display: flex;
    justify-content: space-around;
    gap: var(--space-3);
  }

  .tanks > li {
    display: flex;
    flex: 1 1 0;
    flex-direction: column;
    align-items: center;
    gap: var(--space-2);
    min-width: 0;
    max-width: 10rem;
    text-align: center;
  }

  p {
    margin: 0;
  }

  .name {
    display: flex;
    flex-direction: column;
    flex: 1; /* names on one or three lines: the tanks still stand on the same ground */
    line-height: var(--line-tight);
  }

  .name b {
    display: block;
  }

  /* the colour of a memory is the one of the bars in the lists; the parts of the model have their own */
  .dot {
    display: inline-block;
    width: 0.6rem;
    height: 0.6rem;
    margin-inline-end: var(--space-1);
    border-radius: var(--radius-pill);
    background: var(--color-vram);
  }

  .ram .dot {
    background: var(--color-ram);
  }

  .disk .dot {
    background: var(--color-ssd);
  }

  .name b span {
    display: inline-block;
  }

  .name b span::first-letter {
    text-transform: uppercase; /* « disque » in a sentence, « Disque » as a title */
  }

  .name small,
  .figures {
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  .figures {
    font-variant-numeric: tabular-nums;
  }

  .figures b {
    color: var(--color-text);
    font-size: var(--text-sm);
  }

  /* the tanks stand on the same ground: the shorter one is the smaller memory */
  .well {
    display: flex;
    align-items: flex-end;
    width: 100%;
    height: 12rem;
  }

  .tank {
    position: relative;
    width: 100%;
    overflow: hidden;
    border: 2px solid var(--color-border-strong);
    border-radius: var(--radius-sm) var(--radius-sm) var(--radius-lg) var(--radius-lg);
    background: var(--color-bg);
  }

  .tank.over {
    border-color: var(--color-danger);
  }

  .liquid {
    position: absolute;
    inset: 0;
    transform-origin: bottom;
    animation: pour var(--motion-slow) var(--ease-standard) both;
  }

  @keyframes pour {
    from {
      transform: scaleY(0);
    }
  }

  .layer {
    --part: var(--color-border-strong);
    background: var(--part);
  }

  .liquid .layer {
    position: absolute;
    inset: 0;
    transform-origin: bottom;
    transition: transform var(--motion-slow) var(--ease-standard);
  }

  .layer.dense {
    --part: var(--color-automation);
  }

  .layer.conversation {
    --part: var(--color-warning);
  }

  .layer.draft {
    --part: color-mix(in srgb, var(--color-warning) 50%, var(--color-text));
  }

  .layer.vision {
    --part: color-mix(in srgb, var(--color-automation) 50%, var(--color-text));
  }

  .layer.experts {
    --part: color-mix(in srgb, var(--color-agent) 72%, var(--color-bg));
  }

  .layer.lazy {
    --part: var(--color-ssd);
  }

  .layer.file {
    --part: color-mix(in srgb, var(--color-border-strong) 45%, var(--color-bg));
  }

  .reserve {
    background: repeating-linear-gradient(135deg, var(--color-border) 0 3px, transparent 3px 8px);
  }

  .tank > .reserve {
    position: absolute;
    inset: 0 0 auto;
    border-block-end: 1px dashed var(--color-border-strong);
  }

  .legend {
    display: flex;
    flex-wrap: wrap;
    justify-content: center;
    gap: var(--space-1) var(--space-3);
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  .legend li {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
  }

  .legend i {
    width: 0.75rem;
    height: 0.75rem;
    border-radius: 3px;
  }

  .legend i.reserve {
    border: 1px dashed var(--color-border-strong);
  }

  @media (prefers-reduced-motion: reduce) {
    .liquid {
      animation: none;
    }

    .liquid .layer {
      transition: none;
    }
  }
</style>
