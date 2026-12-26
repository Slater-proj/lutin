<script lang="ts">
  // What the rest of the PC keeps while a model works (ROADMAP_V3 §2.2 #17): one question about what the person does meanwhile, then, for who wants
  // it, the exact figures. Asked the first time next to the machine; the verdicts of every list follow it.
  import { api, ApiError } from "../lib/api";
  import { language, t, type MessageKey } from "../lib/messages";
  import { memoryText, type MachinePlacement, type Place } from "../lib/placement";

  let {
    machine,
    canConfigure,
    open = $bindable(false),
    brief = false,
    onchanged,
  }: { machine: MachinePlacement; canConfigure: boolean; open?: boolean; brief?: boolean; onchanged: () => void } = $props(); // brief: the question alone, on one line

  const lang = language();
  const uid = $props.id();
  const NAMES: Record<Place, string> = { vram: "reserve_vram_gb", ram: "reserve_ram_gb", disk: "reserve_disk_gb" };
  const GIB = 2 ** 30;

  let busy = $state(false);
  let problem = $state("");
  let draft = $state<Partial<Record<Place, number>>>({});

  const totals = $derived<Record<Place, number>>({ vram: machine.vram, ram: machine.ram, disk: machine.disk.free ?? machine.disk.total ?? 0 });
  const places = $derived((["vram", "ram", "disk"] as const).filter((place) => totals[place] > 0 && !(place === "vram" && machine.unified)));
  const kept = (place: Place): number => draft[place] ?? machine.reserve[place] / GIB;
  const highest = (place: Place): number => Math.max(1, Math.floor((totals[place] / GIB) * (place === "disk" ? 0.5 : 0.8)));

  async function save(patch: Record<string, unknown>): Promise<void> {
    busy = true;
    problem = "";
    try {
      await api("PATCH", "/settings", patch);
      onchanged();
    } catch (cause) {
      problem = cause instanceof ApiError && cause.message ? cause.message : t("error.generic", cause instanceof ApiError ? cause.code : String(cause));
    }
    draft = {};
    busy = false;
  }

  // Another use starts from its own figures: those set by hand are for the use before.
  const choose = (use: string): Promise<void> => save({ pc_use: use, reserve_vram_gb: null, reserve_ram_gb: null, reserve_disk_gb: null });
</script>

<div class="pc-reserve" class:unanswered={!machine.use} class:brief>
  <fieldset disabled={busy || !canConfigure}>
    <legend>{t("reserve.question")}</legend>
    <div class="pc-uses">
      {#each machine.uses as use (use)}
        <label title={brief ? t(("reserve.use_help." + use) as MessageKey) : undefined}>
          <input type="radio" name={uid + "-use"} value={use} checked={machine.use === use} onchange={() => choose(use)} />
          <span><b>{t(("reserve.use." + use) as MessageKey)}</b>{#if !brief}<small>{t(("reserve.use_help." + use) as MessageKey)}</small>{/if}</span>
        </label>
      {/each}
    </div>
  </fieldset>
  {#if !brief}<details bind:open>
    <summary>{t("reserve.kept", places.map((place) => t("reserve.kept_one", memoryText(machine.reserve[place], lang), t(("placement.tank." + place) as MessageKey))).join(", "))}</summary>
    <div class="sliders">
      {#each places as place (place)}
        <label for={uid + place}>{t(("reserve.slider." + place) as MessageKey)}</label>
        <input id={uid + place} type="range" min="0" max={highest(place)} step={place === "disk" ? 5 : 0.5} value={kept(place)} disabled={busy || !canConfigure}
          aria-valuetext={t("placement.gb", memoryText(kept(place) * GIB, lang))}
          oninput={(event) => (draft = { ...draft, [place]: Number(event.currentTarget.value) })} onchange={(event) => save({ [NAMES[place]]: Number(event.currentTarget.value) })} />
        <output for={uid + place}>{t("placement.gb", memoryText(kept(place) * GIB, lang))}</output>
      {/each}
    </div>
    {#if machine.chosen.length && canConfigure}<button type="button" class="button quiet" disabled={busy} onclick={() => save({ reserve_vram_gb: null, reserve_ram_gb: null, reserve_disk_gb: null })}>{t("reserve.reset")}</button>{/if}
  </details>{/if}
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
</div>

<style>
  .pc-reserve {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  fieldset {
    min-width: 0;
    margin: 0;
    padding: 0;
    border: 0;
  }

  legend {
    margin-bottom: var(--space-2);
    padding: 0;
    font-weight: var(--weight-strong);
  }

  .pc-uses {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 13rem), 1fr));
    gap: var(--space-2);
  }

  .pc-uses label {
    display: flex;
    align-items: flex-start;
    gap: var(--space-2);
    min-height: var(--target);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    font-size: var(--text-sm);
    cursor: pointer;
  }

  .unanswered .pc-uses label {
    border-color: var(--color-waiting);
  }

  .pc-uses label:has(input:checked) {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
  }

  .pc-uses input {
    margin-top: 0.3em;
  }

  .pc-uses small {
    display: block;
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  .brief fieldset {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2) var(--space-3);
  }

  .brief legend {
    float: inline-start; /* a legend is not a flex item otherwise */
    margin: 0;
    font-size: var(--text-sm);
  }

  .brief .pc-uses {
    display: flex;
    flex-wrap: wrap;
  }

  .brief .pc-uses label {
    align-items: center;
    padding-block: 0;
    border-radius: var(--radius-pill);
  }

  .brief .pc-uses input {
    margin: 0;
  }

  .brief .pc-uses b {
    font-weight: var(--weight-normal);
  }

  details {
    font-size: var(--text-sm);
  }

  summary {
    display: inline-flex;
    align-items: center;
    min-height: var(--target);
    color: var(--color-accent-text);
    cursor: pointer;
  }

  .sliders {
    display: grid;
    grid-template-columns: auto minmax(6rem, 20rem) auto;
    align-items: center;
    gap: var(--space-1) var(--space-3);
  }

  .sliders input {
    min-height: var(--target);
    width: 100%;
  }

  .sliders output {
    min-width: 4rem;
    text-align: end;
    font-variant-numeric: tabular-nums;
    font-weight: var(--weight-strong);
  }

  .problem {
    margin: 0;
    color: var(--color-danger);
  }
</style>
