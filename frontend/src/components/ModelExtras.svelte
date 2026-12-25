<script lang="ts">
  // What completes one installed model of llama.cpp: its LoRA adapters, each with a strength, and the helper model that guesses its next words
  // (speculative decoding). The server checks that an adapter was made for this model and offers only helpers with the same words. A helper is measured
  // first (the search of `llamacpp_sweep`, with it alone) and kept only when the answers come faster; keeping it unmeasured is under « Advanced ».
  import { onDestroy, onMount } from "svelte";
  import { api } from "../lib/api";
  import { explain } from "../lib/explain";
  import { formatBytes } from "../lib/format";
  import { language, t } from "../lib/messages";
  import { ADAPTERS, DRAFTS, STRENGTHS, forModel, sent, strengthOf, type Adapter, type Adapters, type Drafts } from "../lib/model_files";
  import type { Search } from "../lib/speed_search";
  import Icon from "./Icon.svelte";

  let { model, onchanged, onclose }: { model: string; onchanged: () => void; onclose: () => void } = $props();

  const uid = $props.id();
  const lang = language();
  const SWEEP = "/engines/llamacpp/sweep";
  let adapters = $state<Adapters | null>(null);
  let drafts = $state<Drafts | null>(null);
  let path = $state("");
  let picked = $state("");
  let words = $state<number | null>(null);
  let measuring = $state(false);
  let told = $state(""); // what the measure gave, in the words of the server
  let notice = $state("");
  let problem = $state({ adapters: "", draft: "" });
  let busy = $state(false);
  let alive = true;
  let timer: ReturnType<typeof setTimeout> | undefined;

  async function act(part: "adapters" | "draft", action: () => Promise<void>): Promise<void> {
    if (busy) return;
    busy = true;
    problem = { ...problem, [part]: "" };
    notice = "";
    try {
      await action();
    } catch (cause) {
      if (alive) problem = { ...problem, [part]: explain(cause) };
    }
    busy = false;
  }

  function show(answer: Drafts): void {
    drafts = answer;
    words = answer.words;
    picked = answer.draft || (answer.possible.some((one) => one.name === picked) ? picked : (answer.possible[0]?.name ?? ""));
  }

  const put = (list: readonly { path: string; strength: number }[], said: string): Promise<void> =>
    act("adapters", async () => {
      try {
        adapters = await api<Adapters>("PUT", ADAPTERS, { model, adapters: list });
      } catch (cause) {
        adapters = await api<Adapters>("GET", forModel(ADAPTERS, model)).catch(() => adapters); // the figures shown are again those in use
        throw cause;
      }
      path = "";
      notice = said;
      onchanged();
    });
  const attach = (): Promise<void> => put([...sent(adapters?.adapters ?? []), { path: path.trim(), strength: 1 }], t("lora.added"));
  const strengthen = (one: Adapter, value: unknown): Promise<void> =>
    put(sent((adapters?.adapters ?? []).map((item) => (item.path === one.path ? { ...item, strength: strengthOf(value) } : item))), t("web.saved"));
  const detach = (one: Adapter): Promise<void> => put(sent((adapters?.adapters ?? []).filter((item) => item.path !== one.path)), t("lora.removed", one.name));

  const asked = (): Record<string, unknown> => ({ model, draft: picked, ...(words ? { words } : {}) });
  const keep = (draft: string): Promise<void> =>
    act("draft", async () => {
      told = "";
      show(await api<Drafts>("PUT", DRAFTS, draft ? { ...asked(), draft } : { model, draft: "" }));
      onchanged();
    });
  const measure = (): Promise<void> =>
    act("draft", async () => {
      told = "";
      await api("POST", SWEEP, asked());
      measuring = true;
      follow();
    });
  const stop = (): Promise<void> => act("draft", async () => void (await api("POST", SWEEP, { stop: true })));

  function follow(): void {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const search = await api<Search>("GET", SWEEP).catch(() => null);
      if (!alive) return;
      if (!search || search.state === "running") return follow();
      measuring = false;
      told = search.advice;
      const answer = await api<Drafts>("GET", forModel(DRAFTS, model)).catch(() => null);
      if (!alive) return;
      if (answer) show(answer);
      onchanged();
    }, 1000);
  }

  onMount(() => {
    api<Adapters>("GET", forModel(ADAPTERS, model)).then((answer) => (adapters = answer), (cause) => (problem.adapters = explain(cause)));
    api<Drafts>("GET", forModel(DRAFTS, model)).then(show, (cause) => (problem.draft = explain(cause)));
    api<Search>("GET", SWEEP).then((search) => {
      if (!alive || search.state !== "running" || search.model !== model) return; // the panel was closed during the measure
      measuring = true;
      follow();
    }, () => undefined);
  });
  onDestroy(() => {
    alive = false;
    clearTimeout(timer);
  });
</script>

