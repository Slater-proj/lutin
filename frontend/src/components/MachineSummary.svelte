<script lang="ts">
  // `compact` (the model lists): one line with what the verdicts are judged against, the rest behind « Adjust », so that the models come first.
  // This machine in plain words, and the memory a model may fill when the detection is wrong. The same block in the guide of the first launch and at the
  // top of « Recommended » for every engine (maintainer, 2026-11-22: one presentation whatever the engine): what the recommendations are judged against.
  // The detection starts programs: the server answers at once and the block asks again, for 30 seconds at most.
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import type { Machine } from "../lib/guide";
  import { formatBytes } from "../lib/format";
  import { language, t, type MessageKey } from "../lib/messages";
  import { memoryText, type Place } from "../lib/placement";
  import { may } from "../lib/rights.svelte";
  import Icon from "./Icon.svelte";
  import PcReserve from "./PcReserve.svelte";

  let {
    machine = $bindable(null),
    reserveOpen = $bindable(false),
    compact = false,
    ondetected,
    onchanged,
  }: {
    machine?: Machine | null;
    reserveOpen?: boolean; // the exact figures kept for the rest of the PC are shown
    compact?: boolean;
    ondetected?: () => void; // the machine is known: what depends on it can be asked
    onchanged?: () => void; // the memory given to models changed: the verdicts are to be asked again
  } = $props();

  let failed = $state(false);
  let draft = $state<number | null>(null);
  let busy = $state(false);
  let problem = $state("");
  let alive = true;
  let measuring = $state(false);
  let adjusting = $state(false);
  const uid = $props.id();
  const shortName = (name: string): string => name.replace(/^(NVIDIA( GeForce)?|AMD|Intel(\(R\))?)\s+/i, ""); // « RTX 4070 » says enough on one line
  const full = $derived(!compact || adjusting || reserveOpen);
  const lang = language();
  const placement = $derived(machine?.placement ?? null);
  const cards = $derived(machine?.gpus?.filter((gpu) => !gpu.integrated) ?? []);

  async function readAgain(): Promise<void> {
    try {
      machine = await api<Machine>("GET", "/machine");
    } catch (cause) {
      problem = explain(cause);
    }
    onchanged?.();
  }

  /** The read speed of the disk that holds the models, measured on one of them (a few seconds). */
  async function measure(): Promise<void> {
    measuring = true;
    problem = "";
    try {
      const { read_speed } = await api<{ read_speed: number | null }>("POST", "/machine/disk-speed", {});
      if (read_speed === null) problem = t("machine.disk_unmeasured");
      else await readAgain();
    } catch (cause) {
      problem = explain(cause);
    }
    measuring = false;
  }

  const wait = (ms: number): Promise<void> => new Promise((resolve) => setTimeout(resolve, ms));

  function explain(cause: unknown): string {
    if (cause instanceof ApiError) return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
    return t("error.generic", String(cause));
  }

  async function detect(): Promise<void> {
    for (let attempt = 0; attempt < 20 && alive; attempt += 1) {
      machine = await api<Machine>("GET", "/machine");
      if (machine.detected) {
        ondetected?.();
        return;
      }
      await wait(1500);
    }
    failed = true;
  }

  /** The memory a model may fill, given by the person (0 gives it back to the detection). */
  async function setBudget(value: number): Promise<void> {
    busy = true;
    try {
      problem = "";
      await api("PATCH", "/settings", { memory_budget_gb: value });
      machine = await api<Machine>("GET", "/machine");
      draft = null;
      onchanged?.();
    } catch (cause) {
      problem = explain(cause);
    }
    busy = false;
  }

  function save(event: SubmitEvent): void {
    event.preventDefault();
    if (draft) void setBudget(draft);
  }

  onMount(() => {
    detect().catch((cause) => (problem = explain(cause)));
    return () => {
      alive = false;
    };
  });
</script>

