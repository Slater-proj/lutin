<script lang="ts">
  // The Ctrl+K palette (docs/modernization/PARITY.md, item 15; 2.2 step 6.4): one box to reach a screen, a conversation, a project or a
  // model, or to run an action (a new conversation, the theme, the animations). Opened from anywhere with Ctrl+K (⌘K on a Mac), chosen
  // with the arrows and Enter, closed with Escape. The lists are read from Lutin each time it opens (lib/palette.ts ranks them).
  import { onMount, tick } from "svelte";
  import { api } from "../lib/api";
  import { t, type MessageKey } from "../lib/messages";
  import { abilityEntries } from "../lib/abilities";
  import { AREAS } from "../lib/areas";
  import { chatAsk, type ChatAsk } from "../lib/chat_ask.svelte";
  import { AGENTS_GROUPS, AUTOMATIONS_GROUPS, EXTENSIONS_GROUPS, JOURNAL_GROUPS, MACHINES_GROUPS, MEMORY_GROUPS, MODELS_GROUPS, SETTINGS_GROUPS, flatten, type MenuGroup } from "../lib/menu_groups";
  import { applyMotion, MOTIONS } from "../lib/motion";
  import { iconOf, listEntries, rank, settingEntries, type Lists, type PaletteEntry } from "../lib/palette";
  import { FIELDS, GROUP_PLACES } from "../lib/settings";
  import { sweepTheme } from "../lib/theme_sweep";
  import type { Theme } from "../lib/theme";
  import Icon from "./Icon.svelte";

  const THEMES: Theme[] = ["light", "dark", "system"];
  /** The screens made of parts, with the messages that name them. */
  const MENUS: [string, readonly MenuGroup[]][] = [
    ["settings", SETTINGS_GROUPS], ["memory", MEMORY_GROUPS], ["machines", MACHINES_GROUPS], ["agents", AGENTS_GROUPS],
    ["automations", AUTOMATIONS_GROUPS], ["extensions", EXTENSIONS_GROUPS], ["journal", JOURNAL_GROUPS], ["models", MODELS_GROUPS],
  ];
  const PREFIX: Record<string, string> = { settings: "settings.s.", memory: "memory.tab.", machines: "machines.tab.", journal: "journal.tab.", models: "models.tab_" };
  const partLabel = (area: string, id: string): string => t(((PREFIX[area] ?? "agents.tab.") + id) as MessageKey);
  const STATIC: PaletteEntry[] = [
    { kind: "action", label: t("palette.new_conversation"), group: t("palette.actions"), target: "new" },
    { kind: "action", label: t("palette.open_queue"), group: t("palette.actions"), target: "queue" },
    ...AREAS.map((area): PaletteEntry => ({ kind: "area", label: t(("nav." + area.id) as MessageKey), group: t("palette.areas"), target: "#/" + area.id })),
    ...MENUS.flatMap(([area, groups]) => flatten(groups).map((id): PaletteEntry => ({ kind: "section", label: partLabel(area, id), group: t(("nav." + area) as MessageKey), target: `#/${area}/${id}` }))),
    ...THEMES.map((theme): PaletteEntry => ({ kind: "action", label: t("palette.theme_to", t(("display.theme." + theme) as MessageKey)), group: t("palette.actions"), target: "theme:" + theme })),
    ...MOTIONS.map((motion): PaletteEntry => ({ kind: "action", label: t("palette.motion_to", t(("display.motion." + motion) as MessageKey)), group: t("palette.actions"), target: "motion:" + motion })),
    ...abilityEntries((key) => t(key as MessageKey), t("palette.can")),
    // last: within one rank a screen or a section comes before a setting of the same name (« Moteurs » is the tab, not a setting)
    ...settingEntries(GROUP_PLACES, FIELDS, (name) => t(("settings.f." + name) as MessageKey), (address) => {
      const [, area, id] = address.split("/");
      return t(("nav." + area) as MessageKey) + " › " + partLabel(area, id);
    }),
  ];

  let open = $state(false);
  let typed = $state("");
  let index = $state(0);
  let box = $state<HTMLInputElement | null>(null);
  let read = $state<PaletteEntry[]>([]);
  let problem = $state("");
  let before: HTMLElement | null = null; // what had the focus: it gets it back when the palette is closed without going anywhere
  const shown = $derived(rank([...STATIC, ...read], typed));

  /** The conversations, projects and models, read again at each opening; a list that cannot be read is left out. */
  async function readLists(): Promise<void> {
    const [conversations, projects, models] = await Promise.all([
      api<{ conversations: Lists["conversations"] }>("GET", "/conversations").catch(() => null),
      api<{ projects: Lists["projects"]; current: string }>("GET", "/projects").catch(() => null),
      api<{ models: Lists["models"]; current: string }>("GET", "/models").catch(() => null),
    ]);
    if (!open) return;
    read = listEntries(
      {
        conversations: conversations?.conversations ?? [],
        projects: projects?.projects ?? [],
        models: models?.models ?? [],
        currentProject: projects?.current ?? "",
        currentModel: models?.current ?? "",
      },
      {
        conversations: t("palette.conversations"),
        projects: t("palette.projects"),
        models: t("palette.models"),
        untitled: t("palette.untitled"),
        useProject: (name) => t("palette.use_project", name),
        useModel: (name) => t("palette.use_model", name),
      },
    );
  }

  function close(): void {
    open = false;
    before?.focus();
    before = null;
  }

  const LAYERS = "[data-popover-content], [data-dropdown-menu-content], [data-dialog-content], [data-alert-dialog-content]";

  /** An open menu or panel keeps the focus for itself: it closes first, as Escape does, else nothing could be typed here. */
  async function closeLayers(): Promise<void> {
    for (let turn = 0; turn < 40 && document.querySelector(LAYERS); turn += 1) {
      if (turn % 10 === 0) document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true })); // one inside another: one each time
      await new Promise((resolve) => setTimeout(resolve, 25));
    }
  }

  async function show(): Promise<void> {
    await closeLayers();
    if (!open) before = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    open = true;
    typed = "";
    index = 0;
    problem = "";
    read = [];
    void readLists();
    await tick();
    box?.focus();
  }

  async function go(entry: PaletteEntry | undefined): Promise<void> {
    if (!entry) return;
    const [kind, value] = [entry.target.slice(0, entry.target.indexOf(":")), entry.target.slice(entry.target.indexOf(":") + 1)];
    try {
      if (entry.target === "new") {
        if (location.hash.startsWith("#/chat")) dispatchEvent(new CustomEvent("lutin-new-conversation"));
        location.hash = "#/chat";
      } else if (entry.target === "queue") {
        close();
        dispatchEvent(new Event("lutin-open-queue"));
        return;
      } else if (kind === "ask") {
        chatAsk.what = value as ChatAsk;
        if (!location.hash.startsWith("#/chat")) location.hash = "#/chat";
      } else if (entry.target.startsWith("#/")) {
        location.hash = entry.target;
      } else if (kind === "theme") {
        close();
        void sweepTheme(value as Theme);
        return;
      } else if (kind === "motion") {
        applyMotion(value as (typeof MOTIONS)[number]);
        close();
        return;
      } else if (kind === "project") {
        await api("POST", `/projects/${encodeURIComponent(value)}/select`, {});
        dispatchEvent(new Event("lutin-project-chosen"));
        dispatchEvent(new Event("lutin-projects"));
        location.hash = "#/projects";
      } else if (kind === "model") {
        await api("PATCH", "/settings", { model: value, machine: "" }); // a model of this machine: a lent one chosen before no longer answers
        dispatchEvent(new CustomEvent("lutin-models-changed")); // the chat reads its list of models again
      }
      open = false;
      before = null;
    } catch (cause) {
      problem = cause instanceof Error && cause.message ? cause.message : t("error.unreachable");
    }
  }

  function onKey(event: KeyboardEvent): void {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      index = Math.min(index + 1, shown.length - 1);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      index = Math.max(index - 1, 0);
    } else if (event.key === "Enter") {
      event.preventDefault();
      void go(shown[index]);
    } else if (event.key === "Escape") {
      close();
    }
  }

  onMount(() => {
    const onGlobal = (event: KeyboardEvent): void => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        void show();
      }
    };
    const onAsk = (): void => void show(); // the button of the bar at the top
    addEventListener("keydown", onGlobal);
    addEventListener("lutin-open-palette", onAsk);
    return () => {
      removeEventListener("keydown", onGlobal);
      removeEventListener("lutin-open-palette", onAsk);
    };
  });
