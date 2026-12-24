<script lang="ts">
  // The request made ready for an online model (roadmap D.5): a model of this machine writes a text that stands alone, the person reads and changes it, and
  // that text leaves instead of the conversation. Nothing leaves before « Send », and the policy, the consent card and the budget still judge it.
  import { untrack } from "svelte";
  import { api, forget } from "../lib/api";
  import { t } from "../lib/messages";
  import { onlineValue, parseOnline, type BriefAnswer, type OnlineChoice, type OnlineProvider } from "../lib/online";
  import { explainError } from "../lib/session_rights";
  import Icon from "./Icon.svelte";

  let { conversation, providers, first, onsend, onclose }: {
    conversation: string;
    providers: readonly OnlineProvider[]; // those that can answer, with their chosen models
    first: OnlineChoice;
    onsend: (choice: OnlineChoice) => void;
    onclose: () => void;
  } = $props();

  const LIMIT = 20000; // the server's (agent/brief.py)
  // svelte-ignore state_referenced_locally (the model offered first; the person changes it here)
  let value = $state(onlineValue(first.engine, first.model));
  let text = $state<string | null>(null); // null: being written
  let writer = $state("");
  let problem = $state("");
  let reading = $state<{ done: number; total: number } | null>(null);
  let found = $state<{ read: number; total: number; passages: number } | null>(null);
  let title: HTMLElement | undefined = $state();
  let box: HTMLTextAreaElement | undefined = $state();
  const choice = $derived(parseOnline(value, providers) ?? first);

  $effect(() => title?.focus({ preventScroll: true }));

  // A document too long to be read at once is read whole, part after part (agent/long_reading.py): the card follows it, and closing the card stops it.
  $effect(() => {
    const path = `/conversations/${encodeURIComponent(conversation)}/brief`;
    let open = true;
    let next: ReturnType<typeof setTimeout> | undefined;
    const take = (answer: BriefAnswer): void => {
      if (!open) return;
      if ("reading" in answer) {
        reading = answer.reading;
        next = setTimeout(() => api<BriefAnswer>("GET", path).then(take, fail), 700);
        return;
      }
      text = answer.brief;
      writer = answer.model;
      found = answer.document ?? null;
      reading = null;
      requestAnimationFrame(() => box?.focus({ preventScroll: true }));
    };
    const fail = (cause: unknown): void => {
      if (open) problem = explainError(cause);
    };
    api<BriefAnswer>("POST", path, {}).then(take, fail);
    return () => {
      open = false;
      clearTimeout(next);
      if (untrack(() => reading && text === null && !problem)) forget(path);
    };
  });
</script>

<section class="brief" aria-labelledby="brief-title" aria-busy={text === null && !problem}>
  <div class="head">
    <Icon name="cloud" size={18} />
    <h2 id="brief-title" tabindex="-1" bind:this={title}>{t("brief.title")}</h2>
    <button type="button" class="close" onclick={onclose}><Icon name="close" size={16} /><span class="visually-hidden">{t("brief.close")}</span></button>
  </div>
  {#if problem}
    <p class="problem" role="alert">{problem}</p>
  {:else if text === null && reading}
    <p class="muted" role="status">{t("brief.reading", reading.done, reading.total)}</p>
    <progress max={reading.total} value={reading.done} aria-label={t("brief.reading_label")}></progress>
    <p class="muted">{t("brief.reading_help")}</p>
  {:else if text === null}
    <p class="muted" role="status">{t("brief.writing")}</p>
    <div class="lines" aria-hidden="true"><span></span><span></span><span></span></div>
  {:else}
    <p class="muted" id="brief-help">{writer ? t("brief.help", writer) : t("brief.help_template")}</p>
    {#if found}<p class="found"><Icon name="file" size={16} />{found.passages ? t("brief.found", found.passages, found.read) : t("brief.found_none", found.read)}{#if found.read < found.total}{" "}{t("brief.found_part", found.total)}{/if}</p>{/if}
    <textarea bind:this={box} bind:value={text} maxlength={LIMIT} rows="5" aria-label={t("brief.text")} aria-describedby="brief-help"></textarea>
    <div class="actions">
      <label>
        <span class="visually-hidden">{t("brief.model")}</span>
        <select bind:value>
          {#each providers as provider (provider.id)}
            <optgroup label={provider.name}>
              {#each provider.chosen as model (model)}<option value={onlineValue(provider.id, model)}>{model}</option>{/each}
            </optgroup>
          {/each}
        </select>
      </label>
      <button type="button" class="button primary" disabled={!text.trim()} onclick={() => onsend({ ...choice, brief: text ?? "" })}>{t("brief.send")}</button>
      <button type="button" class="button" onclick={onclose}>{t("chat.cancel")}</button>
    </div>
  {/if}
</section>

<style>
  .brief {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    animation: brief-in var(--motion-slow) var(--ease-standard);
  }

  @keyframes brief-in {
    from {
      opacity: 0;
      transform: translateY(var(--motion-rise));
    }
  }

  .head {
    display: flex;
    align-items: center;
    gap: var(--space-2);
  }

  h2 {
    flex: 1;
    margin: 0;
    font-size: var(--text-md);
    outline: none;
  }

  p {
    margin: 0;
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  progress {
    width: 100%;
    height: 0.4rem;
    accent-color: var(--color-accent);
  }

  .found {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    font-size: var(--text-sm);
  }

  .problem {
    color: var(--color-danger);
  }

  textarea {
    width: 100%;
    min-height: 7.5rem;
    max-height: 28vh;
    field-sizing: content; /* as tall as its text, where the browser knows how */
    padding: var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    color: inherit;
    font: inherit;
    font-size: var(--text-sm);
    line-height: 1.5;
    resize: vertical;
  }

  .actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  label {
    flex: 1 1 12rem;
    min-width: 0;
  }

  select {
    width: 100%;
    min-height: var(--target);
  }

  .close {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: var(--target);
    min-height: var(--target);
    border: 0;
    border-radius: var(--radius-md);
    background: transparent;
    color: inherit;
    cursor: pointer;
  }

  .close:hover {
    background: var(--color-surface-raised);
  }

  /* the shape of the text to come, while the local model writes it */
  .lines {
    display: grid;
    gap: var(--space-2);
  }

  .lines span {
    height: 0.8em;
    border-radius: var(--radius-sm);
    background: var(--color-surface-raised);
    animation: brief-wait var(--motion-working) ease-in-out infinite alternate;
  }

  .lines span:nth-child(2) {
    width: 85%;
  }

  .lines span:nth-child(3) {
    width: 60%;
  }

  @keyframes brief-wait {
    to {
      opacity: 0.4;
    }
  }
</style>
