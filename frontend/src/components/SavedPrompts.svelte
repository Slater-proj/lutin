<script lang="ts">
  // The saved prompts: texts kept under a name and called with a slash in the Chat (« /recap the budget »). The same library as « /prompt » in the Chat, here to read, change and delete them.
  // Reading is open to a paired device; saving and deleting need the configurator right (this machine or its declared administrator).
  import { onMount } from "svelte";
  import { api, ApiError } from "../lib/api";
  import { t } from "../lib/messages";
  import { isCommandName, PROMPT_NAME } from "../lib/prompts";
  import { may } from "../lib/rights.svelte";
  import RightsNote from "./RightsNote.svelte";
  import EmptyGuide from "./EmptyGuide.svelte";
  import NewForm from "./NewForm.svelte";

  type Prompt = { name: string; description: string; text: string };

  let prompts = $state<Prompt[] | null>(null);
  let problem = $state("");
  let making = $state(false); // the form is open

  function ready(key: "mail" | "simple"): void {
    name = t(`prompts.start_${key}_name`);
    text = t(`prompts.start_${key}_text`);
  }

  let busy = $state(false);
  let deleting = $state("");
  // The prompt being changed (empty: a new one is being written). A name cannot be changed afterwards.
  let editing = $state("");
  let name = $state("");
  let text = $state("");
  let filter = $state("");
  const visible = $derived(
    (prompts ?? []).filter((prompt) => !filter.trim() || (prompt.name + " " + prompt.text).toLowerCase().includes(filter.trim().toLowerCase())),
  );
  const typed = $derived(name.trim().toLowerCase());
  const nameProblem = $derived(!editing && typed ? (!PROMPT_NAME.test(typed) ? t("prompt.bad_name") : isCommandName(typed) ? t("prompt.reserved", typed) : (prompts ?? []).some((prompt) => prompt.name === typed) ? t("prompt.exists", typed) : "") : "");

  function explain(cause: unknown): string {
    if (cause instanceof ApiError) {
      if (cause.code === "configurator") return t("prompts.only_here");
      return cause.message || (cause.code === "unreachable" ? t("error.unreachable") : t("error.generic", cause.code));
    }
    return t("error.generic", String(cause));
  }

  async function act(action: () => Promise<void>): Promise<void> {
    if (busy) return;
    busy = true;
    try {
      problem = "";
      await action();
    } catch (cause) {
      problem = explain(cause);
    }
    busy = false;
  }

  const entry = (prompt: string): string => `/prompts/${encodeURIComponent(prompt)}`;

  function reset(): void {
    editing = "";
    name = "";
    text = "";
  }

  const read = async (): Promise<void> => {
    prompts = (await api<{ prompts: Prompt[] }>("GET", "/prompts")).prompts;
  };

  const load = (): Promise<void> => act(read);

  function edit(prompt: Prompt): void {
    problem = "";
    editing = prompt.name;
    name = prompt.name;
    text = prompt.text;
  }

  const save = (event: SubmitEvent): Promise<void> => {
    event.preventDefault();
    return act(async () => {
      await api("PUT", entry(editing || typed), { text });
      await read();
      reset();
    });
  };

  const remove = (prompt: Prompt): Promise<void> =>
    act(async () => {
      await api("DELETE", entry(prompt.name));
      await read();
      deleting = "";
      if (editing === prompt.name) reset();
    });

  onMount(() => {
    void load();
  });
</script>

