<script lang="ts">
  // The navigation (ADR 0052): four areas, « More » and Settings; the living logo at the top. « More » shows the other areas: in the rail, where it is
  // remembered; on a phone, whose bar is at the bottom, in a sheet above it. The addresses are links: a middle click, a bookmark and the back button work.
  import { AREAS, type Area, type AreaId } from "../lib/areas";
  import { t, type MessageKey } from "../lib/messages";
  import Icon from "./Icon.svelte";
  import LutinFace, { type Mood } from "./LutinFace.svelte";

  let { area, lastChat, mood, version, nodeWaiting, healthLevel }: {
    area: AreaId;
    /** The conversation the chat comes back to after a visit elsewhere. */
    lastChat: string | null;
    mood: Mood;
    version: string;
    /** What another machine asks this one: a count on Machines, where it is answered. */
    nodeWaiting: number;
    healthLevel: "ok" | "warning" | "critical" | "";
  } = $props();

  const UNFOLDED = "lutin-rail-unfolded";
  const narrow = matchMedia("(max-width: 720px)");
  let phone = $state(narrow.matches);
  let more = $state(false); // the sheet of a phone
  let unfolded = $state(localStorage.getItem(UNFOLDED) === "1"); // the rail of a computer
  let moreButton = $state<HTMLButtonElement | null>(null);
  const FIRST = AREAS.filter((entry) => entry.primary);
  const OTHERS = AREAS.filter((entry) => !entry.primary && entry.id !== "settings");
  const GROUPS = ["work", "alone", "machine"] as const;
  const open = $derived(phone ? more : unfolded);
  const hiddenHere = $derived(!AREAS.find((entry) => entry.id === area)?.primary); // on a phone: the area shown is behind « More »
  const names = $derived(OTHERS.map((entry) => t(("nav." + entry.id) as MessageKey)).join(", "));

  $effect(() => {
    const changed = (): void => void (phone = narrow.matches);
    narrow.addEventListener("change", changed);
    return () => narrow.removeEventListener("change", changed);
  });

  function toggle(): void {
    if (phone) {
      more = !more;
      return;
    }
    unfolded = !unfolded;
    localStorage.setItem(UNFOLDED, unfolded ? "1" : "0");
  }

  $effect(() => {
    void area; // an area was chosen: the sheet of a phone has done its work
    more = false;
  });

  function onKey(event: KeyboardEvent): void {
    if (event.key !== "Escape" || !more) return;
    more = false;
    moreButton?.focus();
  }
</script>

