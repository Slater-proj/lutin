<script lang="ts">
  // One file, the same everywhere in Lutin (a project, a conversation, the settings): its kind, its name (a press opens it), its size and its day, then what
  // one does with it. « Open » is always in sight; the rest is behind « … ».
  import type { Snippet } from "svelte";
  import { formatBytes, formatMoment } from "../lib/format";
  import { iconOf } from "../lib/folder_files";
  import { placeAt, placeBeside, type MenuPlace } from "../lib/menu_place";
  import { language, t } from "../lib/messages";
  import Icon from "./Icon.svelte";
  import type { MenuLine } from "./Menu.svelte";
  import MenuAt from "./MenuAt.svelte";

  let { name, size, date, where = "", href = "", onopen, onedit, lines = [], locked = "", before }: {
    name: string;
    size: number | null;
    /** Seconds since 1970; 0: not known. */
    date: number;
    /** The folder or the conversation it is in, when the list mixes several. */
    where?: string;
    /** Where the browser shows it; else `onopen` asks the machine to open it. */
    href?: string;
    onopen?: (() => void) | undefined;
    onedit?: (() => void) | undefined;
    lines?: readonly MenuLine[];
    /** Why it cannot be opened. */
    locked?: string;
    /** A box to tick. */
    before?: Snippet;
  } = $props();

  let menu = $state<MenuPlace | null>(null);
  const about = $derived([where, size === null ? "" : formatBytes(size, language()), date ? formatMoment(date, language()) : ""].filter(Boolean).join(" · "));
</script>

<li class="file-row" oncontextmenu={(event) => { if (!lines.length) return; event.preventDefault(); menu = placeAt(event, (event.currentTarget as HTMLElement).querySelector<HTMLElement>(".more")); }}>
  {@render before?.()}
  <span class="kind" aria-hidden="true"><Icon name={locked ? "shield" : iconOf(name)} size={18} /></span>
  <span class="who">
    {#if locked}<span class="name" title={locked}>{name}</span>
    {:else if href}<a class="name" {href} target="_blank" rel="noopener" title={t("files.open_tab", name)}>{name}</a>
    {:else if onopen}<button type="button" class="name" title={t("files.open_app", name)} onclick={onopen}>{name}</button>
    {:else}<span class="name">{name}</span>{/if}
    <span class="about">{about}</span>
  </span>
  <span class="does">
    {#if !locked && href}<a class="act open" {href} target="_blank" rel="noopener"><Icon name="eye" size={16} /><span class="word">{t("files.open")}</span><span class="visually-hidden"> {name}</span></a>
    {:else if !locked && onopen}<button type="button" class="act open" onclick={onopen}><Icon name="eye" size={16} /><span class="word">{t("files.open")}</span><span class="visually-hidden"> {name}</span></button>{/if}
    {#if onedit}<button type="button" class="act edit" onclick={onedit}><Icon name="pencil" size={16} /><span class="word">{t("files.edit")}</span><span class="visually-hidden"> {name}</span></button>{/if}
    {#if lines.length}<button type="button" class="act more" aria-haspopup="menu" title={t("files.more")} onclick={(event) => (menu = placeBeside(event.currentTarget))}><Icon name="more" size={18} /><span class="visually-hidden">{t("files.more_of", name)}</span></button>{/if}
  </span>
</li>

{#if menu}{#key menu}<MenuAt place={menu} label={name} {lines} onclose={() => (menu = null)} />{/key}{/if}

<style>
  .file-row {
    container-type: inline-size;
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target);
    padding: var(--space-1) var(--space-2);
    border-radius: var(--radius-md);
  }

  .file-row:hover,
  .file-row:focus-within {
    background: var(--color-surface-raised);
  }

  .kind {
    display: inline-flex;
    flex: none;
    color: var(--color-file);
  }

  .who {
    display: flex;
    flex: 1;
    flex-direction: column;
    min-width: 0;
  }

  .name {
    align-self: flex-start;
    max-width: 100%;
    padding: 0;
    overflow: hidden;
    border: 0;
    background: transparent;
    color: var(--color-text);
    font: inherit;
    font-weight: var(--weight-strong);
    text-align: left;
    text-decoration: none;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  button.name {
    cursor: pointer;
  }

  a.name:hover,
  button.name:hover {
    color: var(--color-accent-text);
    text-decoration: underline;
  }

  .about {
    overflow: hidden;
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .does {
    display: inline-flex;
    flex: none;
    gap: var(--space-1);
  }

  .act {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: var(--space-1);
    min-width: 2.25rem;
    min-height: 2.25rem;
    padding: 0 var(--space-2);
    border: 1px solid transparent;
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--color-text-muted);
    font: inherit;
    font-size: var(--text-sm);
    text-decoration: none;
    cursor: pointer;
  }

  .act.open {
    color: var(--color-accent-text);
    font-weight: var(--weight-strong);
  }

  .act:hover {
    border-color: var(--color-border-strong);
    background: var(--color-surface);
    color: var(--color-text);
  }

  @media (pointer: coarse) {
    .act {
      min-width: var(--target);
      min-height: var(--target);
    }
  }

  /* A narrow list keeps the pictures, and the room for the name. */
  @container (max-width: 30rem) {
    .word {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
    }
  }
</style>
