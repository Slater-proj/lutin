<script lang="ts">
  // The header of the open conversation: its title (renamed in place), pin, tools, and on this machine the model in memory and the model to use.
  import Icon from "./Icon.svelte";
  import { choiceValue, type Selector } from "../lib/machines";
  import { byUse } from "../lib/model_card";
  import { t, type MessageKey } from "../lib/messages";
  import { share } from "../lib/first_launch";
  import type { Conversation, InMemory } from "../lib/types";

  let {
    conversation,
    where,
    busy,
    renaming,
    titleDraft = $bindable(),
    titleBox = $bindable(),
    toolsOpen = $bindable(),
    hostName,
    engineStopped,
    readOnly,
    inMemory,
    choices,
    localByUse,
    onopenlist,
    onstartrename,
    onsaverename,
    ontitlekey,
    ontogglepin,
    onchoose,
    modelSize = null,
  }: {
    conversation: Conversation | null;
    where: string; // the machine that holds the conversation: "" for this one
    busy: boolean;
    renaming: boolean;
    titleDraft: string;
    titleBox: HTMLInputElement | null;
    toolsOpen: boolean;
    hostName: string; // the name of that machine, when it is another one
    engineStopped: boolean; // the engine of this machine does not run: its list of models is empty for that reason, not because none is installed
    readOnly: boolean; // a device that only reads: nothing here changes the conversation
    inMemory: InMemory | null;
    modelSize?: number | null; // the size of the model in use, on disk: what a loading model fills, about
    choices: Selector | null;
    localByUse: { use: string; names: string[] }[];
    onopenlist: () => void;
    onstartrename: () => void;
    onsaverename: () => Promise<void>;
    ontitlekey: (event: KeyboardEvent) => void;
    ontogglepin: () => Promise<void>;
    onchoose: (event: Event) => Promise<void>;
  } = $props();
</script>

