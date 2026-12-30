<script lang="ts">
  // The form the model puts to the person (lutin.forms, 2.1): its questions as fields, answered at once. Sent, the server checks the answers and gives the
  // text of the next message, which goes at once (`onanswered`), so the model carries on with what the person said. Closed, it is dropped and the person
  // writes freely. Read again when `tick` moves (the end of each turn). The texts are the model's: shown as text, never as markup.
  // `waiting`: an answer is being written, here or in another conversation. The answers would not leave: they are filled in meanwhile, and sent after it.
  import { tick as settled } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { answers, missing, OTHER, startDrafts, type Draft, type Form } from "../lib/forms";
  import { t } from "../lib/messages";
  import FoldNote from "./FoldNote.svelte";

  let { conversation, tick, waiting, onanswered }: { conversation: string; tick: number; waiting: boolean; onanswered: (conversation: string, message: string) => void } = $props();

  let form = $state<Form | null>(null);
  let drafts = $state<Record<string, Draft>>({});
  let busy = $state(false);
  let problem = $state("");
  let tried = $state(false);
  let closing = $state(false); // Escape after something was typed: the card asks before dropping it
  let card = $state<HTMLElement | null>(null);
  let open = $state(true); // folded to its title, to read what is behind it

  let sequence = 0;
  async function load(id: string): Promise<void> {
    const mine = ++sequence;
    const answer = await api<{ form: Form | null }>("GET", `/conversations/${encodeURIComponent(id)}/form`).catch(() => null);
    if (mine !== sequence || !answer) return; // not read: what is being filled in stays
    const next = answer.form;
    if (next?.id === form?.id) return; // the same form: what the person is filling in stays
    form = next;
    open = true;
    drafts = next ? startDrafts(next) : {};
    problem = "";
    tried = false;
    closing = false;
    if (next) {
      await settled();
      card?.querySelector<HTMLElement>("input, textarea")?.focus({ preventScroll: false });
    }
  }

  $effect(() => {
    void tick;
    void load(conversation);
  });

  const left = $derived(form ? missing(form, drafts) : []);
  const unanswered = $derived(new Set(tried ? left.map((question) => question.id) : []));

  async function send(): Promise<void> {
    if (!form || busy || waiting) return;
    tried = true;
    if (left.length) {
      card?.querySelector<HTMLElement>(`[data-question="${left[0].id}"] input, [data-question="${left[0].id}"] textarea`)?.focus();
      return;
    }
    busy = true;
    problem = "";
    const asked = conversation; // the answers are for this one, even when another is opened before the server has taken them
    try {
      const sent = await api<{ form: null; message: string }>("POST", `/conversations/${encodeURIComponent(asked)}/form`, { id: form.id, answers: answers(form, drafts) });
      form = null;
      onanswered(asked, sent.message);
    } catch (cause) {
      problem = cause instanceof ApiError && cause.message ? cause.message : t("error.generic", String(cause));
      if (cause instanceof ApiError && cause.status === 409) void load(conversation);
    }
    busy = false;
  }

  async function dismiss(): Promise<void> {
    if (!form || busy) return;
    busy = true;
    problem = "";
    try {
      await api("POST", `/conversations/${encodeURIComponent(conversation)}/form`, { id: form.id, dismiss: true });
      form = null;
    } catch (cause) {
      // not closed on the server: the card stays, with the reason (a form already answered elsewhere is read again)
      problem = cause instanceof ApiError && cause.message ? cause.message : t("error.generic", String(cause));
      if (cause instanceof ApiError && cause.status === 409) void load(conversation);
    }
    closing = false;
    busy = false;
  }

  /** Something was typed or chosen: closing would drop it. */
  const touched = $derived(!!form && JSON.stringify(drafts) !== JSON.stringify(startDrafts(form)));

  function onKey(event: KeyboardEvent): void {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      void send();
    } else if (event.key === "Escape") {
      event.preventDefault();
      if (touched && !closing) closing = true;
      else void dismiss();
    }
  }
</script>

