<script lang="ts">
  // The shell: five areas, one navigation, the theme. Each area is a screen under screens/.
  import { onMount } from "svelte";
  import ActivityBar from "./components/ActivityBar.svelte";
  import Icon, { type IconName } from "./components/Icon.svelte";
  import LutinFace, { type Mood } from "./components/LutinFace.svelte";
  import { moodOf } from "./lib/lutin_mood";
  import { tabTitle } from "./lib/marks";
  import { tabMark } from "./lib/tab_mark.svelte";
  import { showsShellNote } from "./lib/read_only";
  import LutinBanners from "./components/LutinBanners.svelte";
  import DataMigrationBanner from "./components/DataMigrationBanner.svelte";
  import Palette from "./components/Palette.svelte";
  import { api, ApiError } from "./lib/api";
  import { setRights } from "./lib/rights.svelte";
  import { t, type MessageKey } from "./lib/messages";
  import { waiting, type NodeView } from "./lib/node";
  import { nextTheme, readTheme, type Theme } from "./lib/theme";
  import { sweepTheme } from "./lib/theme_sweep";
  import { fromLegacy } from "./lib/address";
  import type { Status } from "./lib/types";
  import Chat from "./screens/Chat.svelte";

  // Chat is the screen most visits open: it comes with the page. The others, and the guide of the first launch, are loaded the first time they are
  // shown (a file of their own each, kept by the browser after), so that the page does not read every screen before it can draw one.
  const loadSetup = (): Promise<typeof import("./screens/Setup.svelte")> => import("./screens/Setup.svelte");
  const SCREENS = {
    models: () => import("./screens/Models.svelte"),
    agents: () => import("./screens/Agents.svelte"),
    projects: () => import("./screens/Projects.svelte"),
    settings: () => import("./screens/Settings.svelte"),
  };

  const AREAS = ["chat", "agents", "projects", "models", "settings"] as const;
  type Area = (typeof AREAS)[number];

  function areaOf(hash: string): Area {
    const name = hash.replace(/^#\/?/, "").split("/")[0]; // `#/settings/safety` is the area Settings; what follows is for the screen
    return (AREAS as readonly string[]).includes(name) ? (name as Area) : "chat";
  }

  const legacy = fromLegacy(location.hash); // a bookmark of the old page (`/#conv=…`, `/#modeles`) leads to the same place here
  if (legacy) history.replaceState(null, "", legacy);
  let area = $state<Area>(areaOf(location.hash));
  let theme = $state<Theme>(readTheme());
  let status = $state<Status | null>(null);
  // The eyes of the logo follow the application: asleep when the engine is stopped, thinking while an answer is written, worried or sad when the
  // health of the machine says so, happy or angry for a moment when an answer ends or fails (window event « lutin-mood »).
  let healthLevel = $state<"ok" | "warning" | "critical" | "">("");
  let passing = $state<Mood | null>(null);
  let passingTimer: ReturnType<typeof setTimeout> | undefined;
  const mood = $derived(moodOf({ engineRunning: status ? status.engine.running : null, activeTurns: status?.active_turns.length ?? 0, health: healthLevel, passing }));
  let problem = $state("");
  let setupNeeded = $state<boolean | null>(null); // null while the server is asked: the shell is not drawn first and replaced a moment later
  const KEPT_CHAT = "lutin.last-chat"; // kept for the tab (not sent anywhere): a reload, or the language changed in Settings, must not forget it
  const keptChat = (): string | null => {
    try {
      return /^[0-9a-f]{8}$/.test(sessionStorage.getItem(KEPT_CHAT) ?? "") ? sessionStorage.getItem(KEPT_CHAT) : null;
    } catch {
      return null;
    }
  };
  let lastChat = $state<string | null>(keptChat()); // the conversation open in the Chat the last time: the « Chat » link comes back to it after a visit to another area
  let nodeWaiting = $state(0); // rights requests and a shutdown asked by another machine: a badge on Settings, as on the old page (ADR 0016, stage 5)

  async function refreshNode(): Promise<void> {
    nodeWaiting = waiting(await api<NodeView>("GET", "/node").catch(() => null));
  }

  // The mark of the tab (« ⏳ » while an answer is written or a task works, « ✋ » when one waits for an approval, « ✅ » when one ended while the tab was
  // hidden) belongs to the shell, so that it stays on every screen and in every conversation: it follows what the server says runs on this machine, not
  // the Chat being open.
  const baseTitle = document.title || "Lutin";
  $effect(() => {
    const running = tabMark.writing === null ? (status?.active_turns ?? []) : [...new Set([...(status?.active_turns ?? []), tabMark.writing])];
    document.title = tabTitle(baseTitle, running, status?.pending_approvals ?? [], tabMark.doneUnseen);
  });

  async function refreshStatus(): Promise<void> {
    try {
      const now = await api<Status>("GET", "/status");
      if (document.hidden && status?.active_turns.some((id) => !now.active_turns.includes(id))) tabMark.doneUnseen = true; // something ended while nobody looked
      status = now;
      setRights(now.access);
      problem = "";
    } catch (cause) {
      problem = cause instanceof ApiError && cause.message ? cause.message : t("error.unreachable");
    }
  }

  function changeTheme(event: MouseEvent): void {
    theme = nextTheme(theme);
    void sweepTheme(theme, event);
  }

  onMount(() => {
    const onHash = (): void => {
      area = areaOf(location.hash);
    };
    const onStatus = (): void => void refreshStatus(); // what a screen changed and the shell shows: a banner of Lutin's version
    const onMood = (event: Event): void => {
      passing = (event as CustomEvent<Mood>).detail;
      clearTimeout(passingTimer);
      passingTimer = setTimeout(() => (passing = null), 4000);
      void refreshStatus();
    };
    const readHealth = (): void => {
      void api<{ level: "ok" | "warning" | "critical" }>("GET", "/health").then((answer) => (healthLevel = answer.level), () => undefined);
    };
    addEventListener("lutin-mood", onMood);
    const onTheme = (event: Event): void => void (theme = (event as CustomEvent<Theme>).detail); // chosen in Settings > Display
    addEventListener("lutin-theme", onTheme);
    readHealth();
    const lively = setInterval(() => readHealth(), 15000);
    const running = setInterval(() => void refreshStatus(), 5000); // what runs: the tab, the marks of the conversations (the same reading every screen uses)
    const onVisible = (): void => {
      if (!document.hidden) tabMark.doneUnseen = false;
    };
    document.addEventListener("visibilitychange", onVisible);
    const onNode = (event: Event): void => {
      nodeWaiting = (event as CustomEvent<number>).detail; // announced by the « Lend this machine » group after each of its readings
    };
    const onChatOpen = (event: Event): void => {
      lastChat = (event as CustomEvent<string | null>).detail;
      try {
        if (lastChat) sessionStorage.setItem(KEPT_CHAT, lastChat);
        else sessionStorage.removeItem(KEPT_CHAT);
      } catch {
        /* storage blocked: the link just does not remember */
      }
    };
    addEventListener("hashchange", onHash);
    addEventListener("lutin-chat-open", onChatOpen);
    addEventListener("lutin-node", onNode);
    addEventListener("lutin-status", onStatus);
    void refreshStatus();
    void refreshNode();
    const timer = setInterval(() => void refreshNode(), 15000);
    api<{ needed: boolean }>("GET", "/setup").then((answer) => (setupNeeded = answer.needed), () => (setupNeeded = false)); // a server that does not answer must not trap the person in a guide
    return () => {
      removeEventListener("hashchange", onHash);
      removeEventListener("lutin-chat-open", onChatOpen);
      removeEventListener("lutin-node", onNode);
      removeEventListener("lutin-status", onStatus);
      removeEventListener("lutin-mood", onMood);
      removeEventListener("lutin-theme", onTheme);
      clearInterval(lively);
      clearInterval(running);
      document.removeEventListener("visibilitychange", onVisible);
      clearTimeout(passingTimer);
      clearInterval(timer);
    };
  });
</script>

{#if setupNeeded === null}
  <p class="loading" role="status">{t("setup.engine_looking")}</p>
{:else if setupNeeded}
  {#await loadSetup() then screen}<screen.default {status} onfinished={() => ((setupNeeded = false), void refreshStatus())} />{/await}
{:else}
<a class="skip" href="#main">{t("a11y.skip")}</a>
<Palette />
<div class="shell">
  <nav class="rail" aria-label={t("nav.label")}>
    <p class="brand"><LutinFace {mood} size={32} tile /><span>Lutin</span></p>
    <ul>
      {#each AREAS as name (name)}
        <li>
          <a href={"#/" + name + (name === "chat" && lastChat ? "/" + lastChat : "")} aria-current={area === name ? "page" : undefined}>
            <Icon name={name as IconName} /><span>{t(("nav." + name) as MessageKey)}</span>
            {#if name === "settings" && nodeWaiting > 0}<span class="count" aria-hidden="true">{nodeWaiting}</span><span class="visually-hidden">{t("nav.waiting", nodeWaiting)}</span>{/if}
            <!-- The health light of the old page: the machine needs attention (memory, disk, graphics card), the details in Settings › Health. -->
            {#if name === "settings" && (healthLevel === "warning" || healthLevel === "critical")}<span class={"health-dot " + healthLevel} title={t("nav.health_" + healthLevel as MessageKey)} aria-hidden="true"></span><span class="visually-hidden">{t(("nav.health_" + healthLevel) as MessageKey)}</span>{/if}
          </a>
        </li>
      {/each}
    </ul>
    <div class="foot">
      <button type="button" class="theme" onclick={changeTheme}><Icon name={theme as IconName} size={18} /><span>{t(("theme." + theme) as MessageKey)}</span></button>
      {#if status?.offline}<a class="offline-mark" href="#/settings/safety" title={t("offline.mark_title")}>{t("offline.mark")}</a>{/if}
      {#if status}<p class="version">Lutin {status.version}</p>{/if}
    </div>
  </nav>
  <main id="main" tabindex="-1">
    {#if problem}<p class="banner" role="alert">{problem}</p>{/if}
    <ActivityBar />
    <LutinBanners {status} onchanged={refreshStatus} />
    <DataMigrationBanner {status} />
    {#if showsShellNote(status, area)}
      <!-- a device paired without the write right (SECURITY-017): said once, up front, on every screen; the Chat says it where its composer would be -->
      <p class="read-only-note" role="note">{t("readonly.note")}</p>
    {/if}
    {#if area === "chat"}
      <Chat {status} onchanged={refreshStatus} />
    {:else if area === "models"}
      {#await SCREENS.models() then screen}<screen.default {status} onchanged={refreshStatus} />{/await}
    {:else if area === "agents"}
      {#await SCREENS.agents() then screen}<screen.default />{/await}
    {:else if area === "projects"}
      {#await SCREENS.projects() then screen}<screen.default />{/await}
    {:else}
      {#await SCREENS.settings() then screen}<screen.default />{/await}
    {/if}
  </main>
</div>
{/if}

<style>
  .loading {
    padding: var(--space-6);
    color: var(--color-text-muted);
  }

  .skip {
    position: absolute;
    left: var(--space-2);
    top: -10rem;
    z-index: 10;
    padding: var(--space-2) var(--space-4);
    border-radius: var(--radius-md);
    background: var(--color-surface);
  }

  .skip:focus {
    top: var(--space-2);
  }

  .shell {
    display: grid;
    grid-template-columns: var(--rail-width) minmax(0, 1fr);
    grid-template-rows: minmax(0, 1fr); /* one row the height of the window: a long screen scrolls inside <main>, never the whole page under the navigation */
    height: 100%;
  }

  .rail {
    display: flex;
    flex-direction: column;
    gap: var(--space-5);
    padding: var(--space-4) var(--space-3);
    border-right: 1px solid var(--color-border);
    background: var(--color-surface);
  }

  .brand {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    padding: var(--space-1) var(--space-2);
    font-size: var(--text-lg);
    font-weight: 700;
    letter-spacing: -0.01em;
  }

  ul {
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    margin: 0;
    padding: 0;
    list-style: none;
  }

  li a {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    min-height: var(--target);
    padding: 0 var(--space-3);
    border-radius: var(--radius-md);
    color: var(--color-text-muted);
    font-weight: 500;
    text-decoration: none;
  }

  /* only where a pointer hovers: on a touch screen the last link touched kept this colour, one label darker than the others (QA V13) */
  @media (hover: hover) {
    li a:hover {
      background: var(--color-surface-raised);
      color: var(--color-text);
    }
  }

  li a[aria-current="page"] {
    background: var(--color-accent-soft);
    color: var(--color-accent-text);
    font-weight: 650;
  }

  /* What waits for an answer (Settings): a count at the end of the line, at the corner of the icon on a phone. */
  li a {
    position: relative;
  }

  .health-dot {
    width: 0.6rem;
    height: 0.6rem;
    margin-left: auto;
    border-radius: 50%;
    background: var(--color-warning-soft);
    box-shadow: inset 0 0 0 2px var(--color-danger); /* a ring: attention; a full dot: critical (the title says which, the colour is not alone) */
    flex: none;
  }

  .health-dot.critical {
    background: var(--color-danger);
  }

  .count {
    min-width: 1.4rem;
    margin-left: auto;
    padding: 0 var(--space-1);
    border-radius: var(--radius-pill);
    background: var(--color-warning-soft);
    color: var(--color-text);
    font-size: var(--text-xs);
    font-weight: 700;
    text-align: center;
  }

  .foot {
    display: flex;
    flex-direction: column;
    align-items: stretch;
    gap: var(--space-2);
    margin-top: auto;
    font-size: var(--text-sm);
  }

  .theme {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-height: var(--target);
    padding: 0 var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: transparent;
    color: var(--color-text-muted);
    cursor: pointer;
  }

  .theme:hover {
    background: var(--color-surface-raised);
    color: var(--color-text);
  }

  .version {
    padding: 0 var(--space-3);
    color: var(--color-text-muted);
  }

  .version {
    font-size: var(--text-xs);
  }

  .offline-mark {
    align-self: flex-start;
    margin: 0 var(--space-3);
    padding: var(--space-1) var(--space-2);
    border-radius: var(--radius-md);
    background: var(--color-warning-soft);
    color: var(--color-text);
    font-size: var(--text-sm);
  }

  main {
    position: relative; /* the containing block of what is positioned inside (a text hidden for the eyes): it scrolls with <main> instead of lengthening the page */
    display: flex;
    flex-direction: column;
    min-width: 0;
    min-height: 0;
    overflow-y: auto; /* a long screen scrolls here: the navigation stays in place, and on a phone nothing covers the bar at the bottom */
    outline: none;
  }

  .read-only-note {
    margin: var(--space-3);
    padding: var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    color: var(--color-text-muted);
  }

  .banner {
    margin: var(--space-3);
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--color-danger);
    border-radius: var(--radius-md);
    background: var(--color-danger-soft);
  }

  /* Narrow screens (a phone held upright, down to 360 px): the navigation becomes a bar at the bottom, an icon above each name. */
  @media (max-width: 720px) {
    .shell {
      grid-template-columns: minmax(0, 1fr);
      grid-template-rows: minmax(0, 1fr) auto;
    }

    .rail {
      grid-row: 2;
      flex-direction: row;
      padding: var(--space-1) var(--space-1) max(var(--space-1), env(safe-area-inset-bottom));
      border-top: 1px solid var(--color-border);
      border-right: 0;
    }

    .brand,
    .foot {
      display: none;
    }

    ul {
      flex: 1;
      flex-direction: row;
    }

    li {
      flex: 1;
      min-width: 0;
    }

    li a {
      flex-direction: column;
      justify-content: center;
      gap: 2px;
      min-height: 3.25rem;
      padding: var(--space-1);
      font-size: var(--text-xs);
    }

    .count {
      position: absolute;
      top: 2px;
      right: 2px;
      margin: 0;
    }

    /* at the corner of the icon, like the count: in the column of a phone it fell below the name, outside the button */
    .health-dot {
      position: absolute;
      top: 6px;
      left: calc(50% + 8px);
      margin: 0;
    }
  }
</style>
