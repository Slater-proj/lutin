<script lang="ts">
  // How this conversation answers, beyond its mode: a style ready made or kept under a name, and what a style is made of (an instruction, a model, how long
  // it thinks, how it picks its words). Only this conversation changes; it holds its own copy, so changing a kept style never changes an older answer.
  import { onMount } from "svelte";
  import { changed, EFFORTS, NUMBERS, numberIn, same, starters, stops, tidy, type AnswerStyle, type Sampling } from "../lib/answer_style";
  import { api, ApiError } from "../lib/api";
  import { t, type MessageKey } from "../lib/messages";
  import { may } from "../lib/rights.svelte";
  import type { ConversationOptions } from "../lib/types";

  let { options, models = [], online = false, onchange }: {
    options: ConversationOptions;
    /** The models of this machine: one of them may answer this conversation alone. */
    models?: string[];
    /** An online model answers: the model and the fine numbers of a style are for those of this machine. */
    online?: boolean;
    onchange: (patch: Partial<ConversationOptions>) => void;
  } = $props();

  let kept = $state<AnswerStyle[]>([]);
  let problem = $state("");
  let said = $state("");
  let busy = $state(false);
  let name = $state("");
  let removing = $state(false);
  let fine = $state(false); // stays as the person left it while they change the numbers

  const style = $derived(options.style ?? {});
  const ready = starters(t);
  const all = $derived([...ready.filter((one) => !kept.some((own) => own.name === one.name)), ...kept]);
  const chosen = $derived(all.find((one) => same(one, style)));
  const none = $derived(Object.keys(tidy(style)).length === 0);
  const own = $derived(!!chosen && kept.includes(chosen));
  const sampling = $derived(style.sampling ?? {});

  async function read(): Promise<void> {
    kept = await api<{ styles: AnswerStyle[] }>("GET", "/styles").then((answer) => answer.styles, () => []);
  }

  onMount(() => {
    name = style.name ?? "";
    fine = !!style.sampling && !chosen;
    void read();
  });

  function take(one: AnswerStyle): void {
    problem = said = "";
    removing = false;
    name = one.name ?? "";
    onchange({ style: tidy($state.snapshot(one) as AnswerStyle), ...(one.effort && !options.thinking ? { thinking: true } : {}) });
  }

  const edit = (patch: Partial<AnswerStyle>): void => {
    said = "";
    // how long it thinks only means something when it thinks: chosen here, thinking is turned on with it
    onchange({ style: changed($state.snapshot(style) as AnswerStyle, patch), ...(patch.effort && !options.thinking ? { thinking: true } : {}) });
  };

  const number = (field: (typeof NUMBERS)[number], box: HTMLInputElement): void => {
    const value = numberIn(box.value, field);
    box.value = value === undefined ? "" : String(value);
    edit({ sampling: { ...sampling, [field.name]: value } as Sampling });
  };

  async function guarded(action: () => Promise<void>): Promise<void> {
    if (busy) return;
    busy = true;
    problem = said = "";
    try {
      await action();
    } catch (cause) {
      problem = cause instanceof ApiError && cause.message ? cause.message : t("error.generic", String(cause));
    }
    busy = false;
  }

  const keep = (event: SubmitEvent): Promise<void> => {
    event.preventDefault();
    return guarded(async () => {
      const { name: _, ...content } = tidy($state.snapshot(style) as AnswerStyle);
      const saved = await api<AnswerStyle>("PUT", "/styles/" + encodeURIComponent(name.trim()), content);
      await read();
      onchange({ style: saved });
      said = t("style.kept", saved.name ?? "");
    });
  };

  const remove = (): Promise<void> =>
    guarded(async () => {
      const gone = chosen?.name ?? "";
      await api("DELETE", "/styles/" + encodeURIComponent(gone));
      await read();
      removing = false;
      said = t("style.deleted", gone);
    });
</script>

