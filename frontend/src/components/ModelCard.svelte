<script lang="ts">
  // One card for a model, the same wherever it is shown and whatever the engine (maintainer, 2026-11-21): its name and the name to download, whether
  // it fits this machine, whether its refusals were removed, what its name says (size, experts, quantisation, format, use), its size, a short
  // description, and the same buttons. The buttons that act (download after a confirmation, delete, use, precisions) come from the page that shows the
  // card, which knows how its engine does them; « Details » leads to the page of the model where it comes from.
  import type { Snippet } from "svelte";
  import { language, t, type MessageKey } from "../lib/messages";
  import { detailsLink, readName, type Use } from "../lib/model_card";

  import { downloadLabel, type Licence } from "../lib/library";
  import type { Compact } from "../lib/placement";
  import { comingFor, figures } from "../lib/activity";
  import { activity, stopActivity } from "../lib/activity_watch.svelte";
  import { may } from "../lib/rights.svelte";
  import DownloadRing from "./DownloadRing.svelte";
  import FitBar from "./FitBar.svelte";

  type Fit = { level: string; text: string; placement?: Compact } | null;
  let {
    name,
    reference,
    model = "",
    revision = "",
    sizeGb = null,
    approximate = false,
    fit = null,
    installed = false,
    inUse = false,
    incomplete = false,
    engine,
    summary = "",
    strengths = [],
    licence = null,
    loaded = false,
    asks = false,
    inPlace = false,
    extras = [],
    actions,
    more,
  }: {
    name: string;
    reference: string;
    model?: string; // the model this card stands for, when `reference` is one of its precisions
    revision?: string;
    sizeGb?: number | null;
    approximate?: boolean;
    fit?: Fit;
    installed?: boolean;
    inUse?: boolean;
    incomplete?: boolean;
    engine: string;
    summary?: string;
    strengths?: string[]; // the roles it is good at, when its source rates them (the catalogue of Lutin)
    licence?: Licence;
    loaded?: boolean; // in the memory of this machine now
    inPlace?: boolean; // its file is where another tool put it: Lutin only reads it
    extras?: { text: string; missing?: boolean }[]; // what completes it: its LoRA adapters, its helper model
    asks?: boolean; // not trusted: each of its actions asks the person (ADR 0059)
    actions?: Snippet;
    more?: Snippet; // what is done less often, after the buttons (the « … » menu and what it opens)
  } = $props();

  const lang = language();
  const facts = $derived(readName(name + " " + reference, revision));
  // While this model comes down, its card says how far it is, where the person pressed « Download », whatever the engine (maintainer, 2026-12-25).
  const coming = $derived(comingFor(activity.items, model, reference));
  const link = $derived(detailsLink(reference, engine));
  // the bar gives the same figures as the sentence, which stays on the badge and in the placement: it is written only when it says more
  const drawn = $derived(!!fit?.placement?.speed && fit.level !== "too_big");
  const number = (value: number): string => new Intl.NumberFormat(lang, { maximumFractionDigits: 1 }).format(value);

  function describe(): string {
    if (summary) return summary;
    const parts: string[] = [];
    if (facts.paramsB !== null) parts.push(facts.family ? t("card.desc.family", facts.family, number(facts.paramsB)) : t("card.desc.size", number(facts.paramsB)));
    if (facts.activeB !== null) parts.push(t("card.desc.experts", number(facts.activeB)));
    parts.push(t(("card.desc.use." + facts.uses[0]) as MessageKey));
    if (facts.bpw !== null) parts.push(t("card.desc.bpw", number(facts.bpw)));
    else if (facts.quant) parts.push(t("card.desc.quant", facts.quant));
    if (facts.uncensored) parts.push(t("card.desc.uncensored"));
    return parts.join(" ");
  }

  const useLabel = (use: Use): string => t(("card.use." + use) as MessageKey);
</script>