<section class="extras" aria-labelledby={uid + "-title"} data-model={model}>
  <header>
    <h3 id={uid + "-title"}>{t("extras.title", model)}</h3>
    <button type="button" class="button quiet close" onclick={onclose}><Icon name="close" size={18} /><span class="visually-hidden">{t("extras.close")}</span></button>
  </header>
  <p class="notice" role="status">{notice}</p>

  <div class="part adapters">
    <h4>{t("lora.title")}</h4>
    <p class="muted">{t("lora.help")}</p>
    {#if adapters}
      {#if adapters.adapters.length}
        <ul>
          {#each adapters.adapters as one (one.path)}
            <li>
              <span class="who"><strong>{one.name}</strong><small class="muted">{one.path}</small>{#if one.missing}<small class="problem">{t("lora.missing")}</small>{/if}</span>
              <label class="strength"><span>{t("lora.strength")}<span class="visually-hidden"> {one.name}</span></span>
              <input type="number" min={STRENGTHS.least} max={STRENGTHS.most} step={STRENGTHS.step} value={one.strength} disabled={busy} onchange={(event) => strengthen(one, event.currentTarget.value)} /></label>
              <button type="button" class="button quiet" disabled={busy} onclick={() => detach(one)}>{t("lora.remove")}<span class="visually-hidden"> {one.name}</span></button>
            </li>
          {/each}
        </ul>
        <p class="muted">{t("lora.strength_help")}</p>
      {/if}
      {#if adapters.possible}
        <form onsubmit={(event) => (event.preventDefault(), void attach())}>
          <label class="field">{t("lora.path")}<input type="text" autocomplete="off" spellcheck="false" placeholder="D:/IA/lora/style.gguf" bind:value={path} /></label>
          <button type="submit" class="button" disabled={busy || !path.trim()}>{t("lora.add")}</button>
        </form>
      {:else}<p class="muted">{t("lora.impossible")}</p>{/if}
    {:else if !problem.adapters}<p class="muted" role="status">{t("extras.reading")}</p>{/if}
    {#if problem.adapters}<p class="problem" role="alert">{problem.adapters}</p>{/if}
  </div>

  <div class="part draft">
    <h4>{t("draft.title")}</h4>
    <p class="muted">{t("draft.help")}</p>
    {#if drafts}
      {#if drafts.draft}
        <p class="in-use"><Icon name={drafts.in_use ? "check" : "info"} size={18} /><span>{drafts.in_use ? t("draft.in_use", drafts.draft) : t("draft.not_in_use", drafts.draft)}</span></p>
      {/if}
      {#if drafts.reason}<p>{drafts.reason}</p>
      {:else if !drafts.possible.length}<p>{t("draft.none")}</p>
      {:else}
        <label class="field">{t("draft.choose")}
          <select bind:value={picked} disabled={busy || measuring}>
            {#each drafts.possible as one (one.name)}<option value={one.name}>{one.name} ({formatBytes(one.size_bytes, lang)})</option>{/each}
          </select>
        </label>
        <div class="line">
          {#if measuring}
            <span role="status">{t("draft.measuring")}</span>
            <button type="button" class="button" disabled={busy} onclick={stop}>{t("search.stop")}</button>
          {:else}
            <button type="button" class="button" disabled={busy || !picked} onclick={measure}>{t("draft.measure")}</button>
          {/if}
        </div>
        {#if !measuring}<p class="muted">{t("draft.measure_help")}</p>{/if}
        <details>
          <summary>{t("extras.advanced")}</summary>
          <div class="part">
            <label class="field narrow">{t("draft.words")}<input type="number" min="1" max="16" placeholder={t("eset.auto")} aria-describedby={uid + "-words"} bind:value={words} disabled={busy || measuring} /></label>
            <p class="muted" id={uid + "-words"}>{t("draft.words_help")}</p>
            <div><button type="button" class="button" disabled={busy || measuring || !picked} onclick={() => keep(picked)}>{t("draft.keep")}</button></div>
          </div>
        </details>
      {/if}
      {#if drafts.draft && !measuring}<div><button type="button" class="button quiet" disabled={busy} onclick={() => keep("")}>{t("draft.remove")}</button></div>{/if}
      <p class="told" role="status">{told}</p>
    {:else if !problem.draft}<p class="muted" role="status">{t("extras.reading")}</p>{/if}
    {#if problem.draft}<p class="problem" role="alert">{problem.draft}</p>{/if}
  </div>
</section>

<style>
  .extras,
  .part,
  ul {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    min-width: 0;
  }

  .extras {
    gap: var(--space-4);
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  .extras > .part + .part {
    padding-top: var(--space-4);
    border-top: 1px solid var(--color-border);
  }

  header,
  .line,
  form,
  .in-use {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  header {
    flex-wrap: nowrap;
    justify-content: space-between;
  }

  form {
    align-items: flex-end;
  }

  .close {
    flex: none;
    min-width: var(--target);
  }

  h3,
  h4,
  p,
  ul {
    margin: 0;
    padding: 0;
    list-style: none;
    overflow-wrap: anywhere;
  }

  li {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2) var(--space-3);
  }

  .who {
    display: flex;
    flex: 1 1 14rem;
    flex-direction: column;
    min-width: 0;
    overflow-wrap: anywhere;
  }

  .strength {
    display: flex;
    align-items: center;
    gap: var(--space-2);
  }

  .strength input {
    width: 6rem;
  }

  .field {
    display: flex;
    flex: 1 1 16rem;
    flex-direction: column;
    gap: var(--space-1);
    min-width: 0;
    max-width: 32rem;
  }

  .part > .field {
    flex: none; /* one above the other: the width asked of a field in a line would be its height here */
  }

  .field select {
    max-width: 100%;
  }

  .narrow input {
    max-width: 10rem;
  }

  summary {
    min-height: var(--target);
    align-content: center;
    cursor: pointer;
  }

  .in-use span {
    flex: 1;
  }

  .muted {
    max-width: var(--measure);
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .notice,
  .told {
    color: var(--color-accent-text);
  }

  .notice:empty,
  .told:empty {
    display: none;
  }

  .problem {
    color: var(--color-danger);
  }
</style>
