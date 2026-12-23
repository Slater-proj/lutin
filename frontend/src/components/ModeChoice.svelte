<script lang="ts">
  // How this conversation answers: its mode, and how long a mission may last.
  import Icon, { type IconName } from "./Icon.svelte";
  import Pop from "./Pop.svelte";
  import { t, type MessageKey } from "../lib/messages";
  import type { ConversationOptions } from "../lib/types";

  let { options, onchange }: { options: ConversationOptions; onchange: (patch: Partial<ConversationOptions>) => void } = $props();

  type Mode = ConversationOptions["mode"];
  const MODES: [Mode, IconName][] = [["general", "spark"], ["technical", "code"], ["scenario", "write"], ["research", "search"], ["chat", "chat"], ["mission", "flag"]];
  const HOURS = [1, 2, 4, 8, 12, 24, 48, 72];
  const nameOf = (mode: Mode): string => t(("opt.mode." + mode) as MessageKey);
  const icon = $derived(MODES.find(([mode]) => mode === options.mode)?.[1] ?? "spark");
</script>

<Pop kind="mode" name={t("opt.mode_title")} label={t("opt.mode_button", nameOf(options.mode))} title={t(("opt.mode_help." + options.mode) as MessageKey)}>
  {#snippet trigger()}<Icon name={icon} size={18} /><span class="pick-text">{nameOf(options.mode)}</span><Icon name="chevron" size={14} />{/snippet}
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
</Pop>

<style>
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
