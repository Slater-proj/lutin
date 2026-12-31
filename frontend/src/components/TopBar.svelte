<script lang="ts">
  // The bar at the top of every screen (Atelier, 3.0): the project one works in, the trust strip (what computes the answers, whether Lutin is cut off from
  // the Internet, what waits for the person), the command bar and the theme.
  import { onMount } from "svelte";
  import { api } from "../lib/api";
  import { t, type MessageKey } from "../lib/messages";
  import { onlineNow } from "../lib/online_now.svelte";
  import type { Theme } from "../lib/theme";
  import type { Projects, Status } from "../lib/types";
  import ApprovalTray from "./ApprovalTray.svelte";
  import Icon, { type IconName } from "./Icon.svelte";
  import Menu, { type MenuLine } from "./Menu.svelte";

  let { status, theme, nodeWaiting, onproblem, ontheme }: {
    status: Status | null;
    theme: Theme;
    nodeWaiting: number;
    onproblem: (message: string) => void;
    ontheme: (event: MouseEvent) => void;
  } = $props();

  let data = $state<Projects | null>(null);
  const name = $derived.by(() => (data === null ? "…" : (current?.name ?? t("top.none"))));
  const current = $derived(data?.projects.find((project) => project.id === data?.current) ?? null);

  async function read(): Promise<void> {
    data = await api<Projects>("GET", "/projects").catch(() => data); // a server restarting: the name shown stays
  }

  async function choose(id: string): Promise<void> {
    try {
      data = await api<Projects>("POST", `/projects/${encodeURIComponent(id)}/select`, {});
      onproblem("");
      dispatchEvent(new Event("lutin-projects")); // the screens that show the projects read them again
      dispatchEvent(new Event("lutin-status"));
    } catch (cause) {
      onproblem(cause instanceof Error && cause.message ? cause.message : t("error.unreachable"));
    }
  }

  const lines = $derived<MenuLine[]>([
    ...(data?.projects.length ? [{ heading: t("top.switch") }] : []),
    ...(data?.projects ?? []).map((project): MenuLine => ({
      label: project.name,
      icon: "projects",
      hint: project.usable ? project.path : (project.problem ?? project.path),
      checked: project.id === data?.current,
      disabled: !project.usable,
      onselect: () => void (project.id === data?.current || choose(project.id)),
    })),
    ...(data?.projects.length ? [{ separator: true } as MenuLine] : []),
    ...(current ? [{ label: t("top.map"), icon: "map", href: "#/map/" + encodeURIComponent(current.id) } as MenuLine] : []),
    { label: t("top.memory"), icon: "memory", href: "#/memory" },
    { label: t("top.manage"), icon: "settings", href: "#/projects" },
  ]);

  onMount(() => {
    const onChosen = (): void => void read(); // chosen on the Projects screen or from the command bar
    addEventListener("lutin-project-chosen", onChosen);
    void read();
    return () => removeEventListener("lutin-project-chosen", onChosen);
  });

  // where the answers come from, when it is neither this machine nor one paired with it: the online model of the conversation, else the engine in use
  const away = $derived(onlineNow.name ? "internet" : status?.engine.place === "local_network" || status?.engine.place === "internet" ? status.engine.place : null);
</script>