<li class="card model-card" class:installed class:current={inUse} data-model={model || reference}>
  <div class="head">
    <strong>{name}</strong>
    {#if inUse}<span class="tag">{t("models.in_use")}</span>{:else if installed}<span class="tag">{t("variants.installed")}</span>{/if}
    {#if fit}<span class={"fit " + fit.level} title={fit.text}>{t(("guide.fit." + fit.level) as MessageKey)}</span>{/if}
    {#if facts.uncensored}<span class="uncensored" title={t("card.uncensored_help")}>{t("card.uncensored")}</span>{/if}
    {#if asks}<span class="uncensored watched" title={t("trust.help")}>{t("trust.none")}</span>{/if}
    {#if loaded}<span class="tag">{t("emodels.loaded")}</span>{/if}
  </div>
  {#if !installed}<p class="download-name">{t("card.download_name")} <code>{downloadLabel(reference, revision)}</code></p>{/if}<!-- installed: its name is the title already -->
  <ul class="chips" aria-label={t("card.facts")}>
    {#if sizeGb}<li class="size">{approximate ? t("card.about_gb", number(sizeGb)) : t("card.gb", number(sizeGb))}</li>{/if}
    {#if facts.paramsB !== null}<li title={t("help.params")}>{t("card.params", number(facts.paramsB))}</li>{/if}
    {#if facts.activeB !== null}<li title={t("help.experts")}>{t("card.active", number(facts.activeB))}</li>{/if}
    {#if facts.bpw !== null}<li title={t("help.quant")}>{t("card.bpw", number(facts.bpw))}</li>{:else if facts.quant}<li title={t("help.quant")}>{facts.quant}</li>{/if}
    {#if facts.format}<li title={t(("help.format_" + facts.format) as MessageKey)}>{facts.format.toUpperCase()}</li>{/if}
    {#each facts.uses as use (use)}<li>{useLabel(use)}</li>{/each}
    {#if licence}<li class="licence" class:free={licence.free} title={t(licence.free ? "card.licence_free_help" : "card.licence_help")}>{licence.free ? t("card.licence_free", licence.name) : licence.name}</li>{/if}
    {#if inPlace}<li title={t("mfile.badge_help")}>{t("mfile.badge")}</li>{/if}
    {#each extras as extra, index (index)}<li class="extra" class:missing={extra.missing}>{extra.text}</li>{/each}
  </ul>
  <p class="summary">{describe()}</p>
  {#if strengths.length}<p class="plus">{t("models.cat.strong", strengths.map((role) => t(("guide.role." + role) as MessageKey)).join(", "))}</p>{/if}
  {#if fit?.placement}<FitBar placement={fit.placement} />{/if}
  {#if fit?.text && !drawn}<p class="muted">{fit.text}</p>{/if}
  {#if licence?.note}<p class="muted licence-note">{licence.note}</p>{/if}
  {#if incomplete}<p class="problem">{t("managed.incomplete")}</p>{/if}
  {#if coming}
    <div class="coming">
      <DownloadRing done={coming.done} total={coming.total} label={t("activity.progress", name)} />
      <p><strong>{t(activity.stopping.includes(coming.id) ? "activity.stopping" : coming.action === "copy_model" ? "mfile.state_copying" : "activity.coming")}</strong><span class="muted">{figures(coming, activity.speeds[coming.id] ?? 0, language())}</span></p>
      {#if coming.stop && may()}<button type="button" class="button quiet" disabled={activity.stopping.includes(coming.id)} title={t("activity.stop_help")} onclick={() => coming && void stopActivity(coming)}>{t("activity.stop")}<span class="visually-hidden"> {name}</span></button>{/if}
    </div>
  {/if}
  <div class="actions" class:waiting={!!coming}>
    {@render actions?.()}
    {#if link}<a class="button quiet" href={link} target="_blank" rel="noopener noreferrer">{t("card.details")}<span class="visually-hidden"> {name}</span></a>{/if}
    {@render more?.()}
  </div>
</li>

<style>
  .coming {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-accent-soft);
  }

  .coming p {
    display: flex;
    flex: 1;
    flex-direction: column;
    min-width: 0;
    margin: 0;
    font-variant-numeric: tabular-nums;
  }

  .coming .muted {
    font-size: var(--text-sm);
  }

  /* the choice is made: its buttons come back when the download ends or stops */
  .actions.waiting :global(.button.primary) {
    display: none;
  }

  .model-card {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    list-style: none;
  }

  .model-card.installed,
  .model-card.current {
    border-color: var(--color-accent-soft);
  }

  .head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .head strong {
    overflow-wrap: anywhere;
  }

  p {
    margin: 0;
  }

  .download-name,
  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    overflow-wrap: anywhere;
  }

  .download-name,
  .licence-note {
    font-size: var(--text-xs);
  }

  .chips .free {
    border-color: transparent;
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
  }

  .summary {
    max-width: var(--measure);
  }

  .plus {
    color: var(--color-accent-text);
    font-size: var(--text-sm);
  }

  .problem {
    color: var(--color-danger);
  }

  .tag,
  .fit,
  .uncensored {
    padding: 0 var(--space-2);
    border-radius: var(--radius-pill);
    font-size: var(--text-xs);
    font-weight: 600;
  }

  .tag {
    background: var(--color-surface-raised);
  }

  .fit.comfortable,
  .fit.good {
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
  }

  .fit.tight {
    background: var(--color-warning-soft);
    color: var(--color-text);
  }

  .fit.too_big {
    background: var(--color-danger);
    color: var(--color-on-accent);
  }

  .uncensored {
    border: 1px solid var(--color-warning);
    color: var(--color-text);
  }

  .chips {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .chips li {
    padding: 0 var(--space-2);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-pill);
    font-size: var(--text-xs);
  }

  .chips .extra {
    border-color: var(--color-accent);
    overflow-wrap: anywhere;
  }

  .chips .missing {
    border-color: var(--color-danger);
    color: var(--color-danger);
  }

  .chips .size {
    font-weight: 600;
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  /* Up to four buttons (use, other precisions, delete, details): on one row when the row is wide enough for them in any font (30rem), two
     by two below, never one alone on a second row. The switch is made by the width of the row itself, not by the width of the screen
     (the « albatross » rule): the basis is 0 above 30rem, so they share the row, and huge below, so each takes its half (max-width). Before,
     a free wrap left « Details » alone as soon as the font was wider than Segoe UI (Linux). The buttons come from the screens that draw the
     card, hence :global. */
  .actions :global(.button) {
    padding-inline: var(--space-3);
    font-size: var(--text-sm);
  }

  .actions > :global(.button) {
    align-self: stretch; /* a label on two lines does not leave its neighbours shorter */
    flex: 1 1 calc((30rem - 100%) * 999);
    max-width: calc(50% - var(--space-2) / 2);
    min-width: 0; /* a long label goes on two lines rather than push its button alone onto a row */
    white-space: normal;
    justify-content: center;
    text-align: center;
  }

  /* More than four (a model not trusted has one more, an installed one shows where it sits): three to a row when the row holds them, never six
     squeezed on one; a very wide row takes them all. The last row shares what is left. */
  .actions {
    container-type: inline-size;
  }

  @container (min-width: 22rem) and (max-width: 44rem) {
    .actions:has(> :global(.button:nth-child(5))) > :global(.button),
    .actions:has(> :global(.button:nth-child(5))) > :global(.button:last-child:nth-child(odd)) {
      flex: 1 1 30%;
      max-width: 100%;
    }
  }

  /* an odd last button takes the whole row it is alone on */
  .actions > :global(.button:last-child:nth-child(odd)) {
    max-width: 100%;
  }

  /* The « … » menu: a small square at the end of the row, never stretched. With it the buttons are three at most, so they share one row. */
  .actions > :global(.others) {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex: 0 0 auto;
    align-self: stretch;
    min-width: 2.5rem;
    min-height: 2.5rem;
    padding: 0;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: transparent;
    color: var(--color-text-muted);
    cursor: pointer;
  }

  .actions > :global(.others:hover),
  .actions > :global(.others[data-state="open"]) {
    background: var(--color-surface-raised);
    color: var(--color-text);
  }

  .actions:has(> :global(.others)) > :global(.button) {
    flex: 1 1 5rem;
    max-width: none;
  }

  /* What a screen puts there besides its buttons (the list of precisions to download, a reason, a confirmation): a row of its own, read
     from the left. 2.0.0rc1 gave them the buttons' rule, and the list of precisions became a centred column of half the card. */
  .actions > :global(:not(.button):not(.others)) {
    flex: 1 1 100%;
    max-width: 100%;
    text-align: start;
  }
</style>