<div class="panel">
  <p class="pop-note">{t("style.intro")}</p>
  <div class="styles" role="group" aria-label={t("style.ready")}>
    <button type="button" class="chip" aria-pressed={none} onclick={() => take({})}>{t("style.none")}</button>
    {#each all as one (one.name)}
      <button type="button" class="chip" aria-pressed={one === chosen} title={one.instruction} onclick={() => take(one)}>{one.name}</button>
    {/each}
  </div>

  <label class="block" for="style-instruction">{t("style.instruction")}</label>
  <textarea id="style-instruction" rows="3" maxlength="8000" placeholder={t("style.instruction_hint")} value={style.instruction ?? ""} onchange={(event) => edit({ instruction: event.currentTarget.value })}></textarea>

  {#if models.length > 1 && !online}
    <label class="pop-field">
      <span>{t("style.model")}<small>{t("style.model_help")}</small></span>
      <select id="style-model" value={style.model ?? ""} onchange={(event) => edit({ model: event.currentTarget.value })}>
        <option value="">{t("style.model_same")}</option>
        {#each models as model (model)}<option value={model}>{model}</option>{/each}
        {#if style.model && !models.includes(style.model)}<option value={style.model}>{t("style.model_gone", style.model)}</option>{/if}
      </select>
    </label>
  {/if}

  <label class="pop-field">
    <span>{t("style.effort")}<small>{t(options.thinking ? "style.effort_help" : "style.effort_off")}</small></span>
    <select id="style-effort" value={style.effort ?? ""} onchange={(event) => edit({ effort: (event.currentTarget.value || undefined) as AnswerStyle["effort"] })}>
      <option value="">{t("style.automatic")}</option>
      {#each EFFORTS as effort (effort)}<option value={effort}>{t(("style.effort." + effort) as MessageKey)}</option>{/each}
    </select>
  </label>

  <details class="fine" bind:open={fine}>
    <summary>{t("style.fine")}{#if style.sampling}<span class="count">{t("style.fine_set", Object.keys(style.sampling).length)}</span>{/if}</summary>
    <p class="pop-note">{t(online ? "style.fine_online" : "style.fine_help")}</p>
    {#each NUMBERS as field (field.name)}
      <label class="pop-field">
        <span>{t(("style.n." + field.name) as MessageKey)}<small>{t(("style.nh." + field.name) as MessageKey)}{#if field.llamaOnly}{" " + t("style.llama_only")}{/if}</small></span>
        <input type="text" inputmode="decimal" autocomplete="off" data-sampling={field.name} placeholder={t("style.auto_short")} value={sampling[field.name] ?? ""} onchange={(event) => number(field, event.currentTarget)} />
      </label>
    {/each}
    <label class="block" for="style-stop">{t("style.stop")}</label>
    <textarea id="style-stop" rows="2" placeholder={t("style.stop_hint")} value={(sampling.stop ?? []).join("\n")} onchange={(event) => edit({ sampling: { ...sampling, stop: stops(event.currentTarget.value) } })}></textarea>
  </details>

  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
  {#if said}<p class="pop-note" role="status">{said}</p>{/if}
  {#if may() && !none}
    {#if own}
      <div class="keep">
        {#if removing}
          <span>{t("style.delete_sure", chosen?.name ?? "")}</span>
          <button type="button" class="button danger" disabled={busy} onclick={remove}>{t("style.delete")}</button>
          <button type="button" class="button" onclick={() => (removing = false)}>{t("chat.cancel")}</button>
        {:else}
          <button type="button" class="button quiet" onclick={() => (removing = true)}>{t("style.delete_this", chosen?.name ?? "")}</button>
        {/if}
      </div>
    {:else if !chosen}
      <form class="keep" onsubmit={keep}>
        <label class="visually-hidden" for="style-name">{t("style.name")}</label>
        <input id="style-name" type="text" maxlength="60" autocomplete="off" placeholder={t("style.name")} bind:value={name} />
        <button type="submit" class="button" disabled={busy || !name.trim()}>{t(kept.some((one) => one.name === name.trim()) ? "style.replace" : "style.keep")}</button>
      </form>
    {/if}
  {/if}
</div>

<style>
  .panel {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
  }

  .styles,
  .keep {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
    padding: 0 var(--space-2);
  }

  .chip {
    min-height: 2.25rem;
    padding: 0 var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
    background: transparent;
    color: var(--color-text);
    font-size: var(--text-sm);
    cursor: pointer;
  }

  .chip:hover {
    background: var(--color-surface-raised);
  }

  .chip[aria-pressed="true"] {
    border-color: var(--color-accent);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    font-weight: var(--weight-strong);
  }

  .block {
    padding: var(--space-1) var(--space-2) 0;
    font-weight: var(--weight-strong);
  }

  textarea,
  input {
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    color: var(--color-text);
    font: inherit;
  }

  textarea {
    width: auto; /* never the full width and its margins: the panel would scroll sideways */
    min-width: 0;
    margin: 0 var(--space-2);
    resize: vertical;
  }

  .fine input {
    flex: none;
    width: 6rem;
    text-align: right;
    font-variant-numeric: tabular-nums;
  }

  .fine {
    border-top: 1px solid var(--color-border);
    padding-top: var(--space-1);
  }

  .fine[open] {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
  }

  summary {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-height: 2.5rem;
    padding: 0 var(--space-2);
    font-weight: var(--weight-strong);
    cursor: pointer;
  }

  .count {
    padding: 0.1rem var(--space-2);
    border-radius: var(--radius-pill);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    font-size: var(--text-xs);
  }

  .keep {
    padding-top: var(--space-2);
    border-top: 1px solid var(--color-border);
  }

  .keep input {
    flex: 1;
    min-width: 9rem;
  }

  select {
    max-width: 11rem;
  }

  .problem {
    margin: 0;
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }
</style>
