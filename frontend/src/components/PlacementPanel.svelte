<script lang="ts">
  // One model before (or after) it is installed: its precisions with the one to take, the three tanks, the speed, the length of the conversation, what
  // stands in the way with the ways out, and the download (ROADMAP_V3 E.3, the mock-up « Modèles »). The server plans (`/engines/{id}/models/plan`);
  // this panel asks again when a choice changes and draws the answer. The plan before stays while the next one comes.
  import { onDestroy, untrack } from "svelte";
  import Icon from "./Icon.svelte";
  import ModelLimits from "./ModelLimits.svelte";
  import Reservoirs from "./Reservoirs.svelte";
  import SpeedGauge from "./SpeedGauge.svelte";
  import SpeedSearch from "./SpeedSearch.svelte";
  import { api, ApiError } from "../lib/api";
  import { downloadLabel, nameHere, variantsPath, type Entry } from "../lib/library";
  import { language, t, type MessageKey } from "../lib/messages";
  import { memoryText, contextSteps, faithfulness, lighter, planPath, precisionName, type PlanAnswer } from "../lib/placement";

  let {
    engine,
    entry,
    canConfigure,
    busy = false,
    revised = 0,
    ondownload,
    onadvised,
    onreserve,
    onmeasured,
    onclose,
  }: {
    engine: string;
    entry: Entry;
    canConfigure: boolean;
    busy?: boolean;
    revised?: number; // changes when what the PC keeps changed: the plan is asked again
    ondownload: (ref: string, revision: string) => void;
    onadvised?: (variant: Entry) => void; // the precision to take is known: the card beside offers the same one
    onreserve?: () => void; // shows where to keep less for the rest of the PC
    onmeasured?: () => void; // the lists show the new figures too
    onclose?: () => void;
  } = $props();

  const lang = language();
  const uid = $props.id();
  const gb = (value: number | null): string => (value === null ? "?" : new Intl.NumberFormat(lang, { maximumFractionDigits: 1 }).format(value));

  let variants = $state.raw<Entry[]>([]); // raw: a precision is recognised by being the same object
  let variantsProblem = $state("");
  let looking = $state(false);
  let picked = $state.raw<Entry | null>(null); // the precision chosen here; none: the model as its card shows it
  let context = $state(0); // 0: the length set for the conversations
  let sliding = $state<number | null>(null);
  let insist = $state(false);
  let exact = $state(false);
  let answer = $state<PlanAnswer | null>(null);
  let problem = $state("");
  let asking = $state(false); // the download waits for its second click
  let waiting = $state(false);
  let alive = true;
  let seq = 0;
  let timer: ReturnType<typeof setTimeout> | undefined;
  onDestroy(() => {
    alive = false;
    clearTimeout(timer);
  });

  const shown = $derived(picked ?? entry);
  const sorted = $derived(variants.filter((one) => one.size_gb !== null).sort((a, b) => (a.size_gb ?? 0) - (b.size_gb ?? 0)));
  // A repository publishes up to twenty precisions: those around the advised one first, so that the tanks stay in view.
  const NEAR = 4;
  let everyPrecision = $state(false);
  const from = $derived(Math.min(Math.max(0, sorted.findIndex((one) => one.advised) - 1), Math.max(0, sorted.length - NEAR)));
  const listed = $derived(everyPrecision || sorted.length <= NEAR + 1 ? sorted : sorted.filter((one, index) => (index >= from && index < from + NEAR) || one === picked));
  const plan = $derived(answer?.plan ?? null);
  let usual = $state(0); // the length set for the conversations: one of the choices, whatever it is
  const steps = $derived([...new Set([...contextSteps(answer?.model.context_max || 131072), ...(usual ? [usual] : [])])].sort((a, b) => a - b));
  const step = $derived(sliding ?? nearest(context || usual || 32768));
  const blocked = $derived(plan?.level === "blocked");
  const ways = $derived([...new Set(plan?.notes.flatMap((note) => note.ways) ?? [])]);
  const smaller = $derived(lighter(sorted, shown));
  // a repository is downloaded in one of its files: without its list there is nothing to take
  const takeable = $derived(!entry.has_variants || engine === "ollama" || picked !== null);
  const possible = $derived(!shown.installed && takeable && !blocked && (shown.download.possible || (!!shown.download.insist && insist)));

  function nearest(length: number): number {
    const at = steps.findIndex((one) => one >= length);
    return at < 0 ? steps.length - 1 : at;
  }

  function explain(cause: unknown): string {
    if (cause instanceof ApiError) {
      if (cause.code === "offline") return t("emodels.offline");
      return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
    }
    return t("error.generic", String(cause));
  }

  // The models of the catalogue have the name of ollama.com, which offers each of them in several precisions; llama.cpp downloads them too.
  const several = (): boolean => !entry.installed && (entry.has_variants || (["ollama", "llamacpp"].includes(engine) && /^[^/]+:[^/]+$/.test(entry.id)));

  async function loadVariants(): Promise<void> {
    looking = true;
    try {
      const found = (await api<{ variants: Entry[] }>("GET", variantsPath(engine, entry.id))).variants;
      if (!alive) return;
      variants = found;
      const advised = found.find((one) => one.advised);
      if (advised) onadvised?.(advised);
      picked = advised ?? (!entry.id.includes("/") ? null : (found.find((one) => one.download.possible) ?? found[0] ?? null));
    } catch (cause) {
      if (alive) variantsProblem = explain(cause); // offline, a site that does not answer: the model is planned as its card shows it
    } finally {
      looking = false;
    }
  }

  async function ask(): Promise<void> {
    const mine = ++seq;
    waiting = true;
    const one = shown;
    try {
      const found = await api<PlanAnswer>("GET", planPath(engine, {
        ref: nameHere(one), revision: one.revision, size: one.size_gb ? one.size_gb * 1e9 : undefined, installed: one.installed, context: context || undefined, insist, exact,
      }));
      if (!alive || mine !== seq) return;
      if (!found.detected) {
        timer = setTimeout(() => void ask(), 1500); // the machine is being measured
        return;
      }
      if (!context) usual = found.plan.wanted_context;
      answer = found;
      problem = "";
    } catch (cause) {
      if (alive && mine === seq) problem = explain(cause);
    }
    if (alive && mine === seq) waiting = false;
  }

  // The precisions first: the plan shown is then the one of the precision to take, not of the model « in general ».
  let ready = $state(false);
  $effect(() => {
    void untrack(async () => {
      if (several()) await loadVariants();
      ready = true;
    });
  });

  $effect(() => {
    void [shown, context, insist, exact, revised];
    if (ready) untrack(() => void ask());
  });

  function pick(variant: Entry): void {
    picked = variant;
    insist = exact = asking = false;
  }

  function slide(index: number): void {
    sliding = index;
    clearTimeout(timer);
    timer = setTimeout(() => {
      context = steps[index];
      sliding = null;
    }, 200);
  }

  let measuring = $state(false);

  /** A short answer of this model, timed: the plan then shows what this PC gives, and predicts the other models better. */
  async function measure(): Promise<void> {
    measuring = true;
    problem = "";
    try {
      await api("POST", `/engines/${encodeURIComponent(engine)}/measure`, { model: nameHere(shown), mode: "quick" });
      let state = { running: true, error: "" };
      while (alive && state.running) {
        await new Promise((done) => setTimeout(done, 1000));
        state = await api<{ running: boolean; error: string }>("GET", "/engines/measures");
      }
      await ask();
      onmeasured?.();
      if (state.error) problem = state.error;
    } catch (cause) {
      if (alive) problem = explain(cause);
    }
    measuring = false;
  }

  /** What stayed free at the tightest moment of the measure, in words. */
  function tightest(free: { ram: number | null; vram: number | null }): string {
    if (free.vram === null) return t("placement.tightest_ram", memoryText(free.ram ?? 0, lang));
    return free.ram === null ? t("placement.tightest_vram", memoryText(free.vram, lang)) : t("placement.tightest", memoryText(free.vram, lang), memoryText(free.ram, lang));
  }

  const count = (value: number): string => new Intl.NumberFormat(lang).format(value);
