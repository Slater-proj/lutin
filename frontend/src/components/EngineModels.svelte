<script lang="ts" module>
  // « Uncensored only » holds for the recommended models and for the search: ticked in one, it is in the other.
  const choice = $state({ uncensored: false });
</script>

<script lang="ts">
  // The models of the engine in use, the same page for every engine (ADR 0020, stage 3), in three parts: « recommended » (what this machine runs well,
  // at most five), « search » (the source of the engine: the catalogue of Lutin then ollama.com or Hugging Face, or the catalogue of the server Lutin
  // manages) and « installed » (use, in memory or not, delete after a second click). Every model is drawn by ModelCard and either has a Download
  // button, which waits for a second click that says its size, or says why it cannot be downloaded. The routes are `/engines/{id}/models*`. What
  // only Ollama and llama.cpp have (the guide, the proposals, the form by name) is around this component on the Models screen; the catalogue of
  // Lutin, grouped by family, is given as `children` and shown in the search until words are searched.
  import { onDestroy, untrack, type Snippet } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { readName } from "../lib/model_card";
  import { bestVariant, canDownload, checkPath, downloadBody, downloadLabel, downloadPath, entryKey, installedPath, recommendedPath, removePath, searchPath, sizesShown, variantsPath, type Entry } from "../lib/library";
  import { language, t, type MessageKey } from "../lib/messages";
  import { byUse } from "../lib/model_card";
  import AddModelFile from "./AddModelFile.svelte";
  import Icon from "./Icon.svelte";
  import Menu, { type MenuLine } from "./Menu.svelte";
  import MachineSummary from "./MachineSummary.svelte";
  import ModelCard from "./ModelCard.svelte";
  import { activity } from "../lib/activity_watch.svelte";
  import ModelExtras from "./ModelExtras.svelte";
  import ModelHelp from "./ModelHelp.svelte";
  import ModelVariants from "./ModelVariants.svelte";
  import PlacementPanel from "./PlacementPanel.svelte";

  type Part = "recommended" | "search" | "installed";
  let {
    engine,
    engineName,
    part,
    canConfigure,
    installedKey = "",
    onchanged,
    onstarted,
    children,
  }: {
    engine: string;
    engineName: string;
    part: Part;
    canConfigure: boolean;
    installedKey?: string; // changes when the Models screen sees another list of models (a download ended): the installed part is read again
    onchanged: () => void;
    onstarted: () => void;
    children?: Snippet;
  } = $props();

  const MANAGED: readonly string[] = ["exllamav3", "lmstudio", "colibri"];
  const managed = $derived(MANAGED.includes(engine));
  const external = $derived(engine === "openai"); // a server reached by its address: its models are its own
  const lang = language();
  const gb = (value: number | null): string => (value === null ? "?" : new Intl.NumberFormat(lang, { maximumFractionDigits: 1 }).format(value));

  let installed = $state<Entry[] | null>(null);
  const installedByUse = $derived(installed ? byUse(installed, (entry) => entry.name) : []);
  let trust = $state<Record<string, boolean>>({}); // what the person chose, model by model (ADR 0059)
  let loaded = $state(""); // the model in the memory of this machine now, when the engine can say it
  let recommended = $state<Entry[] | null>(null); // null while it is looked for
  let recommendedProblem = $state("");
  let outside = $state(false); // a llama.cpp started without Lutin: no model can be put there
  let detecting = $state(false); // the machine is being measured: the recommendations come a few seconds later
  let detectTries = 0;
  let recommendedSeq = 0; // the answer to an earlier question is dropped: it would replace the right one
  let alive = true; // a retry planned when the screen leaves must not read again
  onDestroy(() => (alive = false));
  let found = $state<Entry[] | null>(null); // null until a search is asked
  let more = $state(false);
  let page = $state(1);
  let words = $state("");
  let order = $state<"recent" | "popular">("recent");
  let community = $state(false);
  let capability = $state("");
  let fitsHere = $state(true);
  let variants = $state<Record<string, Entry[]>>({});
  let proposals = $state<Entry[] | null>(null);
  let updates = $state<Entry[] | null>(null);
  let completing = $state(""); // llama.cpp: the installed model whose adapters and helper model are open
  let precisions = $state(""); // Ollama: the installed model whose other precisions are open
  let other = $state({ repo: "", revision: "" });
  let asking = $state(""); // the download or the deletion waiting for its second click
  let busy = $state(false);
  let notice = $state("");
  let problem = $state("");
  // The model whose placement is open: the first of the recommended ones on a wide screen, then the one the person asks for.
  let opened = $state<string | null>(null);
  // The precision its open placement advises, by card: the card shows and downloads that one, not the default precision of the model.
  let advisedHere = $state.raw<Record<string, Entry>>({});
  let reserveOpen = $state(false);
  let revised = $state(0); // bumped when what the PC keeps changes: the open plan is asked again
  const beside = matchMedia("(min-width: 1100px)").matches;
  const openedKey = $derived(opened ?? (part === "recommended" && beside && recommended?.length ? "recommended:" + entryKey(recommended[0]) : ""));

  function takeAdvised(key: string, variant: Entry): void {
    if (asking === key || variant.installed || !canDownload(variant)) return; // the size being confirmed does not change under the pointer
    advisedHere = { ...advisedHere, [key]: variant };
  }

  /** The figures kept for the rest of the PC are with the machine, at the top of the recommended models. */
  function showReserve(): void {
    if (part !== "recommended") {
      location.hash = "#/models/recommended";
      return;
    }
    reserveOpen = true;
    requestAnimationFrame(() => document.querySelector(".pc-reserve")?.scrollIntoView({ block: "nearest" }));
  }

  const shown = $derived(found ? sizesShown(found, fitsHere) : []);
  const hidden = $derived((found?.length ?? 0) - shown.length);

  function explain(cause: unknown): string {
    if (cause instanceof ApiError) {
      if (cause.code === "offline") return t("emodels.offline");
      return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
    }
    return t("error.generic", String(cause));
  }

  async function act(action: () => Promise<void>): Promise<void> {
    if (busy) return;
    busy = true;
    problem = "";
    try {
      await action();
    } catch (cause) {
      problem = explain(cause);
    }
    busy = false;
  }

  async function loadInstalled(): Promise<void> {
    try {
      installed = (await api<{ models: Entry[] }>("GET", installedPath(engine))).models;
    } catch (cause) {
      problem = explain(cause);
      return;
    }
    api<{ models: Record<string, boolean> }>("GET", "/models/trust")
      .then((answer) => (trust = answer.models))
      .catch(() => {}); // the rule itself is the server's: only the button would say the default
    api<{ model: string; known: boolean; loaded: boolean }>("GET", "/models/loaded")
      .then((answer) => (loaded = answer.known && answer.loaded ? answer.model : ""))
      .catch(() => (loaded = "")); // an engine that cannot say: nothing is shown rather than a « not loaded » that may be wrong
  }

  const trusted = (name: string): boolean => trust[name] ?? !readName(name).uncensored;

  /** What is done once in a while with an installed model, behind one button: the card keeps « Use » and where it goes. */
  function othersOf(entry: Entry): MenuLine[] {
    const lines: MenuLine[] = [];
    if (engine === "ollama" && /^[\w.\-/]+:[\w.]+$/.test(entry.name)) lines.push({ label: t("variants.open"), icon: "models", checked: precisions === entry.name, onselect: () => (precisions = precisions === entry.name ? "" : entry.name) });
    if (!canConfigure) return lines;
    if (entry.adapters && !entry.missing) lines.push({ label: t("extras.open"), icon: "plus", checked: completing === entry.name, onselect: () => (completing = completing === entry.name ? "" : entry.name) });
    lines.push({ label: t(trusted(entry.name) ? "trust.take" : "trust.give"), icon: "check", hint: t("trust.short"), disabled: busy, onselect: () => void setTrust(entry.name, !trusted(entry.name)) });
    if (entry.removable && asking !== "delete:" + entry.name) lines.push({ separator: true }, { label: t(entry.in_place ? "mfile.forget" : "models.delete"), icon: "trash", danger: true, disabled: busy, onselect: () => (asking = "delete:" + entry.name) });
    return lines;
  }

  function setTrust(name: string, value: boolean): Promise<void> {
    return act(async () => {
      trust = (await api<{ models: Record<string, boolean> }>("PUT", "/models/trust", { model: name, trusted: value })).models;
      notice = t(value ? "trust.given" : "trust.taken", name);
    });
  }

  /** The models this machine runs well: read apart, it can take a few seconds (the exact sizes are asked to the catalogue). */
  async function loadRecommended(): Promise<void> {
    const seq = ++recommendedSeq;
    recommendedProblem = "";
    try {
      const answer = await api<{ models: Entry[]; detecting?: boolean; outside?: boolean }>("GET", recommendedPath(engine, choice.uncensored));
      if (seq !== recommendedSeq) return;
      detecting = !!answer.detecting && detectTries < 20; // about a minute at most: a machine that cannot be measured then says « nothing fits »
      outside = !!answer.outside;
      recommended = detecting ? null : answer.models;
      if (detecting) {
        detectTries += 1;
        setTimeout(() => {
          if (alive && part === "recommended") void loadRecommended();
        }, 3000);
      }
    } catch (cause) {
      if (seq !== recommendedSeq) return;
      recommended = [];
      recommendedProblem = explain(cause);
    }
  }

  $effect(() => {
    void installedKey; // read again when the Models screen sees another list of models
    void activity.ended; // or when a download ended, whatever the engine
    if (part === "installed") void loadInstalled();
  });

  $effect(() => {
    void activity.ended; // a model that has just come is no longer to be downloaded
    if (part === "recommended" && !external) void loadRecommended();
  });

  // The search shows what the source offers as soon as it opens, for every engine (the catalogue of Lutin then ollama.com, Hugging Face, the catalogue of
  // the server), instead of an empty page until words are typed.
  $effect(() => {
    if (part === "search" && !external && found === null) untrack(() => void search()); // what is typed meanwhile does not start it again
  });

  let endedSeen = activity.ended;
  $effect(() => {
    if (activity.ended === endedSeen) return;
    endedSeen = activity.ended;
    if (part === "search" && page === 1) untrack(() => void search());
  });

  // A search is not one of the actions that wait for each other: the one the page starts when it opens must not swallow the one the person asks for.
  // A new search replaces the one running; the answer of a search that was replaced is dropped.
  let searchSeq = 0;
  let searching = $state(false);
  async function search(next = 1): Promise<void> {
    const seq = ++searchSeq;
    searching = true;
    problem = "";
    try {
      const ordered = engine === "ollama" || (managed && engine !== "colibri");
      const path = searchPath(engine, {
        words,
        uncensored: choice.uncensored,
        page: next,
        order: ordered ? order : undefined,
        community: managed && community,
        capability: engine === "ollama" ? capability : "",
      });
      const answer = await api<{ models: Entry[]; more: boolean }>("GET", path);
      if (seq !== searchSeq) return;
      found = next === 1 ? answer.models : [...(found ?? []), ...answer.models];
      more = answer.more;
      page = next;
    } catch (cause) {
      if (seq === searchSeq) problem = explain(cause);
    } finally {
      if (seq === searchSeq) searching = false;
    }
  }

  const showVariants = (entry: Entry): Promise<void> =>
    act(async () => {
      variants = { ...variants, [entryKey(entry)]: (await api<{ variants: Entry[] }>("GET", variantsPath(engine, entry.id))).variants };
    });

  const check = (scope: "updates" | "new"): Promise<void> =>
    act(async () => {
      notice = t("upkeep.checking");
      const answer = await api<{ models: Entry[]; errors: string[] }>("POST", checkPath(engine), { scope });
      if (scope === "updates") {
        updates = answer.models;
        notice = updates.length ? t("upkeep.found", updates.length) : t("upkeep.all_current");
      } else {
        proposals = answer.models;
        notice = proposals.length ? t("upkeep.found", proposals.length) : t("upkeep.nothing_better");
      }
      if (answer.errors.length) problem = answer.errors.join(" ");
    });

  const download = (ref: string, revision: string): Promise<void> =>
    act(async () => {
      await api("POST", downloadPath(engine), downloadBody(ref, revision, true));
      asking = "";
      notice = t("emodels.started", downloadLabel(ref, revision));
      onstarted();
    });

  const use = (entry: Entry): Promise<void> =>
    act(async () => {
      await api("PATCH", "/settings", { model: entry.name, machine: "" }); // a model of this machine: a lent one chosen before no longer answers
      await loadInstalled();
      onchanged();
    });

  const remove = (entry: Entry): Promise<void> =>
    act(async () => {
      await api("DELETE", removePath(engine, entry.name));
      asking = "";
      await loadInstalled();
      onchanged();
    });

  /** What the card of a model of llama.cpp says is loaded with it. */
  const extrasOf = (entry: Entry): { text: string; missing?: boolean }[] => [
    ...(entry.adapters ?? []).map((one) => ({ text: t(one.missing ? "extras.adapter_missing" : "extras.adapter", one.name, one.strength), missing: one.missing })),
    ...(entry.draft ? [{ text: t("extras.draft", entry.draft) }] : []),
  ];
  const changedHere = (): void => {
    void loadInstalled();
    onchanged();
  };

  const variantsLabel = (): string => t(engine === "ollama" ? "variants.open" : engine === "llamacpp" ? "emodels.files" : "emodels.quants");
  // An Ollama tag can be taken as it is, with its default precision; a repository of Hugging Face needs one of its files or quantisations first.
  const direct = (entry: Entry): boolean => !entry.has_variants || engine === "ollama";