{#snippet kept(place: Place)}
  {#if placement && placement.reserve[place] > 0}<small>{t("machine.kept", memoryText(placement.reserve[place], lang))}</small>{/if}
{/snippet}

<div class="machine" class:compact aria-live="polite">
  {#if machine?.detected}
    {#if compact}
      <div class="strip">
        <h3>{t("guide.machine")}</h3>
        {#if placement}
          <ul class="summary" aria-label={t("machine.parts")}>
            {#each cards as card, index (index)}<li><i class="vram" aria-hidden="true"></i>{shortName(card.name)} · {t("placement.gb", memoryText(card.memory_gb * 2 ** 30, lang))}{#if index === 0 && !placement.unified}{@render kept("vram")}{/if}</li>{/each}
            <li><i class="ram" aria-hidden="true"></i>{t("placement.tank.ram")} {t("placement.gb", memoryText(placement.ram, lang))}{@render kept("ram")}</li>
            <li><i class="disk" aria-hidden="true"></i>{t(("machine.disk." + placement.disk.kind) as MessageKey)}{placement.disk.free === null ? "" : " · " + t("machine.free", memoryText(placement.disk.free, lang))}</li>
          </ul>
        {:else}
          <p class="summary">{machine.summary}</p>
        {/if}
        <button type="button" class="button quiet adjust" aria-expanded={full} aria-controls={uid + "-more"} onclick={() => ((adjusting = !full), (reserveOpen = false))}>{t("machine.adjust")}</button>
      </div>
      {#if placement && !placement.use && !full}<PcReserve machine={placement} canConfigure={may()} brief onchanged={() => void readAgain()} />{/if}
    {:else}
      <p class="muted">{t("guide.machine")}</p>
      <p class="summary">{machine.summary}</p>
    {/if}
    {#if full}<div class="more" id={uid + "-more"}>
    {#if placement}
      <ul class="parts" aria-label={t("machine.parts")}>
        {#each cards as card, index (index)}<li><Icon name="spark" size={16} />{card.name} · {t("placement.gb", memoryText(card.memory_gb * 2 ** 30, lang))}</li>{/each}
        <li><Icon name="list" size={16} />{t("placement.tank.ram")} {t("placement.gb", memoryText(placement.ram, lang))}{placement.ram_speed ? " · " + t("machine.per_second", formatBytes(placement.ram_speed, lang)) : ""}</li>
        <li>
          <Icon name="projects" size={16} />{t(("machine.disk." + placement.disk.kind) as MessageKey)}{placement.disk.free === null ? "" : " · " + t("machine.free", memoryText(placement.disk.free, lang))}{placement.disk.read_speed ? " · " + t("machine.per_second", formatBytes(placement.disk.read_speed, lang)) : ""}
          {#if may()}<button type="button" class="button quiet" disabled={measuring} onclick={measure}>{t(measuring ? "machine.disk_measuring" : "machine.disk_measure")}</button>{/if}
        </li>
      </ul>
      <PcReserve machine={placement} canConfigure={may()} bind:open={reserveOpen} onchanged={() => void readAgain()} />
    {/if}
    <details class="correct">
      <summary>{t("guide.correct")}</summary>
      <form onsubmit={save}>
        <label for="budget">{t("guide.budget_label")}</label>
        <input id="budget" type="number" min="1" max="4096" step="0.5" inputmode="decimal" bind:value={draft} aria-describedby="budget-help" />
        <p id="budget-help" class="muted">{t("guide.budget_help", machine.budget_gb ?? 0)}</p>
        <div class="actions">
          <button type="submit" class="button primary" disabled={!draft || busy}>{t("guide.budget_save")}</button>
          {#if machine.budget_set_gb}<button type="button" class="button" onclick={() => setBudget(0)} disabled={busy}>{t("guide.budget_reset")}</button>{/if}
        </div>
      </form>
    </details>
    </div>{/if}
  {:else if failed}
    <p class="warn">{t("guide.detect_failed")}</p>
  {:else}
    <p class="muted"><span class="dots" aria-hidden="true"><i></i><i></i><i></i></span> {t("guide.detecting")}</p>
  {/if}
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
</div>

<style>
  .machine {
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  .compact {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding-block: var(--space-2);
  }

  .strip {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-1) var(--space-4);
  }

  .strip h3 {
    margin: 0;
    font-size: var(--text-sm);
  }

  .strip .summary {
    display: flex;
    flex: 1 1 20rem;
    flex-wrap: wrap;
    gap: var(--space-1) var(--space-4);
    margin: 0;
    padding: 0;
    font-size: var(--text-sm);
    font-weight: var(--weight-normal);
    font-variant-numeric: tabular-nums;
    list-style: none;
  }

  .strip li {
    display: inline-flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0 var(--space-2);
  }

  .strip small {
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }

  /* the colours of the three tanks of the drawings below */
  .strip i {
    width: 0.6rem;
    height: 0.6rem;
    border-radius: var(--radius-pill);
  }

  .strip .vram {
    background: var(--color-vram);
  }

  .strip .ram {
    background: var(--color-ram);
  }

  .strip .disk {
    background: var(--color-ssd);
  }

  p {
    margin: 0;
  }

  .summary {
    font-weight: 600;
  }

  .parts {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
    margin: var(--space-2) 0 var(--space-3);
    padding: 0;
    list-style: none;
  }

  .parts li {
    display: inline-flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-1);
    min-height: 2rem;
    padding: 0 var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    font-size: var(--text-sm);
    font-variant-numeric: tabular-nums;
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .warn,
  .problem {
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-warning-soft);
    font-size: var(--text-sm);
  }

  .problem {
    margin-top: var(--space-2);
    border: 1px solid var(--color-danger);
    background: var(--color-danger-soft);
  }

  .correct {
    margin-top: var(--space-2);
    font-size: var(--text-sm);
  }

  .correct summary {
    min-height: var(--target);
    display: inline-flex;
    align-items: center;
    color: var(--color-accent-text);
    cursor: pointer;
  }

  .correct form {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    max-width: 20rem;
  }

  .correct input {
    min-height: var(--target);
    padding: 0 var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-surface);
    color: var(--color-text);
    font: inherit;
  }

  .correct .actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }
</style>
