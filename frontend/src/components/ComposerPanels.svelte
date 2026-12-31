<script lang="ts">
  // What the dock shows about the field itself: the message being rewritten, the « / » commands, what a command did and the messages waiting to be sent.
  import { COMMANDS, shownName, type Argument, type Suggestion } from "../lib/slash";
  import { written } from "../lib/slash_list.svelte";
  import CloseNote from "./CloseNote.svelte";
  import { language, t, type MessageKey } from "../lib/messages";

  let {
    editing,
    suggested,
    marked = 0,
    projectCommands,
    showHelp = $bindable(),
    commandNotice = $bindable(),
    queue = $bindable(),
    elsewhere = false,
    oncancel,
    onpick,
  }: {
    editing: number | null; // the stored position of the message being rewritten
    suggested: Suggestion[];
    marked?: number; // the line the keyboard is on (lib/slash_list.svelte.ts)
    projectCommands: { name: string; description: string }[];
    showHelp: boolean;
    commandNotice: string;
    queue: string[]; // messages typed while an answer runs
    elsewhere?: boolean; // the answer they wait for is written in another conversation
    oncancel: () => void;
    onpick: (text: string) => void; // a command chosen in the list fills the field
  } = $props();

  const what = (arg: Argument | undefined): string => (arg ? t(`slash.a.${arg}`) : "");
  /** The marked line stays in sight while the arrows go through the list. */
  function follow(line: HTMLElement, on: boolean) {
    const show = (now: boolean): void => void (now && line.scrollIntoView({ block: "nearest" }));
    show(on);
    return { update: show };
  }
</script>

{#if editing !== null}
  <p class="editing"><span>{t("chat.editing")}</span><button type="button" class="link" onclick={oncancel}>{t("chat.cancel")}</button></p>
{/if}
{#if suggested.length}
  <ul class="slash list" id="slash-list" role="listbox" tabindex="0" aria-label={t("slash.title")}>
    {#each suggested as entry, at (entry.name + (entry.command ?? "/"))}
      <!-- the keyboard goes through the list from the field, which keeps the focus -->
      <!-- svelte-ignore a11y_click_events_have_key_events -->
      <li id={"slash-" + at} role="option" aria-selected={at === marked} use:follow={at === marked} onpointerdown={(event) => event.preventDefault()} onclick={() => onpick(written(entry))}>
        <span class="command"><b>/{entry.name}</b>{#if entry.arg}{" "}<span class="arg">{what(entry.arg)}</span>{/if}</span>
        <span class="muted">{entry.command === null ? projectCommands.find((command) => command.name === entry.name)?.description || t("slash.project") : t(("slash.d." + entry.command) as MessageKey)}</span>
      </li>
    {/each}
  </ul>
{/if}
{#if showHelp && !suggested.length}
  <div class="slash help" role="region" aria-label={t("slash.title")}>
    <p><strong>{t("slash.title")}</strong> <button type="button" class="link" onclick={() => (showHelp = false)}>{t("verify.close")}</button></p>
    <ul>{#each COMMANDS as command (command.name)}<li><code>/{shownName(command, language())}{command.arg ? " " + what(command.arg) : ""}</code> {t(("slash.d." + command.name) as MessageKey)}</li>{/each}</ul>
    {#if projectCommands.length}<p>{t("slash.project_list")}</p><ul>{#each projectCommands as command (command.name)}<li><code>/{command.name}</code> {command.description}</li>{/each}</ul>{/if}
  </div>
{/if}
{#if commandNotice}<p class="command-notice" role="status"><span>{commandNotice}</span><CloseNote what={t("dock.notice")} onclose={() => (commandNotice = "")} /></p>{/if}
{#if queue.length}
  <ul class="queue" aria-label={t("queue.title")}>
    {#each queue as waiting, index (index)}
      <li><span class="next"><strong>{t(elsewhere ? "queue.waiting_other" : "queue.waiting")}</strong> {waiting}</span><button type="button" class="link" onclick={() => (queue = queue.filter((_, other) => other !== index))}>{t("queue.remove")}<span class="visually-hidden"> {waiting}</span></button></li>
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

  .queue li {
    flex-wrap: nowrap;
    align-items: center;
  }

  .next {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .slash.list {
    padding: var(--space-1);
  }

  .slash.list li {
    display: grid;
    grid-template-columns: 12rem minmax(0, 1fr);
    gap: 0 var(--space-3);
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-sm);
    cursor: pointer;
  }

  .slash.list li:hover {
    background: var(--color-surface-raised);
  }

  .slash.list li[aria-selected="true"] {
    background: var(--color-accent-soft);
  }

  .command {
    overflow-wrap: anywhere;
    font-family: var(--font-mono);
    color: var(--color-accent-text);
  }

  .command b {
    font-weight: 600;
  }

  .arg {
    color: var(--color-text-muted);
  }

  @media (max-width: 40rem) {
    .slash.list li {
      grid-template-columns: minmax(0, 1fr);
    }
  }

  .slash.help ul {
    padding-left: var(--space-4);
    list-style: disc;
  }

  .slash .muted {
    color: var(--color-text-muted);
  }

  .command-notice {
    display: flex;
    align-items: flex-start;
    gap: var(--space-2);
    max-height: 14rem;
    position: relative;
    overflow-y: auto;
    white-space: pre-line; /* « /recall » lists one passage per line */
    margin: 0;
    color: var(--color-accent-text);
    font-size: var(--text-sm);
  }
</style>