</script>

{#snippet offer(key: string, entry: Entry)}
  {#if !canDownload(entry)}
    <span class="reason">{entry.download.reason}</span>
  {:else if asking === key}
    <span class="line" role="group" aria-label={downloadLabel(entry.id, entry.revision)}>
      <span>{t("variants.confirm", downloadLabel(entry.id, entry.revision), gb(entry.size_gb))}</span>
      <button type="button" class="button primary" disabled={busy} onclick={() => download(entry.id, entry.revision)}>{t("models.download")}</button>
      <button type="button" class="button" onclick={() => (asking = "")}>{t("chat.cancel")}</button>
    </span>
  {:else if canConfigure}
    <!-- the recommended models are what this screen is for: their « Download » is the main button of the card (maintainer, 2026-11-22) -->
    <button type="button" class={key.startsWith("recommended:") ? "button primary" : "button"} disabled={busy} onclick={() => (asking = key)}>{t("models.download")}<span class="visually-hidden"> {downloadLabel(entry.id, entry.revision)}</span></button>
  {/if}
{/snippet}

{#snippet precisionsOf(entry: Entry, prefix: string, primary: boolean)}
  {@const list = variants[entryKey(entry)]}
  {#if list}
    {@const advised = bestVariant(list, readName(entry.name + " " + entry.id, "").paramsB)}
    {#if list.length === 0}<p class="muted">{t("emodels.no_variants")}</p>{:else}<p class="muted">{t("emodels.choose_precision")}</p>{/if}
    <ul class="precisions" aria-label={t("emodels.variants_of", entry.name)}>
      {#each advised ? [advised, ...list.filter((variant) => variant !== advised)] : list as variant (entryKey(variant))}
        <li class="line" class:advised={variant === advised}>
          <span class="size">{variant.revision || variant.name}</span><span class="muted">{t("upkeep.size", gb(variant.size_gb))}</span>
          {#if variant === advised}<span class="tag advice">{t("emodels.advised")}</span>{/if}
          {#if variant.fit}<span class={"fit " + variant.fit.level} title={variant.fit.text}>{t(("guide.fit." + variant.fit.level) as MessageKey)}</span>{/if}
          {#if variant.installed}<span class="tag">{t("variants.installed")}</span>{:else}{@render offer(prefix + entryKey(variant), variant)}{/if}
        </li>
      {/each}
    </ul>
  {:else if primary}
    <!-- A repository of Hugging Face (ExLlamaV3, LM Studio, llama.cpp) is downloaded in one of its precisions: the same « Download » as everywhere, which first
         shows them, the advised one at the top (maintainer, 2026-11-22: « pas de bouton pour les télécharger, je fais comment ? »). -->
    {#if canConfigure}<button type="button" class="button primary" disabled={busy} onclick={() => showVariants(entry)}>{t("emodels.download_choose")}<span class="visually-hidden"> {entry.name}</span></button>{/if}
  {:else}
    <button type="button" class="button quiet" disabled={busy} onclick={() => showVariants(entry)}>{variantsLabel()}<span class="visually-hidden"> {entry.name}</span></button>
  {/if}
{/snippet}

{#snippet placementButton(entry: Entry, key: string)}
  {#if entry.fit?.placement || (engine !== "exllamav3" && !entry.installed && !direct(entry))}<!-- a repository: its precisions, then their plans -->
    <button type="button" class="button quiet" aria-expanded={openedKey === key} onclick={() => (opened = openedKey === key ? "" : key)}>{t("placement.open")}<span class="visually-hidden"> {entry.name}</span></button>
  {/if}
{/snippet}

{#snippet placementRow(entry: Entry, key: string)}
  {#if openedKey === key}
    <li class="placement-row"><PlacementPanel {engine} {entry} {canConfigure} {busy} {revised} ondownload={(ref, revision) => void download(ref, revision)} onadvised={(variant) => takeAdvised(key, variant)} onreserve={showReserve} onmeasured={() => (void loadInstalled(), void loadRecommended())} onclose={() => (opened = "")} /></li>
  {/if}
{/snippet}

{#snippet offered(entry: Entry, prefix: string)}
  {@const taken = (!entry.installed && advisedHere[prefix + entryKey(entry)]) || entry}
  <ModelCard name={entry.name} model={entry.id} reference={taken.id} revision={taken.revision} sizeGb={taken.size_gb} approximate={taken.approximate} fit={taken.fit} installed={entry.installed}
    inUse={entry.in_use} {engine} summary={entry.summary} strengths={entry.strengths ?? []} licence={entry.licence}>
    {#snippet actions()}
      {#if !entry.installed && direct(entry)}{@render offer(prefix + entryKey(entry), taken)}{/if}
      {#if entry.has_variants && !entry.installed && !direct(entry) && !canDownload(entry)}<span class="reason">{entry.download.reason}</span>
      {:else if entry.has_variants}{@render precisionsOf(entry, prefix + entryKey(entry) + ">", !direct(entry) && !entry.installed)}{/if}
      {@render placementButton(entry, prefix + entryKey(entry))}
    {/snippet}
  </ModelCard>
  {@render placementRow(entry, prefix + entryKey(entry))}
{/snippet}

<section class="engine-models" data-part={part} data-engine={engine} aria-labelledby="engine-models-title">
  {#if part === "recommended"}
    <h2 id="engine-models-title">{t("emodels.recommended")}</h2>
    {#if external}
      <p class="muted">{t("models.cat.unmanaged")}</p>
    {:else}
      <p class="muted">{t("emodels.recommended_help")}</p>
      <p class="line"><label><input type="checkbox" class="uncensored" bind:checked={choice.uncensored} onchange={() => ((recommended = null), (detectTries = 0))} /> {t("emodels.uncensored")}</label></p>
      {#if choice.uncensored}<p class="muted">{t("emodels.uncensored_help")}</p>{/if}
      <MachineSummary compact bind:reserveOpen onchanged={() => ((revised += 1), void loadRecommended())} />
      {#if detecting}
        <p class="muted" role="status">{t("emodels.detecting")}</p>
      {:else if recommended === null}
        <p class="muted" role="status">{t("emodels.recommended_loading")}</p>
      {:else if recommendedProblem}
        <p class="problem" role="alert">{recommendedProblem}</p>
      {:else if recommended.length === 0}
        <p class="muted">{t(outside ? "emodels.recommended_outside" : choice.uncensored ? "emodels.uncensored_none" : "emodels.recommended_none")}</p>
      {:else}
        <ul class="cards" class:beside={openedKey.startsWith("recommended:")} style:--count={recommended.length}>
          {#each recommended as entry (entryKey(entry))}{@render offered(entry, "recommended:")}{/each}
        </ul>
      {/if}
      {#if managed}
        <div class="line"><button type="button" class="button" disabled={busy} onclick={() => check("new")}>{t("upkeep.check_new")}</button></div>
        {#if proposals?.length}
          <ul class="cards">
            {#each proposals as entry (entryKey(entry))}{@render offered(entry, "new:")}{/each}
          </ul>
        {/if}
      {/if}
    {/if}
  {:else if part === "search"}
    <h2 id="engine-models-title">{t("emodels.title", engineName)}</h2>
    {#if external}
      <p class="muted">{t("models.cat.unmanaged")}</p>
    {:else}
      <p class="muted">{t(("emodels.intro." + engine) as MessageKey)}</p>
      <ModelHelp {engine} />
      <form class="line search" onsubmit={(event) => (event.preventDefault(), void search())}>
        <label class="field">{t("emodels.words")}<input id="engine-models-words" type="search" autocomplete="off" spellcheck="false" bind:value={words} /></label>
        {#if engine === "ollama" || (managed && engine !== "colibri")}
          <label class="field">{t("emodels.order")}<select bind:value={order}><option value="recent">{t("emodels.newest")}</option><option value="popular">{t("emodels.popular")}</option></select></label>
        {/if}
        {#if engine === "ollama"}
          <label class="field">{t("emodels.capability")}
            <select bind:value={capability}>
              <option value="">{t("emodels.any")}</option>
              <option value="tools">{t("emodels.cap.tools")}</option>
              <option value="vision">{t("emodels.cap.vision")}</option>
              <option value="thinking">{t("emodels.cap.thinking")}</option>
            </select>
          </label>
        {/if}
        {#if managed && engine !== "colibri"}<label><input type="checkbox" bind:checked={community} /> {t("emodels.community")}</label>{/if}
        <label class="tick" title={t("emodels.uncensored_help")}><input type="checkbox" bind:checked={choice.uncensored} onchange={() => void search()} /> {t("emodels.uncensored")}</label>
        <button type="submit" class="button">{t("emodels.search")}</button>
      </form>
      {#if searching}<p class="muted" role="status">{t("emodels.searching")}</p>{/if}
      {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
      <p class="notice" role="status">{notice}</p>
      {#if found}
        <div class="line">
          <label><input type="checkbox" bind:checked={fitsHere} /> {t("emodels.fits_here")}</label>
          {#if hidden > 0}<span class="muted">{t("emodels.hidden", hidden)}</span>{/if}
        </div>
        {#if found.length === 0}<p class="muted">{t("emodels.none")}</p>{/if}
        {@const groups = byUse(shown, (entry) => entry.name)}
        <div class="results" aria-label={t("emodels.results")} role="region">
          {#each groups as group (group.use)}
            {#if groups.length > 1}<h3 class="use-title">{t(("card.use." + group.use) as MessageKey)}</h3>{/if}
            <ul class="cards">
              {#each group.names as entry (entryKey(entry))}{@render offered(entry, "found:")}{/each}
            </ul>
          {/each}
        </div>
        {#if more}<div class="line"><button type="button" class="button" disabled={searching} onclick={() => search(page + 1)}>{t("emodels.more")}</button></div>{/if}
      {:else}
        {@render children?.()}
      {/if}
      <!-- A model by its name, for every engine that downloads (it was the « add by name » form of Ollama's Installed tab, and a form of its own for the
           servers Lutin manages): an Ollama tag; a repository and its file for llama.cpp (or an Ollama tag); a repository and its quantisation otherwise. -->
      {#if engine !== "colibri" && canConfigure}
        <h3>{t("emodels.other")}</h3>
        <div class="line">
          {#if engine === "ollama"}
            <label class="field">{t("models.add_expert")}<input type="text" placeholder="qwen3:8b" autocomplete="off" spellcheck="false" bind:value={other.repo} /></label>
          {:else}
            <label class="field">{t("emodels.repo")}<input type="text" autocomplete="off" spellcheck="false" bind:value={other.repo}
              placeholder={engine === "lmstudio" ? "lmstudio-community/Qwen3-8B-GGUF" : engine === "llamacpp" ? "bartowski/Qwen3-8B-GGUF" : "turboderp/Qwen3-8B-exl3"} /></label>
            <label class="field">{t(engine === "llamacpp" ? "emodels.file" : "emodels.revision")}<input type="text" autocomplete="off" spellcheck="false" bind:value={other.revision}
              placeholder={engine === "lmstudio" ? "Q4_K_M" : engine === "llamacpp" ? "Qwen3-8B-Q4_K_M.gguf" : "4.0bpw"} /></label>
          {/if}
          {#if other.repo.trim()}
            {@render offer("other", { id: other.repo.trim(), name: other.repo.trim(), revision: engine === "ollama" ? "" : other.revision.trim(), size_gb: null, approximate: false, fit: null,
                                      installed: false, installed_as: "", in_use: false, summary: "", download: { possible: true, reason: "" }, has_variants: false, incomplete: false, removable: false })}
          {/if}
        </div>
        <p class="muted">{t("emodels.other_help." + (engine === "ollama" ? "ollama" : engine === "llamacpp" ? "llamacpp" : "repo") as MessageKey)}</p>
      {/if}
    {/if}
  {:else}
    <h2 id="engine-models-title">{t("emodels.installed_title", engineName)}</h2>
    {#if part === "installed" && problem}<p class="problem" role="alert">{problem}</p>{/if}
    <p class="notice" role="status">{notice}</p>
    {#if engine === "llamacpp" && canConfigure}<AddModelFile onchanged={changedHere} {onstarted} />
    {:else if engine === "ollama" && canConfigure}<p class="muted">{t("mfile.ollama")} <a href="#/models/engines">{t("models.tab_engines")}</a></p>{/if}
    {#if installed === null && !problem}
      <p class="visually-hidden" role="status">{t("emodels.installed_loading")}</p>
      <div class="ghosts" aria-hidden="true"><i></i><i></i><i></i></div>
    {/if}
    {#if installed && installed.length === 0}<p class="muted">{t("models.none")} {t("emodels.find_more")}</p>{/if}
    {#if installed?.length}
      <!-- By use (maintainer, 2026-11-22: « tri des modèles par usage »), conversation first; one heading per use when there is more than one. -->
      {#snippet installedCard(entry: Entry)}
          <ModelCard name={entry.name} reference={entry.id} revision={entry.revision} sizeGb={entry.size_gb} fit={entry.fit} installed inUse={entry.in_use} incomplete={entry.incomplete} loaded={!!loaded && loaded === entry.name} asks={!trusted(entry.name)} inPlace={entry.in_place} extras={extrasOf(entry)} {engine}>
            {#snippet actions()}
              {#if entry.missing}<p class="problem">{t("mfile.missing")}</p>
              {:else if !entry.in_use && engine !== "colibri"}<button type="button" class="button primary" disabled={busy} onclick={() => use(entry)}>{t("models.use")}</button>{/if}
              {#if asking === "delete:" + entry.name}
                <span>{t(entry.in_place ? "mfile.forget_confirm" : "upkeep.delete_confirm", entry.name)}</span>
                <button type="button" class="button danger" disabled={busy} onclick={() => remove(entry)}>{t(entry.in_place ? "mfile.forget_yes" : "upkeep.delete_yes")}</button>
                <button type="button" class="button" onclick={() => (asking = "")}>{t("chat.cancel")}</button>
              {/if}
              {@render placementButton(entry, "installed:" + entryKey(entry))}
            {/snippet}
            {#snippet more()}
              {#if othersOf(entry).length}<Menu lines={othersOf(entry)} label={t("emodels.others", entry.name)} title={t("emodels.others", entry.name)} triggerClass="others">{#snippet trigger()}<Icon name="more" size={18} />{/snippet}</Menu>{/if}
              {#if precisions === entry.name}<div class="variants"><ModelVariants model={entry.name} {onstarted} /></div>{/if}
            {/snippet}
          </ModelCard>
          {#if completing === entry.name}<li class="placement-row"><ModelExtras model={entry.name} onchanged={changedHere} onclose={() => (completing = "")} /></li>{/if}
          {@render placementRow(entry, "installed:" + entryKey(entry))}
      {/snippet}
      {#each installedByUse as group (group.use)}
        {#if installedByUse.length > 1}<h3 class="use-title">{t(("card.use." + group.use) as MessageKey)}</h3>{/if}
        <ul class="cards">
          {#each group.names as entry (entryKey(entry))}{@render installedCard(entry)}{/each}
        </ul>
      {/each}
    {/if}
    {#if engine === "exllamav3"}
      <div class="line"><button type="button" class="button" disabled={busy} onclick={() => check("updates")}>{t("upkeep.check_updates")}</button></div>
      {#if updates?.length}
        <ul class="cards">
          {#each updates as entry (entryKey(entry))}{@render offered(entry, "update:")}{/each}
        </ul>
      {/if}
    {/if}
  {/if}
  {#if part !== "search" && part !== "installed"}
    {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
    <p class="notice" role="status">{notice}</p>
  {/if}
</section>

<style>
  .engine-models {
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
  }

  h2,
  h3,
  p {
    margin: 0;
  }

  h2 {
    font-size: var(--text-lg);
  }

  .use-title {
    margin-top: var(--space-2);
    font-size: var(--text-sm);
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--color-text-muted);
  }

  h3 {
    font-size: var(--text-md, 1rem);
  }

  .muted,
  .reason {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    overflow-wrap: anywhere;
  }

  .notice:empty {
    display: none;
  }

  .notice {
    color: var(--color-accent-text);
  }

  .problem {
    color: var(--color-danger);
  }

  .line {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .tick {
    display: flex;
    align-items: center;
    align-self: end;
    gap: var(--space-2);
    min-height: var(--target); /* on the line of the field and the button beside it */
  }

  .field {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    min-width: 0;
  }

  .search {
    align-items: end; /* the fields under their labels, the button and the boxes on the line of the fields */
  }

  @media (max-width: 720px) {
    .search > .field,
    .search > .field > * {
      width: 100%; /* one under the other: all of the same width, not each of the width of its words */
    }
  }

  .cards {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(100%, 28rem), 1fr));
    align-items: start;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  /* the plan of a model under its card, on the whole row; the cards after it fill the hole it leaves */
  .cards {
    grid-auto-flow: dense;
  }

  .placement-row {
    grid-column: 1 / -1;
    min-width: 0;
    list-style: none;
  }

  /* recommended, on a wide screen: the list on the left, the plan of the chosen model beside it, always in view */
  @media (min-width: 1100px) {
    .cards.beside {
      grid-template-columns: minmax(20rem, 5fr) minmax(0, 8fr);
      grid-template-rows: repeat(var(--count), auto) 1fr;
    }

    .cards.beside > :global(.model-card) {
      grid-column: 1;
    }

    .cards.beside > .placement-row {
      position: sticky;
      top: var(--space-3);
      grid-row: 1 / span calc(var(--count) + 1);
      grid-column: 2;
      max-height: calc(100dvh - 6rem); /* the bar at the top, and a margin: its download stays in view (sticky in the panel) */
      overflow-y: auto;
      scrollbar-width: thin;
      border-radius: var(--radius-lg);
    }
  }

  .precisions {
    display: flex;
    flex-direction: column;
    flex-basis: 100%;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .precisions li {
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
  }

  /* one precision per line: its name takes the room (a long file name wraps), then its size and verdict, the button at the end; the
     reason it cannot run goes under it */
  .precisions li > .size {
    flex: 1 1 16rem;
    min-width: 0;
    overflow-wrap: anywhere;
  }

  .precisions li > :global(.button) {
    margin-inline-start: auto;
  }

  /* the reason it cannot run, or the question before downloading it, on a row of its own under it */
  .precisions li > .reason,
  .precisions li > .line {
    flex-basis: 100%;
  }

  .precisions li.advised {
    background: var(--color-accent-soft); /* the advised precision, at the top: the one to take when unsure */
  }

  .tag.advice {
    background: var(--color-accent);
    color: var(--color-on-accent);
  }

  .results {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .variants {
    flex-basis: 100%;
  }

  .size {
    font-weight: 600;
  }

  .tag,
  .fit {
    padding: 0 var(--space-2);
    border-radius: var(--radius-pill);
    font-size: var(--text-xs);
    font-weight: 600;
    background: var(--color-surface-raised);
  }

  .fit.comfortable,
  .fit.good {
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
  }

  .fit.tight,
  .fit.too_big {
    background: var(--color-warning-soft);
    color: var(--color-text);
  }
</style>
