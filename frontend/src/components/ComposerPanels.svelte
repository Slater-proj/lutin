<script lang="ts">
  // What the dock shows about the field itself: the message being rewritten, the « / » commands, what a command did and the messages waiting to be sent.
  import { COMMANDS, suggest as suggestCommands } from "../lib/slash";
  import { t, type MessageKey } from "../lib/messages";

  let {
    editing,
    suggested,
    projectCommands,
    showHelp = $bindable(),
    commandNotice,
    queue = $bindable(),
    oncancel,
    onpick,
  }: {
    editing: number | null; // the stored position of the message being rewritten
    suggested: ReturnType<typeof suggestCommands>;
    projectCommands: { name: string; description: string }[];
    showHelp: boolean;
    commandNotice: string;
    queue: string[]; // messages typed while an answer runs
    oncancel: () => void;
    onpick: (text: string) => void; // a command chosen in the list fills the field
  } = $props();
</script>

{#if editing !== null}
  <p class="editing"><span>{t("chat.editing")}</span><button type="button" class="link" onclick={oncancel}>{t("chat.cancel")}</button></p>
{/if}
{#if suggested.length}
  <ul class="slash" aria-label={t("slash.title")}>
    {#each suggested as entry (entry.name)}
      <li><button type="button" class="link" onclick={() => onpick("/" + entry.name + (entry.arg || entry.project ? " " : ""))}>/{entry.name}{entry.arg ? " " + entry.arg : ""}</button>
        <span class="muted">{entry.project ? projectCommands.find((command) => command.name === entry.name)?.description || t("slash.project") : t(("slash.d." + entry.name) as MessageKey)}</span></li>
    {/each}
  </ul>
{/if}
{#if showHelp}
  <div class="slash help" role="region" aria-label={t("slash.title")}>
    <p><strong>{t("slash.title")}</strong> <button type="button" class="link" onclick={() => (showHelp = false)}>{t("chat.cancel")}</button></p>
    <ul>{#each COMMANDS as command (command.name)}<li><code>/{command.name}{command.arg ? " " + command.arg : ""}</code> {t(("slash.d." + command.name) as MessageKey)}</li>{/each}</ul>
    {#if projectCommands.length}<p>{t("slash.project_list")}</p><ul>{#each projectCommands as command (command.name)}<li><code>/{command.name}</code> {command.description}</li>{/each}</ul>{/if}
  </div>
{/if}
{#if commandNotice}<p class="command-notice" role="status">{commandNotice}</p>{/if}
{#if queue.length}
  <ul class="queue" aria-label={t("queue.title")}>
    {#each queue as waiting, index (index)}
      <li><span>{t("queue.waiting")} {waiting}</span><button type="button" class="link" onclick={() => (queue = queue.filter((_, other) => other !== index))}>{t("queue.remove")}<span class="visually-hidden"> {waiting}</span></button></li>
    {/each}
  </ul>
{/if}

<style>
  .editing {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3);
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    background: var(--color-accent-soft);
    font-size: var(--text-sm);
  }

  .link {
    min-height: 2rem;
    padding: 0 var(--space-2);
    border: 0;
    background: transparent;
    color: var(--color-accent-text);
    font-weight: 650;
    text-decoration: underline;
    cursor: pointer;
  }

  .slash,
  .queue {
    margin: 0;
    padding: var(--space-2) var(--space-3);
    list-style: none;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-surface);
    font-size: var(--text-sm);
    max-height: 14rem;
    position: relative; /* the texts hidden for the eyes inside are placed here and scroll with it, never by <main> (which would scroll too) */
    overflow-y: auto;
  }

  .slash li,
  .queue li {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: baseline;
    overflow-wrap: anywhere;
  }

  .slash.help ul {
    padding-left: var(--space-4);
    list-style: disc;
  }

  .slash .muted {
    color: var(--color-text-muted);
  }

  .command-notice {
    white-space: pre-line; /* « /recall » lists one passage per line */
    margin: 0;
    color: var(--color-accent-text);
    font-size: var(--text-sm);
  }
</style>