<section class="prompts" aria-labelledby="prompts-title" data-testid="saved-prompts">
  <h2 id="prompts-title">{t("prompts.title")}</h2>
  <p class="muted">{t("prompts.intro")}</p>
  <RightsNote />
  {#if problem}<p class="problem" role="alert">{problem}</p>{/if}

  {#if prompts}
    {#if prompts.length === 0}
      {#if !making && !editing}<EmptyGuide icon="chat" text={t("prompts.none")} mark="prompts-empty" action={may() ? t("prompts.add_title") : ""} onaction={() => (making = true)} starts={[{ label: t("prompts.start_mail"), use: () => ready("mail") }, { label: t("prompts.start_simple"), use: () => ready("simple") }]} />{/if}
    {:else}
      {#if prompts.length > 5}
        <label class="filter"><span>{t("prompts.filter")}</span> <input id="prompts-filter" type="search" bind:value={filter} /></label>
      {/if}
      <ul class="list" aria-label={t("prompts.title")}>
        {#each visible as prompt (prompt.name)}
          <li class="item" data-prompt={prompt.name}>
            <div class="line">
              <strong>/{prompt.name}</strong>
            </div>
            <p class="muted preview">{prompt.description || prompt.text}</p>
            <div class="actions">
              <button type="button" class="button" disabled={busy || !may()} onclick={() => edit(prompt)}>{t("prompts.edit")}</button>
              {#if deleting === prompt.name}
                <span class="confirm" role="group" aria-label={t("prompts.delete_confirm", prompt.name)}>
                  <span>{t("prompts.delete_confirm", prompt.name)}</span>
                  <button type="button" class="button danger" disabled={busy} onclick={() => remove(prompt)}>{t("prompts.delete_yes")}</button>
                  <button type="button" class="button" onclick={() => (deleting = "")}>{t("chat.cancel")}</button>
                </span>
              {:else}
                <button type="button" class="button" disabled={busy || !may()} onclick={() => (deleting = prompt.name)}>{t("prompts.delete")}</button>
              {/if}
            </div>
          </li>
        {/each}
      </ul>
    {/if}

    {#if may()}
    <NewForm title={editing ? t("prompts.edit_title", editing) : t("prompts.add_title")} empty={prompts.length === 0} forceOpen={!!editing} bind:opened={making}>
    <form class="add" onsubmit={save}>
      <h3>{editing ? t("prompts.edit_title", editing) : t("prompts.add_title")}</h3>
      {#if !editing}
        <label for="prompt-name">{t("prompts.name")}</label>
        <input id="prompt-name" type="text" bind:value={name} maxlength="40" autocomplete="off" spellcheck="false" placeholder="recap" aria-describedby="prompt-name-help" required />
        <p class="muted" id="prompt-name-help">{t("prompts.name_help")}</p>
        {#if nameProblem}<p class="problem" role="alert">{nameProblem}</p>{/if}
      {/if}
      <label for="prompt-text">{t("prompts.text")}</label>
      <textarea id="prompt-text" rows="6" maxlength="20000" bind:value={text} aria-describedby="prompt-text-help"></textarea>
      <p class="muted" id="prompt-text-help">{t("prompts.text_help")}</p>
      <div class="actions">
        <button type="submit" class="button primary" disabled={busy || !text.trim() || (!editing && (!typed || !!nameProblem))}>{editing ? t("prompts.save") : t("prompts.add")}</button>
        {#if editing}<button type="button" class="button" onclick={reset}>{t("chat.cancel")}</button>{/if}
      </div>
    </form>
    </NewForm>
    {/if}
  {:else if !problem}
    <p class="muted">{t("prompts.loading")}</p>
  {/if}
</section>

<style>
  .prompts {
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

  h3 {
    font-size: var(--text-md);
  }

  .muted {
    color: var(--color-text-muted);
  }

  .preview {
    overflow: hidden;
    display: -webkit-box;
    -webkit-line-clamp: 3;
    line-clamp: 3;
    -webkit-box-orient: vertical;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }

  .list {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .item,
  .add {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    padding: var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
  }

  .line,
  .actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
  }


  label {
    font-weight: 600;
  }

  input[type="text"],
  textarea {
    max-width: 40rem;
    min-height: var(--target);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
    color: var(--color-text);
    font: inherit;
  }

  .danger {
    background: var(--color-danger-soft);
    color: var(--color-danger);
  }

  .problem {
    color: var(--color-danger);
    font-size: var(--text-sm);
  }
</style>