{#if form}
  <!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
  <section class="form" class:open aria-labelledby="form-title" bind:this={card} onkeydown={onKey}>
    <div class="head"><h2 id="form-title">{form.titre}</h2><FoldNote bind:open controls="form-body" /></div>
    <div id="form-body" class="content" hidden={!open}>
    <form onsubmit={(event) => { event.preventDefault(); void send(); }} novalidate>
      <div class="questions">
      {#if form.intro}<p class="intro">{form.intro}</p>{/if}
      {#if form.origine === "texte"}<p class="muted from-text">{t("form.from_text")}</p>{/if}
      {#each form.questions as question, index (question.id)}
        {@const draft = drafts[question.id]}
        {@const label = `form-${question.id}`}
        <fieldset data-question={question.id} class:unanswered={unanswered.has(question.id)} aria-describedby={unanswered.has(question.id) ? label + "-missing" : undefined}>
          <legend id={label}><span class="number">{index + 1}.</span>{" "}{question.question}{#if !question.requis}{" "}<span class="muted">{t("form.optional")}</span>{/if}</legend>
          {#if question.type === "choix"}
            {#each question.options ?? [] as option (option)}
              <label class="pick"><input type="radio" name={label} value={option} bind:group={draft.choice} />{" "}{option}</label>
            {/each}
            <label class="pick"><input type="radio" name={label} value={OTHER} bind:group={draft.choice} />{" "}{t("form.other")}</label>
            {#if draft.choice === OTHER}<input class="own" type="text" maxlength="500" aria-label={t("form.other_answer", question.question)} bind:value={draft.other} />{/if}
          {:else if question.type === "choix_multiple"}
            {#each question.options ?? [] as option (option)}
              <label class="pick"><input type="checkbox" value={option} bind:group={draft.picks} />{" "}{option}</label>
            {/each}
            <label class="pick"><input type="checkbox" bind:checked={draft.otherOn} />{" "}{t("form.other")}</label>
            {#if draft.otherOn}<input class="own" type="text" maxlength="500" aria-label={t("form.other_answer", question.question)} bind:value={draft.other} />{/if}
          {:else if question.type === "oui_non"}
            <div class="line">
              <label class="pick"><input type="radio" name={label} value={true} bind:group={draft.yes} />{" "}{t("form.yes")}</label>
              <label class="pick"><input type="radio" name={label} value={false} bind:group={draft.yes} />{" "}{t("form.no")}</label>
            </div>
          {:else if question.type === "texte_long"}
            <textarea rows="4" maxlength="4000" aria-labelledby={label} bind:value={draft.text}></textarea>
          {:else}
            <input type="text" maxlength="500" aria-labelledby={label} bind:value={draft.text} />
          {/if}
          {#if unanswered.has(question.id)}<p class="problem" id={label + "-missing"}>{t("form.required")}</p>{/if}
        </fieldset>
      {/each}
      </div>
      {#if waiting}<p class="muted" role="status">{t("form.waiting")}</p>{/if}
      <div class="line">
        <button type="submit" class="button primary" disabled={busy || waiting} title={t("form.keys")}>{t("form.send")}</button>
        <button type="button" class="button quiet" disabled={busy} onclick={dismiss}>{t("form.dismiss")}</button>
        {#if !closing}<span class="muted help">{t("form.help")}</span>{/if}
        {#if closing}
          <span class="closing" role="group" aria-label={t("form.close_confirm")}>
            <span>{t("form.close_confirm")}</span>
            <button type="button" class="button danger" disabled={busy} onclick={dismiss}>{t("form.close_yes")}</button>
            <button type="button" class="button" onclick={() => (closing = false)}>{t("form.keep")}</button>
          </span>
        {/if}
      </div>
    </form>
    {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
    </div>
  </section>
{/if}

<style>
  .form {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-3);
    border: 1px solid var(--color-accent);
    border-radius: var(--radius-md);
    background: var(--color-surface);
  }

  .head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-2);
  }

  .form.open {
    min-height: 13rem; /* the card gives way to its room, down to one question */
  }

  .head,
  .intro,
  .from-text,
  .line {
    flex: none;
  }

  .content {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    min-height: 0;
  }

  .form:not(.open) {
    flex: none;
  }

  .content[hidden] {
    display: none;
  }

  h2 {
    margin: 0;
    font-size: var(--text-md);
  }

  .intro {
    margin: 0;
  }

  form {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    min-height: 0;
  }

  /* the questions scroll, the buttons and the message field stay in sight */
  .questions {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    min-height: 0;
    overflow-y: auto;
  }

  fieldset {
    flex: none;
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    margin: 0;
    padding: var(--space-2);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-sm);
  }

  fieldset.unanswered {
    border-color: var(--color-danger);
  }

  legend {
    padding: 0 var(--space-1);
    font-weight: 600;
  }

  .number {
    color: var(--color-text-muted);
  }

  .pick {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    padding-inline: var(--space-2);
    border-radius: var(--radius-sm);
    cursor: pointer;
  }

  .pick:hover,
  .pick:has(input:checked) {
    background: var(--color-surface-raised);
  }

  .own,
  input[type="text"],
  textarea {
    font: inherit;
    width: 100%;
    box-sizing: border-box;
  }

  .line {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .closing {
    display: inline-flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    margin: 0;
  }

  .problem {
    color: var(--color-danger);
    margin: 0;
    font-size: var(--text-sm);
  }

  /* a phone: the room goes to the questions, the two buttons stay on one line */
  @media (max-width: 480px) {
    .help {
      display: none;
    }

    form > .line .button {
      padding-inline: var(--space-3);
    }
  }
</style>