</script>

<section class="placement-panel" aria-labelledby={uid + "-title"} aria-busy={waiting || looking} data-model={entry.id}>
  <header>
    <div>
      <h3 id={uid + "-title"}>{entry.name}</h3>
      <p class="muted">{t(shown.installed ? "placement.title_installed" : "placement.title")}</p>
    </div>
    {#if onclose}<button type="button" class="button quiet close" onclick={onclose}><Icon name="close" size={18} /><span class="visually-hidden">{t("placement.close")}</span></button>{/if}
  </header>

  {#if looking}<p class="muted" role="status">{t("placement.precisions_loading")}</p>{/if}
  {#if sorted.length}
    <fieldset class="precisions">
      <legend>{t("placement.precisions")} <small>{t("placement.precisions_help")}</small></legend>
      <div class="choices">
        {#each listed as variant (variant.id + "@" + variant.revision)}
          {@const faith = faithfulness(precisionName(variant.revision, variant.name))}
          <label class:no={variant.fit?.level === "too_big"} title={variant.fit?.text}>
            <input type="radio" name={uid + "-precision"} checked={variant === picked} onchange={() => pick(variant)} />
            <span class="line"><b>{precisionName(variant.revision, variant.name)}</b>{#if variant.advised}<span class="advised">{t("emodels.advised")}</span>{/if}</span>
            <span class="line muted">
              <span>{t("card.gb", gb(variant.size_gb))}</span>
              {#if faith}<span class="faith" role="img" aria-label={t("placement.faith", faith)}>{#each [1, 2, 3, 4, 5] as dot (dot)}<i class:on={dot <= faith}></i>{/each}</span>{/if}
            </span>
            {#if variant.fit}<span class={"state " + variant.fit.level}>{t(("placement.level." + variant.fit.level) as MessageKey)}</span>{/if}
          </label>
        {/each}
      </div>
      {#if listed.length < sorted.length}<button type="button" class="button quiet every" onclick={() => (everyPrecision = true)}>{t("placement.every_precision", sorted.length)}</button>{/if}
      {#if picked?.advised}<p class="why"><Icon name="spark" size={16} /><span>{t(("placement.why." + picked.advised) as MessageKey)}</span></p>{/if}
    </fieldset>
  {:else if variantsProblem}
    <p class="muted">{t("placement.precisions_unknown", variantsProblem)}</p>
  {/if}

  {#if plan && answer}
    <div class="drawing" class:stale={waiting}>
      <Reservoirs {plan} />
      <SpeedGauge speed={plan.speed} estimated={plan.estimated} measured={plan.measured} />
    </div>
    <!-- blocked: the first note says the same, in red -->
    <p class={blocked ? "visually-hidden" : "summary"} role="status">{plan.summary}</p>
    {#if plan.measured?.least_free}<p class="muted">{tightest(plan.measured.least_free)}</p>{/if}
    {#if answer.model.mixture && !blocked}<p class="muted">{t("placement.mixture")}</p>{/if}

    {#if steps.length > 1}
      <div class="context">
        <label for={uid + "-context"}>{t("placement.context")}</label>
        <input id={uid + "-context"} type="range" min="0" max={steps.length - 1} step="1" value={step} aria-valuetext={t("placement.context_value", count(steps[step]))} oninput={(event) => slide(Number(event.currentTarget.value))} />
        <output for={uid + "-context"}>{t("placement.context_value", count(steps[step]))}</output>
      </div>
    {/if}

    {#if plan.notes.length}
      <ul class="notes" aria-label={t("placement.notes")}>
        {#each plan.notes as note (note.code)}
          <li class:blocks={note.blocks}><Icon name={note.blocks ? "revoke" : "info"} size={18} /><span>{#if note.blocks}<b>{t("placement.blocks")}</b>{" "}{/if}{note.text}</span></li>
        {/each}
      </ul>
      <div class="actions ways">
        {#if ways.includes("smaller") && smaller}<button type="button" class="button" onclick={() => pick(smaller)}>{t("placement.way.smaller", precisionName(smaller.revision, smaller.name), gb(smaller.size_gb))}</button>{/if}
        {#if ways.includes("reserve") && onreserve}<button type="button" class="button" onclick={onreserve}>{t("placement.way.reserve")}</button>{/if}
        {#if ways.includes("engine")}<a class="button" href="#/models/engines">{t("placement.way.engine")}</a>{/if}
        {#if ways.includes("other_disk")}<a class="button" href="#/models/engines">{t("placement.way.other_disk")}</a>{/if}
        {#if ways.includes("insist") && !insist}<button type="button" class="button" onclick={() => (insist = true)}>{t("placement.way.insist")}</button>{/if}
      </div>
    {/if}

    {#if plan.measured?.slower || plan.measured?.redo}
      <ul class="notes watch" aria-label={t("placement.notes")}><li><Icon name="info" size={18} /><span>{plan.measured.slower || plan.measured.redo}</span></li></ul>
    {/if}

    <div class="actions last">
      {#if shown.installed}
        {#if measuring}
          <span class="muted" role="status"><span class="dots" aria-hidden="true"><i></i><i></i><i></i></span> {t("placement.measuring")}</span>
        {:else}
          <span class="muted">{t("placement.installed")}</span>
          {#if canConfigure && !blocked}<button type="button" class="button" title={t("placement.measure_help")} onclick={measure}>{t(plan.measured ? "placement.measure_again" : "placement.measure")}</button>{/if}
        {/if}
      {:else if asking && possible}
        <span class="confirm" role="group" aria-label={downloadLabel(shown.id, shown.revision)}>
          <span>{t("variants.confirm", downloadLabel(shown.id, shown.revision), gb(shown.size_gb))}</span>
          <button type="button" class="button primary" disabled={busy} onclick={() => ((asking = false), ondownload(shown.id, shown.revision))}>{t("models.download")}</button>
          <button type="button" class="button" onclick={() => (asking = false)}>{t("chat.cancel")}</button>
        </span>
      {:else if possible && canConfigure}
        <button type="button" class="button primary" disabled={busy} onclick={() => (asking = true)}>{t("placement.install", gb(shown.size_gb))}</button>
      {:else if !blocked && !shown.download.possible}
        <span class="muted">{shown.download.reason}</span>
      {/if}
      {#if answer.model.read}
        <span class="muted">{t("placement.read", answer.model.architecture, answer.model.layers)}{answer.model.experts ? " " + t("placement.read_experts", answer.model.experts, answer.model.experts_used) : ""}</span>
      {:else if !shown.installed && !exact && takeable}
        <button type="button" class="button quiet" title={t("placement.verify_help")} onclick={() => (exact = true)}>{t("placement.verify")}</button>
      {:else if exact && !waiting}
        <span class="muted">{t("placement.verify_none")}</span>
      {/if}
    </div>
    {#if engine === "llamacpp" && shown.installed && !blocked}<SpeedSearch model={nameHere(shown)} {canConfigure} waiting={measuring} onchanged={() => void ask()} />{/if}
    {#if shown.installed && !blocked}<ModelLimits {engine} model={nameHere(shown)} {canConfigure} waiting={measuring} />{/if}
  {:else if !problem}
    <p class="muted" role="status"><span class="dots" aria-hidden="true"><i></i><i></i><i></i></span> {t("placement.working")}</p>
  {/if}
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
</section>

<style>
  .placement-panel {
    container: placement / inline-size;
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
    min-width: 0;
    padding: var(--space-4) var(--space-5);
    border: 1px solid var(--color-accent);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    box-shadow: var(--shadow-2);
  }

  header {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: var(--space-3);
  }

  h3,
  p,
  fieldset {
    margin: 0;
  }

  h3 {
    font-size: var(--text-lg);
    overflow-wrap: anywhere;
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .precisions {
    padding: 0;
    border: 0;
    min-width: 0;
  }

  .precisions legend {
    margin-bottom: var(--space-2);
    padding: 0;
    font-weight: var(--weight-strong);
  }

  .precisions legend small {
    color: var(--color-text-muted);
    font-weight: var(--weight-normal);
  }

  .choices {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(7.5rem, 1fr));
    gap: var(--space-2);
    max-height: 17rem;
    overflow-y: auto;
    padding: 2px;
  }

  .choices label {
    position: relative;
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    min-height: var(--target);
    padding: var(--space-1) var(--space-2);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    font-size: var(--text-sm);
    cursor: pointer;
    transition: border-color var(--motion-fast);
  }

  .choices label:hover {
    border-color: var(--color-border-strong);
  }

  .choices label:has(input:checked) {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
  }

  .choices label:has(input:focus-visible) {
    outline: 2px solid var(--color-focus);
    outline-offset: 1px;
  }

  .choices input {
    position: absolute;
    inset: 0;
    margin: 0;
    opacity: 0;
    cursor: pointer;
  }

  .choices .line {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 0 var(--space-2);
  }

  .choices b {
    font-family: var(--font-mono);
    font-size: var(--text-xs);
    overflow-wrap: anywhere;
  }

  .choices .muted {
    font-size: var(--text-xs);
  }

  .advised {
    padding: 0 var(--space-2);
    border-radius: var(--radius-pill);
    background: var(--color-accent);
    color: var(--color-on-accent);
    font-size: var(--text-2xs);
    font-weight: var(--weight-strong);
  }

  .faith {
    display: inline-flex;
    gap: 2px;
  }

  .faith i {
    width: 0.4rem;
    height: 0.4rem;
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
  }

  .faith i.on {
    border-color: var(--color-accent);
    background: var(--color-accent);
  }

  .state {
    font-size: var(--text-xs);
    font-weight: var(--weight-strong);
  }

  .state.comfortable,
  .state.good {
    color: var(--color-accent-text);
  }

  .state.too_big {
    color: var(--color-danger);
  }

  .why {
    display: flex;
    align-items: flex-start;
    gap: var(--space-2);
    margin-top: var(--space-2);
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .drawing {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    align-items: center;
    gap: var(--space-4);
    transition: opacity var(--motion-base);
  }

  .drawing.stale {
    opacity: 0.6;
  }

  @container placement (min-width: 30rem) {
    .drawing {
      grid-template-columns: minmax(0, 1fr) 11.5rem;
    }
  }

  .summary {
    padding: var(--space-3) var(--space-4);
    border-radius: var(--radius-md);
    background: var(--color-surface-raised);
    font-weight: var(--weight-strong);
  }

  .context {
    display: grid;
    grid-template-columns: auto minmax(6rem, 1fr) auto;
    align-items: center;
    gap: var(--space-2) var(--space-3);
    font-size: var(--text-sm);
  }

  .context input {
    min-height: var(--target);
    width: 100%;
  }

  .context output {
    min-width: 7.5rem;
    text-align: end;
    font-weight: var(--weight-strong);
    font-variant-numeric: tabular-nums;
  }

  @container placement (max-width: 30rem) {
    .context {
      grid-template-columns: 1fr auto;
    }

    .context input {
      grid-row: 2;
      grid-column: 1 / -1;
    }
  }

  .notes {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .notes li {
    display: flex;
    align-items: flex-start;
    gap: var(--space-2);
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-warning-soft);
    font-size: var(--text-sm);
  }

  .notes li.blocks {
    background: var(--color-danger-soft);
  }

  .actions,
  .confirm {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  /* always in view when the panel scrolls beside the list */
  .last {
    position: sticky;
    bottom: 0;
    margin: 0 calc(-1 * var(--space-5)) calc(-1 * var(--space-4));
    padding: var(--space-3) var(--space-5);
    border-block-start: 1px solid var(--color-border);
    border-radius: 0 0 var(--radius-lg) var(--radius-lg);
    background: var(--color-surface);
  }

  .ways:empty {
    display: none;
  }

  .problem {
    color: var(--color-danger);
  }
</style>