<header>
  <button type="button" class="icon open-list" onclick={onopenlist}><Icon name="menu" /><span class="visually-hidden">{t("chat.show_list")}</span></button>
  {#if renaming}
    <form class="rename" onsubmit={(event) => (event.preventDefault(), void onsaverename())}>
      <label class="visually-hidden" for="title">{t("chat.title")}</label>
      <input id="title" maxlength="120" bind:value={titleDraft} bind:this={titleBox} onkeydown={ontitlekey} onblur={onsaverename} />
    </form>
  {:else}
    <h1>{conversation?.title || t("chat.untitled")}</h1>
    {#if conversation}
      {#if !readOnly}
      <button type="button" class="icon rename-button" onclick={onstartrename} disabled={busy}><Icon name="pencil" size={18} /><span class="visually-hidden">{t("chat.rename")}</span></button>
      <button type="button" class="icon pin-button" aria-pressed={conversation.pinned} onclick={ontogglepin} disabled={busy}>
        <Icon name="pin" size={18} /><span class="visually-hidden">{t(conversation.pinned ? "chat.unpin" : "chat.pin")}</span>
      </button>
      {/if}
      {#if !where}
        <button type="button" class="button quiet tools-button" aria-expanded={toolsOpen} title={t("tools.open_hint")} onclick={() => (toolsOpen = !toolsOpen)}>{t("tools.open")}<span class="visually-hidden"> {t("tools.title")}</span></button>
      {/if}
    {/if}
  {/if}
  {#if where}
    <p class="model on-host" title={t("chat.on_machine_help")}>{t("chat.on_machine", hostName)}</p>
  {:else}
  {#if inMemory?.known}
    {@const loading = inMemory.state === "loading"}
    {@const loadedGb = (inMemory.loading_bytes ?? 0) / 1e9}
    {@const filled = loading ? share(inMemory.loading_bytes, modelSize) : null}
    <span class="memory" class:loaded={inMemory.loaded} class:loading class:measured={filled !== null} role="status"
      title={loading ? t("chat.memory_loading_help") : inMemory.loaded ? t("chat.memory_in_help") : t("chat.memory_out_help")}
      >{#if filled !== null}<span class="gauge" aria-hidden="true"><span class="fill" style={`transform: scaleX(${filled})`}></span></span
      >{:else}<span class="dot" aria-hidden="true"></span>{/if
      }<span class="memory-text">{loading ? (loadedGb >= 0.1 ? t("chat.memory_loading_gb", loadedGb.toLocaleString(undefined, { maximumFractionDigits: 1 })) : t("chat.memory_loading")) : inMemory.loaded ? t("chat.memory_in") : t("chat.memory_out")}</span></span>
  {/if}
  <label class="model">
    <span>{t("chat.model")}</span>
    <select onchange={onchoose} disabled={busy || readOnly || !choices || (choices.local.length === 0 && choices.groups.length === 0)} title={choices?.missing?.off ? t("chat.machine_off_help", choices.missing.name) : undefined}>
      {#if !choices || (choices.local.length === 0 && choices.groups.length === 0)}
        <option>{engineStopped ? t("chat.engine_off_model") : t("chat.no_model")}</option>
      {:else}
        {#if choices.missing}
          <option value={choices.current} selected>{choices.missing.off ? t("chat.machine_off", choices.missing.model, choices.missing.name) : t("chat.model_missing", choices.missing.model)}</option>
        {/if}
        {#snippet option(machine: string, name: string)}
          <option value={choiceValue(machine, name)} selected={choiceValue(machine, name) === choices!.current}>{name}</option>
        {/snippet}
        {#snippet here()}
          {#each localByUse.flatMap((group) => group.names) as name (name)}{@render option("", name)}{/each}
        {/snippet}
        {#if choices.groups.length}
          {#if choices.local.length}<optgroup label={t("chat.this_machine")}>{@render here()}</optgroup>{/if}
          {#each choices.groups as group (group.machine)}
            <optgroup label={group.name}>
              {#each byUse(group.models).flatMap((part) => part.names) as name (name)}{@render option(group.machine, name)}{/each}
            </optgroup>
          {/each}
        {:else if localByUse.length > 1}
          <!-- One machine: the models grouped by what they are for (maintainer, 2026-11-22), conversation first. -->
          {#each localByUse as group (group.use)}
            <optgroup label={t(("card.use." + group.use) as MessageKey)}>
              {#each group.names as name (name)}{@render option("", name)}{/each}
            </optgroup>
          {/each}
        {:else}
          {@render here()}
        {/if}
      {/if}
    </select>
  </label>
  {/if}
</header>

<style>
  .icon {
    display: inline-flex;
    flex: none;
    align-items: center;
    justify-content: center;
    width: var(--target);
    height: var(--target);
    border: 0;
    border-radius: var(--radius-md);
    background: transparent;
    color: var(--color-text-muted);
    cursor: pointer;
  }

  .icon:hover:not(:disabled) {
    background: var(--color-surface-raised);
    color: var(--color-text);
  }

  .icon:disabled {
    cursor: not-allowed;
    opacity: 0.4;
  }

  .open-list {
    display: none;
  }

  header {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    min-height: 3.5rem;
    padding: var(--space-2) var(--space-4);
    border-bottom: 1px solid var(--color-border);
  }

  h1 {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    font-size: var(--text-md);
    font-weight: 650;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .rename {
    display: flex;
    flex: 1;
    min-width: 0;
  }

  .rename input {
    flex: 1;
    min-width: 0;
    min-height: 2.5rem;
    padding: 0 var(--space-3);
    border: 1px solid var(--color-accent);
    border-radius: var(--radius-md);
    background: var(--color-surface);
    font-weight: 650;
  }

  .pin-button[aria-pressed="true"] {
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
  }

  .model {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    font-size: var(--text-sm);
    color: var(--color-text-muted);
  }

  .memory {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    padding: var(--space-1) var(--space-2);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
    font-size: var(--text-sm);
    color: var(--color-text-muted);
    white-space: nowrap;
  }

  .memory .dot {
    width: 0.6rem;
    height: 0.6rem;
    border-radius: 50%;
    background: transparent;
    box-shadow: inset 0 0 0 2px var(--color-text-muted); /* an empty ring: nothing in memory */
  }

  .memory.loaded {
    border-color: var(--color-accent);
    color: var(--color-accent-text);
  }

  .memory.loaded .dot {
    background: var(--color-accent); /* a full dot: loaded. The words say it too, the colour is not alone */
    box-shadow: none;
  }

  .memory.loading {
    border-color: var(--color-accent);
  }

  /* A model on its way into memory, when its size is known: a gauge that fills as the graphics card takes it (2.2 step 6.5). It moves
     only when a new reading comes (transform), never on its own. */
  .memory .gauge {
    position: relative;
    display: block;
    inline-size: 2.5rem;
    block-size: 0.45rem;
    border-radius: var(--radius-pill);
    background: var(--color-surface-raised);
    box-shadow: inset 0 0 0 1px var(--color-border-strong);
    overflow: hidden;
  }

  .memory .gauge .fill {
    position: absolute;
    inset: 0;
    border-radius: var(--radius-pill);
    background: var(--color-accent);
    transform-origin: 0 50%;
    transition: transform var(--motion-slow) var(--ease-standard);
  }

  .memory.loading .dot {
    box-shadow: inset 0 0 0 2px var(--color-accent);
    background: conic-gradient(var(--color-accent) 0 30%, transparent 30% 100%); /* a quarter filled that turns: on its way into memory */
    animation: memory-loading var(--motion-working) linear infinite;
  }

  @keyframes memory-loading {
    to {
      transform: rotate(1turn);
    }
  }


  .on-host {
    margin: 0 0 0 auto;
    padding: var(--space-1) var(--space-3);
    border-radius: var(--radius-pill);
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    font-weight: 600;
  }

  select {
    min-height: 2.5rem;
    max-width: 14rem;
    padding: 0 var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-pill);
    background: var(--color-surface);
    color: var(--color-text);
    cursor: pointer;
  }

  @media (max-width: 900px) {
    .open-list {
      display: inline-flex;
    }

    /* Two rows: the title with its buttons, then the tools, the state of the model and the model (before, everything was on one row and the title
       was squeezed to nothing). The title's basis leaves room for the three buttons beside it only, so what follows wraps. */
    header {
      flex-wrap: wrap;
      row-gap: var(--space-1);
    }

    h1 {
      flex: 1 1 calc(100% - 12rem);
    }

    .rename {
      flex: 1 1 calc(100% - 12rem);
    }

    .tools-button {
      order: 10;
    }

    .memory {
      order: 11;
    }

    .model {
      order: 12;
      flex: 1 1 6rem;
      min-width: 0;
    }

    /* The label of the model list is hidden from the eyes but kept for screen readers (display: none would remove the name of the list). */
    .model span {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
      white-space: nowrap;
    }

    select {
      flex: 1;
      min-width: 0;
      max-width: none;
    }
  }

  @media (max-width: 520px) {
    header {
      padding: var(--space-2);
    }

    /* The words of the state stay for a screen reader and in the tooltip; the dot says it to the eyes. */
    .memory-text {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
      white-space: nowrap;
    }
  }
</style>