<div class="top" role="region" aria-label={t("top.label")}>
  <Menu {lines} label={t("top.project", name)} title={t("top.project_hint")} triggerClass="project-button" onopen={() => void read()}>
    {#snippet trigger()}
      <span class="dot" aria-hidden="true"></span><span class="project-name">{name}</span><Icon name="chevron" size={16} />
    {/snippet}
  </Menu>

  <div class="trust" role="group" aria-label={t("trust.label")}>
    {#if away}
      <a class={"segment away " + away} href="#/journal/permissions" title={t("trust.away_hint", onlineNow.name || (status?.engine.name ?? ""))}><i aria-hidden="true"></i><span>{t(`trust.${away}`)}</span></a>
    {:else}
      <a class="segment local" href="#/journal/sends" title={t("trust.local_hint")}><i aria-hidden="true"></i><span>{t("trust.local")}</span></a>
    {/if}
    {#if status?.offline}<a class="segment offline-mark" href="#/settings/safety" title={t("offline.mark_title")}><i aria-hidden="true"></i><span>{t("offline.mark")}</span></a>{/if}
    <ApprovalTray {status} {nodeWaiting} triggerClass="segment waiting">
      {#snippet trigger(count)}
        <span class="waiting-inner" class:on={count > 0}><i aria-hidden="true"></i><span class="long">{t(count > 0 ? "trust.waiting" : "trust.waiting_none")}</span><Icon name="waiting" size={16} />{#if count > 0}{" "}<b>{count}</b>{/if}</span>
      {/snippet}
    </ApprovalTray>
  </div>

  <button type="button" class="command" onclick={() => dispatchEvent(new Event("lutin-open-palette"))} title={t("top.command_label")} aria-keyshortcuts="Control+K Meta+K">
    <Icon name="search" size={16} /><span class="words">{t("top.command")}</span><kbd>Ctrl K</kbd>
  </button>
  <button type="button" class="theme" onclick={ontheme} title={t(("theme." + theme) as MessageKey)}><Icon name={theme as IconName} size={18} /><span class="visually-hidden">{t(("theme." + theme) as MessageKey)}</span></button>
</div>

<style>
  .top {
    position: relative; /* the words kept for a screen reader stay inside it */
    display: flex;
    align-items: center;
    gap: var(--space-3);
    min-width: 0;
    min-height: 3.5rem;
    padding: 0 var(--space-3);
    border-bottom: 1px solid var(--color-border);
    background: var(--color-bg);
  }

  .top :global(.project-button) {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    min-width: 0;
    min-height: var(--target);
    padding: 0 var(--space-3);
    border: 0;
    border-radius: var(--radius-md);
    background: transparent;
    font-weight: var(--weight-strong);
    cursor: pointer;
  }

  .top :global(.project-button:hover),
  .top :global(.project-button[data-state="open"]) {
    background: var(--color-surface-raised);
  }

  .dot {
    flex: none;
    width: 10px;
    height: 10px;
    border-radius: 3px;
    background: linear-gradient(135deg, var(--color-conversation), var(--color-file));
  }

  .project-name {
    max-width: 14rem;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .trust {
    display: flex;
    flex: none;
    gap: 3px;
    margin: 0 auto;
    padding: 2px;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-pill);
    background: var(--color-surface);
  }

  .trust :global(.segment) {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    min-height: 2.25rem;
    padding: 0 var(--space-3);
    border: 0;
    border-radius: var(--radius-pill);
    background: transparent;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    text-decoration: none;
    cursor: pointer;
  }

  .trust :global(.segment:hover) {
    color: var(--color-text);
  }

  .trust i {
    flex: none;
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: var(--color-border-strong);
  }

  .local {
    background: var(--color-surface-raised);
    color: var(--color-text) !important;
  }

  .local i {
    background: var(--color-accent);
  }

  .away {
    background: var(--color-warning-soft);
    color: var(--color-text) !important;
  }

  .away i {
    background: var(--color-warning);
  }

  .away.local_network i {
    background: var(--color-file);
  }

  .offline-mark {
    background: var(--color-warning-soft);
    color: var(--color-text) !important;
  }

  .offline-mark i {
    background: var(--color-warning);
  }

  .waiting-inner {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
  }

  .waiting-inner :global(.icon) {
    display: none;
  }

  .waiting-inner.on {
    color: var(--color-waiting);
    font-weight: var(--weight-strong);
  }

  .waiting-inner.on i {
    background: var(--color-waiting);
  }

  .waiting-inner b {
    min-width: 1.25rem;
    padding: 0 var(--space-1);
    border-radius: var(--radius-pill);
    background: var(--color-waiting);
    color: var(--color-bg);
    font-size: var(--text-xs);
    text-align: center;
  }

  .command,
  .theme {
    display: flex;
    flex: none;
    align-items: center;
    gap: var(--space-2);
    min-height: 2.5rem;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-surface);
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    cursor: pointer;
  }

  .command {
    min-width: 14rem;
    padding: 0 var(--space-2) 0 var(--space-3);
  }

  .command .words {
    flex: 1;
    text-align: left;
  }

  .theme {
    justify-content: center;
    width: 2.5rem;
  }

  .command:hover,
  .theme:hover {
    background: var(--color-surface-raised);
    color: var(--color-text);
  }

  kbd {
    padding: 0 var(--space-1);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-sm);
    font-family: var(--font-mono);
    font-size: var(--text-2xs);
  }

  @media (max-width: 1000px) {
    .command {
      min-width: var(--target);
      justify-content: center;
      padding: 0;
    }

    .command kbd {
      display: none;
    }

    /* no room for the words: still said to a screen reader */
    .command .words {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
      white-space: nowrap;
    }
  }

  /* A phone: the project, what waits, the command bar. What computes is said by Settings; the theme is in Settings › Display and in the command bar. */
  @media (max-width: 720px) {
    .top {
      gap: var(--space-2);
      padding: 0 var(--space-2);
    }

    .top :global(.project-button) {
      flex: 0 1 auto;
      padding: 0 var(--space-2);
    }

    .local,
    .waiting-inner i,
    .theme {
      display: none !important;
    }

    .trust {
      margin: 0 0 0 auto;
    }

    .trust :global(.segment) {
      min-width: var(--target);
      min-height: 2.5rem;
      justify-content: center;
    }

    .waiting-inner .long {
      position: absolute;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip-path: inset(50%);
      white-space: nowrap;
    }

    .waiting-inner :global(.icon) {
      display: inline-flex;
    }

    .command {
      min-height: var(--target);
    }
  }
</style>
