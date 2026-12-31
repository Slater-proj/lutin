<script lang="ts">
  // How this conversation answers: its mode, how long a mission may last, and its style (StylePanel), opened in the same panel: the row of the composer
  // has no room for one more button.
  import { tick } from "svelte";
  import { chatAsk } from "../lib/chat_ask.svelte";
  import Icon, { type IconName } from "./Icon.svelte";
  import Pop from "./Pop.svelte";
  import StylePanel from "./StylePanel.svelte";
  import { tidy } from "../lib/answer_style";
  import { t, type MessageKey } from "../lib/messages";
  import type { ConversationOptions } from "../lib/types";

  let { options, models = [], online = false, styled = true, onchange }: {
    options: ConversationOptions;
    models?: string[];
    online?: boolean;
    /** Whether this conversation can have a style: not one that another machine keeps. */
    styled?: boolean;
    onchange: (patch: Partial<ConversationOptions>) => void;
  } = $props();

  let open = $state(false);
  let part = $state<"mode" | "style">("mode");
  const style = $derived(tidy(options.style ?? {}));
  const styleName = $derived(styled && Object.keys(style).length ? (style.name ?? t("style.custom")) : "");

  $effect(() => {
    if (!open) part = "mode"; // opened again, it shows the modes
  });

  $effect(() => {
    if (chatAsk.what !== "style") return; // asked from the Ctrl+K palette
    chatAsk.what = "";
    if (!styled) return;
    open = true;
    void tick().then(() => show("style")); // after the effect above: opening shows the modes first
  });

  function show(next: "mode" | "style"): void {
    part = next;
    void tick().then(() => document.querySelector<HTMLElement>(next === "style" ? ".pop-mode .back" : ".pop-mode .to-style")?.focus());
  }

  type Mode = ConversationOptions["mode"];
  const MODES: [Mode, IconName][] = [["general", "spark"], ["technical", "code"], ["scenario", "write"], ["research", "search"], ["chat", "chat"], ["mission", "flag"]];
  const HOURS = [1, 2, 4, 8, 12, 24, 48, 72];
  const nameOf = (mode: Mode): string => t(("opt.mode." + mode) as MessageKey);
  const icon = $derived(MODES.find(([mode]) => mode === options.mode)?.[1] ?? "spark");
</script>

<Pop kind="mode" bind:open wide={part === "style"} name={t(part === "style" ? "style.title" : "opt.mode_title")} label={t("opt.mode_button", nameOf(options.mode) + (styleName ? " · " + styleName : ""))} title={t(("opt.mode_help." + options.mode) as MessageKey)}>
  {#snippet trigger()}<Icon name={icon} size={18} /><span class="pick-text">{nameOf(options.mode)}{#if styleName}<span class="style-name">{" · " + styleName}</span>{/if}</span>{#if styleName}<span class="styled" aria-hidden="true"></span>{/if}<Icon name="chevron" size={14} />{/snippet}
  {#if part === "style"}
    <button type="button" class="turn back" onclick={() => show("mode")}><span class="flip"><Icon name="right" size={16} /></span>{t("style.back")}</button>
    <StylePanel {options} {models} {online} {onchange} />
  {:else}
  <div class="modes" role="radiogroup" aria-label={t("opt.mode")}>
    {#each MODES as [mode, drawing] (mode)}
      <label>
        <input type="radio" name="conversation-mode" value={mode} checked={options.mode === mode} onchange={() => onchange({ mode })} />
        <span class="drawing"><Icon name={drawing} size={18} /></span>
        <span>{nameOf(mode)}<small>{t(("opt.mode_help." + mode) as MessageKey)}</small></span>
      </label>
    {/each}
  </div>
  {#if options.mode === "mission"}
    <label class="pop-field">
      <span>{t("opt.mission_hours")}</span>
      <select value={options.mission_hours} onchange={(event) => onchange({ mission_hours: Number(event.currentTarget.value) })}>
        {#each HOURS as hours (hours)}<option value={hours}>{t("opt.hours", hours)}</option>{/each}
      </select>
    </label>
  {/if}
  {#if styled}
    <button type="button" class="turn to-style" onclick={() => show("style")}>
      <span class="drawing"><Icon name="style" size={18} /></span>
      <span class="words">{t("style.title")}<small>{styleName || t("style.none_help")}</small></span>
      <Icon name="right" size={16} />
    </button>
  {/if}
  {/if}
</Pop>

<style>
  .turn {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    min-height: var(--target);
    padding: var(--space-1) var(--space-2);
    border: 0;
    border-radius: var(--radius-md);
    background: transparent;
    color: var(--color-text);
    font: inherit;
    font-weight: var(--weight-strong);
    text-align: left;
    cursor: pointer;
  }

  .turn:hover {
    background: var(--color-surface-raised);
  }

  .to-style {
    border-top: 1px solid var(--color-border);
    border-radius: 0 0 var(--radius-md) var(--radius-md);
  }

  .words {
    flex: 1;
    min-width: 0;
  }

  .back {
    gap: var(--space-2);
    color: var(--color-accent-text);
  }

  .flip {
    display: inline-flex;
    transform: scaleX(-1);
  }

  .style-name {
    color: var(--color-accent-text);
  }

  .pick-text {
    max-width: 13rem;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  /* On a phone the names are left out of the row: a dot says that a style is on. */
  .styled {
    display: none;
    width: 0.5rem;
    height: 0.5rem;
    border-radius: 50%;
    background: var(--color-accent);
  }

  @container (max-width: 38rem) {
    .styled {
      display: block;
    }
  }

  .modes {
    display: flex;
    flex-direction: column;
  }

  .modes label {
    display: flex;
    align-items: flex-start;
    gap: var(--space-3);
    padding: var(--space-2);
    border-radius: var(--radius-md);
    font-weight: var(--weight-strong);
    cursor: pointer;
  }

  .modes label:hover {
    background: var(--color-surface-raised);
  }

  .modes label:has(input:checked) {
    background: var(--color-accent-soft);
  }

  /* On the soft accent the muted grey would be too faint. */
  .modes label:has(input:checked) small {
    color: var(--color-text);
  }

  .modes label:has(input:focus-visible) {
    outline: 2px solid var(--color-focus);
    outline-offset: -2px;
  }

  input {
    flex: none;
    width: 1.1rem;
    height: 1.1rem;
    margin: 0.15rem 0 0;
    accent-color: var(--color-accent);
    outline: none;
  }

  .drawing {
    display: inline-flex;
    margin-top: 0.1rem;
    color: var(--color-text-muted);
  }
</style>