{#snippet link(entry: Area)}
  <a href={"#/" + entry.id + (entry.id === "chat" && lastChat ? "/" + lastChat : "")} aria-current={area === entry.id ? "page" : undefined} title={t(("nav.hint." + entry.id) as MessageKey)}>
    <Icon name={entry.icon} /><span class="name" class:long={entry.id === "chat"}>{t(("nav." + entry.id) as MessageKey)}</span>{#if entry.id === "chat"}<span class="name short">{t("nav.chat_short")}</span>{/if}
    {#if entry.id === "machines"}{@render signs()}{/if}
  </a>
{/snippet}

{#snippet signs()}
    {#if nodeWaiting > 0}<span class="count" aria-hidden="true">{nodeWaiting}</span><span class="visually-hidden">{t("nav.waiting", nodeWaiting)}</span>{/if}
    <!-- The health light: the machine needs attention (memory, disk, graphics card), the details in Machines › State and health. -->
    {#if (healthLevel === "warning" || healthLevel === "critical")}<span class={"health-dot " + healthLevel} title={t(("nav.health_" + healthLevel) as MessageKey)} aria-hidden="true"></span><span class="visually-hidden">{t(("nav.health_" + healthLevel) as MessageKey)}</span>{/if}
{/snippet}

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<nav class="rail" class:more class:unfolded aria-label={t("nav.label")} onkeydown={onKey}>
  <p class="brand"><LutinFace {mood} size={40} tile label="Lutin" /></p>
  <ul>
    {#each FIRST as entry (entry.id)}<li data-area={entry.id}>{@render link(entry)}</li>{/each}
    {#each GROUPS as group (group)}
      <li class="line" aria-hidden="true"></li>
      {#each OTHERS.filter((entry) => entry.group === group) as entry (entry.id)}
        <li data-area={entry.id} class="secondary" class:shown={entry.id === area}>{@render link(entry)}</li>
      {/each}
    {/each}
    <li class="more-line">
      <button type="button" class="more-button" class:here={phone && hiddenHere} bind:this={moreButton} aria-expanded={open} aria-controls={phone && more ? "more-areas" : undefined} title={open ? undefined : names} onclick={toggle}>
        <Icon name={open ? (phone ? "close" : "chevron_up") : "more"} /><span class="name">{t(open && !phone ? "nav.less" : "nav.more")}</span>
        <!-- folded, only what asks for an answer or stops the work: a warning waits in Machines -->
        {#if !open && area !== "machines" && (nodeWaiting > 0 || healthLevel === "critical")}{@render signs()}{/if}
      </button>
    </li>
    <li data-area="settings" class="foot">{@render link(AREAS.find((entry) => entry.id === "settings")!)}</li>
  </ul>
  {#if more}
    <ul class="sheet" id="more-areas">
      {#each AREAS.filter((entry) => !entry.primary) as entry (entry.id)}<li>{@render link(entry)}</li>{/each}
    </ul>
  {/if}
  {#if version}<p class="version" title={"Lutin " + version}><span class="visually-hidden">Lutin </span>{version}</p>{/if}
</nav>

<style>
  .rail {
    grid-row: 1 / 3;
    z-index: 5;
    position: relative; /* the hidden texts are placed by the area that scrolls them */
    display: flex;
    flex-direction: column;
    align-items: stretch;
    gap: var(--space-2);
    min-height: 0;
    padding: var(--space-2) var(--space-1) var(--space-1);
    overflow-y: auto; /* a low window: every area stays reachable */
    scrollbar-width: thin;
    border-right: 1px solid var(--color-border);
    background: var(--color-surface);
  }

  .brand {
    display: flex;
    flex: none;
    justify-content: center;
    padding: var(--space-1) 0;
  }

  ul {
    display: flex;
    flex: 1;
    flex-direction: column;
    gap: 2px;
    margin: 0;
    padding: 0;
    list-style: none;
  }

  .line {
    width: 2.25rem;
    height: 1px;
    margin: var(--space-1) auto;
    background: var(--color-border);
  }

  .foot {
    margin-top: auto;
  }

  /* folded: the four areas of every day, and the one shown when it is another */
  .rail:not(.unfolded) .line,
  .rail:not(.unfolded) .secondary:not(.shown) {
    display: none;
  }

  .unfolded .secondary,
  .unfolded .line {
    animation: area-in var(--motion-base) var(--ease-standard) both;
  }

  a,
  .more-button {
    position: relative;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 3px;
    min-height: 3.25rem;
    padding: var(--space-1) 2px;
    border: 0;
    border-radius: var(--radius-md);
    background: transparent;
    color: var(--color-text-muted);
    font-size: var(--text-2xs);
    font-weight: 500;
    line-height: var(--line-tight);
    text-decoration: none;
    cursor: pointer;
  }

  .name {
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .short {
    display: none; /* the bar of a phone has no room for the whole word */
  }

  /* only where a pointer hovers: on a touch screen the last link touched kept this colour, one label darker than the others (QA V13) */
  @media (hover: hover) {
    a:hover,
    .more-button:hover {
      background: var(--color-surface-raised);
      color: var(--color-text);
    }
  }

  a[aria-current="page"],
  .more-button.here {
    background: var(--color-surface-raised);
    color: var(--color-text);
  }

  a[aria-current="page"] :global(.icon) {
    color: var(--color-accent-text);
  }

  /* The mark of the area shown: a bar at the edge, with the raised background and the colour of the icon. */
  a[aria-current="page"]::before {
    content: "";
    position: absolute;
    top: var(--space-2);
    bottom: var(--space-2);
    left: calc(-1 * var(--space-1));
    width: 3px;
    border-radius: 0 var(--radius-pill) var(--radius-pill) 0;
    background: var(--color-accent);
  }

  .count {
    position: absolute;
    top: 2px;
    right: var(--space-2);
    min-width: 1.15rem;
    padding: 0 var(--space-1);
    border-radius: var(--radius-pill);
    background: var(--color-waiting);
    color: var(--color-bg);
    font-weight: 700;
    text-align: center;
  }

  .health-dot {
    position: absolute;
    top: 6px;
    left: calc(50% + 10px);
    width: 0.6rem;
    height: 0.6rem;
    border-radius: 50%;
    background: var(--color-warning-soft);
    box-shadow: inset 0 0 0 2px var(--color-danger); /* a ring: attention; a full dot: critical (the title says which, the colour is not alone) */
  }

  .health-dot.critical {
    background: var(--color-danger);
  }

  .more-button {
    width: 100%;
    font-family: inherit;
  }

  .sheet {
    display: none;
  }

  .version {
    flex: none;
    overflow: hidden;
    color: var(--color-text-muted);
    font-size: var(--text-2xs);
    text-align: center;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  /* A window without much height: the icons closer, the names kept. */
  @media (max-height: 820px) and (min-width: 721px) {
    a,
    .more-button {
      min-height: var(--target);
      gap: 1px;
    }

    ul {
      gap: 0;
    }

    .line {
      margin: 1px auto;
    }
  }

  @media (max-height: 660px) and (min-width: 721px) {
    .brand {
      padding: 0;
    }

    .version {
      display: none;
    }
  }

  @media (max-width: 720px) {
    .rail {
      grid-row: 3;
      flex-direction: row;
      gap: 0;
      padding: var(--space-1) var(--space-1) max(var(--space-1), env(safe-area-inset-bottom));
      overflow: visible;
      border-top: 1px solid var(--color-border);
      border-right: 0;
    }

    .brand,
    .rail .line,
    .version,
    .long {
      display: none;
    }

    .short {
      display: inline;
    }

    ul {
      flex-direction: row;
    }

    li {
      flex: 1;
      min-width: 0;
    }

    .foot,
    .rail .secondary,
    .rail .secondary.shown {
      display: none;
    }

    a[aria-current="page"]::before {
      top: calc(-1 * var(--space-1));
      right: 25%;
      bottom: auto;
      left: 25%;
      width: auto;
      height: 3px;
      border-radius: 0 0 var(--radius-pill) var(--radius-pill);
    }

    /* « More »: the other areas in a sheet above the bar, within reach of a thumb. */
    .sheet {
      position: absolute;
      right: 0;
      bottom: 100%;
      left: 0;
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: var(--space-1);
      padding: var(--space-3);
      border-top: 1px solid var(--color-border);
      border-radius: var(--radius-lg) var(--radius-lg) 0 0;
      background: var(--color-surface);
      box-shadow: var(--shadow-3);
      animation: sheet-in var(--motion-base) var(--ease-standard) both;
    }

    .sheet a[aria-current="page"]::before {
      display: none;
    }
  }

  @keyframes area-in {
    from {
      opacity: 0;
      transform: translateY(calc(-1 * var(--motion-rise)));
    }
  }

  @keyframes sheet-in {
    from {
      opacity: 0;
      transform: translateY(var(--motion-rise));
    }
  }
</style>