</script>

{#if open}
  <div class="backdrop" role="presentation" onclick={close}></div>
  <div class="palette" role="dialog" aria-modal="true" aria-label={t("palette.title")}>
    <label class="visually-hidden" for="palette-box">{t("palette.title")}</label>
    <input id="palette-box" type="text" role="combobox" aria-expanded="true" aria-controls="palette-list" aria-activedescendant={shown[index] ? "palette-" + index : undefined}
      placeholder={t("palette.placeholder")} autocomplete="off" bind:value={typed} bind:this={box} oninput={() => (index = 0)} onkeydown={onKey} />
    <ul id="palette-list" role="listbox" aria-label={t("palette.title")}>
      {#each shown as entry, position (entry.target + entry.label)}
        <li id={"palette-" + position} role="option" data-kind={entry.kind} aria-selected={position === index} tabindex="-1" onclick={() => void go(entry)} onkeydown={onKey} onmouseenter={() => (index = position)}>
          <span class="mark" aria-hidden="true"><Icon name={iconOf(entry)} size={16} /></span>
          <span class="label">{entry.label}</span>
          <span class="group">{entry.group}</span>
        </li>
      {/each}
      {#if shown.length === 0}<li class="none">{t("olib.none")}</li>{/if}
    </ul>
    {#if problem}<p class="problem" role="alert">{problem}</p>{/if}
    <p class="keys">{t("palette.keys")}</p>
  </div>
{/if}

<style>
  .backdrop {
    position: fixed;
    inset: 0;
    z-index: 20;
    background: var(--color-scrim);
  }

  .palette {
    position: fixed;
    top: 12vh;
    left: 50%;
    z-index: 21;
    width: min(36rem, calc(100% - 2 * var(--space-4)));
    transform: translateX(-50%);
    padding: var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface);
    box-shadow: var(--shadow-3);
    animation: palette-in var(--motion-base) var(--ease-spring) both;
  }

  /* It drops in once when it opens; the list under it never moves. */
  @keyframes palette-in {
    from {
      opacity: 0;
      transform: translateX(-50%) translateY(calc(-1 * var(--motion-rise))) scale(0.98);
    }
  }

  .keys,
  .problem {
    margin: var(--space-2) var(--space-1) 0;
    font-size: var(--text-xs);
    color: var(--color-text-muted);
  }

  .problem {
    color: var(--color-danger);
    font-size: var(--text-sm);
  }

  input {
    width: 100%;
    min-height: var(--target);
    padding: var(--space-2) var(--space-3);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-bg);
  }

  ul {
    margin: var(--space-2) 0 0;
    padding: 0;
    list-style: none;
    max-height: 50vh;
    position: relative; /* the positioned texts inside (hidden for the eyes) scroll with it, never lengthen an outer area */
    overflow-y: auto;
  }

  li[role="option"] {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    width: 100%;
    min-height: var(--target);
    padding: var(--space-2) var(--space-3);
    border-radius: var(--radius-md);
    cursor: pointer;
  }

  li[aria-selected="true"] {
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
  }

  .label {
    flex: 1;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .mark {
    display: inline-flex;
    color: var(--color-text-muted);
  }

  li[aria-selected="true"] .mark {
    color: inherit;
  }

  .group {
    flex: none;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  li[aria-selected="true"] .group {
    color: inherit;
  }

  .none {
    padding: var(--space-2) var(--space-3);
    color: var(--color-text-muted);
  }
</style>
