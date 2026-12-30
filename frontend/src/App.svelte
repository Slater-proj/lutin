<script lang="ts">
  // The shell (Atelier, 3.0): the rail of the areas (lib/areas.ts), the bar at the top, and the screen of the area, each under screens/.
  import { seenInterval } from "./lib/seen_interval";
  import { onMount } from "svelte";
  import ActivityBar from "./components/ActivityBar.svelte";
  import ReloadNotice from "./components/ReloadNotice.svelte";
  import Rail from "./components/Rail.svelte";
  import TopBar from "./components/TopBar.svelte";
  import type { Mood } from "./components/LutinFace.svelte";
  import { areaOf, pageOf, type AreaId } from "./lib/areas";
  import { moodOf } from "./lib/lutin_mood";
  import { tabTitle } from "./lib/marks";
  import { tabMark } from "./lib/tab_mark.svelte";
  import { showsShellNote } from "./lib/read_only";
  import LutinBanners from "./components/LutinBanners.svelte";
  import DataMigrationBanner from "./components/DataMigrationBanner.svelte";
  import Palette from "./components/Palette.svelte";
  import { api, ApiError } from "./lib/api";
  import { setRights } from "./lib/rights.svelte";
  import { t } from "./lib/messages";
  import { waiting, type NodeView } from "./lib/node";
  import { nextTheme, readTheme, type Theme } from "./lib/theme";
  import { stalePage, watchTyping } from "./lib/stale_page.svelte";
  import { sweepTheme } from "./lib/theme_sweep";
  import type { Status } from "./lib/types";
  import Chat from "./screens/Chat.svelte";

  // Chat is the screen most visits open: it comes with the page. The others, and the guide of the first launch, are loaded the first time they are
  // shown (a file of their own each, kept by the browser after), so that the page does not read every screen before it can draw one.
  const loadSetup = (): Promise<typeof import("./screens/Setup.svelte")> => import("./screens/Setup.svelte");
  const SCREENS = {
    models: () => import("./screens/Models.svelte"),
    agents: () => import("./screens/Agents.svelte"),
    creations: () => import("./screens/Creations.svelte"),
    projects: () => import("./screens/Projects.svelte"),
    settings: () => import("./screens/Settings.svelte"),
    map: () => import("./screens/Map.svelte"),
    memory: () => import("./screens/Memory.svelte"),
    automations: () => import("./screens/Automations.svelte"),
    machines: () => import("./screens/Machines.svelte"),
    extensions: () => import("./screens/Extensions.svelte"),
    journal: () => import("./screens/Journal.svelte"),
  };

  const inGallery = (): boolean => location.hash === "#/gallery"; // the design system, for whoever draws a screen: no menu leads to it
  let area = $state<AreaId>(areaOf(location.hash));
  let gallery = $state(inGallery());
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
  let nodeWaiting = $state(0); // rights requests and a shutdown asked by another machine: a badge on Machines, where they are answered (ADR 0016, stage 5)

  async function refreshNode(): Promise<void> {
    nodeWaiting = waiting(await api<NodeView>("GET", "/node").catch(() => null));
  }

  // The mark of the tab (« ⏳ » while an answer is written or a task works, « ✋ » when one waits for an approval, « ✅ » when one ended while the tab was
  // hidden) belongs to the shell, so that it stays on every screen and in every conversation: it follows what the server says runs on this machine, not
  // the Chat being open.
  const baseTitle = document.title || "Lutin";
  $effect(() => {
    const running = tabMark.writing === null ? (status?.active_turns ?? []) : [...new Set([...(status?.active_turns ?? []), tabMark.writing])];
    document.title = tabTitle(tabMark.says || baseTitle, running, status?.pending_approvals ?? [], tabMark.doneUnseen || !!tabMark.says);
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
    let page = pageOf(location.hash);
    const onHash = (): void => {
      if (pageOf(location.hash) !== page) {
        page = pageOf(location.hash);
        document.getElementById("main")?.scrollTo(0, 0); // it is one scrolling area for every screen: the next one opened as far down as the last was read
      }
      area = areaOf(location.hash);
      gallery = inGallery();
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
    const stopWatching = watchTyping();
    const onTheme = (event: Event): void => void (theme = (event as CustomEvent<Theme>).detail); // chosen in Settings > Display
    addEventListener("lutin-theme", onTheme);
    readHealth();
    const lively = seenInterval(() => readHealth(), 15000);
    const running = setInterval(() => void refreshStatus(), 5000); // what runs: the tab, the marks of the conversations (the same reading every screen uses)
    const onVisible = (): void => {
      if (!document.hidden) {
        tabMark.doneUnseen = false;
        tabMark.says = "";
      }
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
    const timer = seenInterval(() => void refreshNode(), 15000);
    api<{ needed: boolean; adopt: string }>("GET", "/setup").then(async (answer) => {
      // models were there before Lutin: one of them answers, before the first screen says that the default one is missing
      if (answer.adopt) await api("POST", "/setup/adopt", {}).then(() => refreshStatus(), () => undefined);
      setupNeeded = answer.needed;
    }, () => (setupNeeded = false)); // a server that does not answer must not trap the person in a guide
    return () => {
      stopWatching();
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

<!-- What is being downloaded or installed is said at the very top, above everything, from the first screen on: the installation guide too. -->
<div class="window">
<ActivityBar />
{#if setupNeeded === null}
  <p class="loading" role="status">{t("setup.engine_looking")}</p>
{:else if setupNeeded}
  {#await loadSetup() then screen}<screen.default {status} onfinished={() => ((setupNeeded = false), void refreshStatus())} />{:catch}<ReloadNotice message={t("page.not_loaded")} />{/await}
{:else}
<a class="skip" href="#main">{t("a11y.skip")}</a>
<Palette />
<div class="shell">
  <Rail {area} {lastChat} {mood} version={status?.version ?? ""} {nodeWaiting} {healthLevel} />
  <TopBar {status} {theme} {nodeWaiting} onproblem={(message) => (problem = message)} ontheme={changeTheme} />
  <main id="main" tabindex="-1">
    {#if stalePage.refused}<ReloadNotice message={t("page.stale")} />{:else if problem}<p class="banner" role="alert">{problem}</p>{/if}
    <LutinBanners {status} onchanged={refreshStatus} />
    <DataMigrationBanner {status} />
    {#if showsShellNote(status, area)}
      <!-- a device paired without the write right (SECURITY-017): said once, up front, on every screen; the Chat says it where its composer would be -->
      <p class="read-only-note" role="note">{t("readonly.note")}</p>
    {/if}
    {#if gallery}
      {#await import("./screens/Gallery.svelte") then screen}<screen.default />{:catch}<ReloadNotice message={t("page.not_loaded")} />{/await}
    {:else if area === "chat"}
      <Chat {status} onchanged={refreshStatus} />
    {:else if area === "models"}
      {#await SCREENS.models() then screen}<screen.default {status} onchanged={refreshStatus} />{:catch}<ReloadNotice message={t("page.not_loaded")} />{/await}
    {:else if area === "machines"}
      {#await SCREENS.machines() then screen}<screen.default onchanged={refreshStatus} />{:catch}<ReloadNotice message={t("page.not_loaded")} />{/await}
    {:else}
      {#await SCREENS[area]() then screen}<screen.default />{:catch}<ReloadNotice message={t("page.not_loaded")} />{/await}
    {/if}
  </main>
</div>
{/if}
</div>

<style>
  .window {
    display: flex;
    flex-direction: column;
    height: 100%;
  }

  .window > :global(:not(.activity, .cut, .skip)) {
    flex: 1 1 auto;
    min-height: 0;
  }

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
    grid-template-rows: auto minmax(0, 1fr); /* the bar, then the rest of the window: a long screen scrolls inside <main>, never the whole page under the navigation */
    height: 100%;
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

  /* Narrow screens (a phone held upright, down to 360 px): the navigation becomes a bar at the bottom. */
  @media (max-width: 720px) {
    .shell {
      grid-template-columns: minmax(0, 1fr);
      grid-template-rows: auto minmax(0, 1fr) auto;
    }
  }
</style>
