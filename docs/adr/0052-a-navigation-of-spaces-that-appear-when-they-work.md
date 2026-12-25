# ADR 0052: a navigation of spaces that appear when they work

Status: **accepted** with the Atelier concept on 2026-12-23, and partly built the same day (see the last section).

## Context

The 3.0 mission lists thirteen spaces (Dashboard, Assistant, Projects, Memory, Agents, Automations, Computer,
Development, Studio, Models, Server and network, Extensions, Settings) and asks that a space appear only when it has a
real function (no empty screen). D-7 keeps a page installable as an application (PWA); D-18 asks for clickable mock-ups
validated before the code.

2.2's interface (`docs/v3/AUDIT_V2.md` §E1) has a hand-written hash router with a fixed list of five areas in
`App.svelte` (chat, agents, projects, models, settings), sub-menus in `lib/menu_groups.ts`, no dashboard, memory under
Settings, automations and extensions under Agents, no panels, a manifest but no service worker, and about 199 browser
tests that fix its behaviour.

## Decision

- **An area registry** replaces the fixed list: each area declares its id, route, icon, label key, the condition for it
  to appear (a function that reads what the server says is available) and its screens. The rail, the bottom bar of
  small screens and the palette read the registry.
- **3.0 areas**: Dashboard, Assistant, Projects, Memory, Agents, Models, Settings; Automations, Extensions and "Server and
  network" when their screens are gathered from where they sit today. Computer, Development and Studio are not
  registered until 3.1 to 3.3 give them a function.
- **Routes keep working**: every 2.2 hash route redirects to its new place, so links, tests and habits survive.
- **Screens migrate one by one**, each with its browser tests rewritten in the same change, never removed or loosened;
  axe-core on every screen in both themes.
- **PWA**: a service worker caching the built interface only (never an API answer), registered from Lutin's origin (the
  CSP gains `worker-src 'self'`); a bilingual manifest whose colours come from the tokens.
- **Layout**: panels with splitters; the layout is stored by the server, per device, so it follows the person.

## Consequences

- The mock-ups of phase 1 are drawn against this registry, so what the maintainer validates is what the code can do.
- A space that loses its function (an optional module removed) disappears instead of showing an empty screen.

## Alternatives rejected

- **All thirteen spaces from the start**: screens without function, which the mission forbids.
- **A routing library**: a runtime dependency for what the 2.2 router already does.

## Way back

The registry with the five 2.2 areas reproduces 2.2's navigation; the redirects keep old links.

## Update of 2026-12-23

The maintainer chose the **Atelier** concept as the shell ([ROADMAP_V3.md](../v3/ROADMAP_V3.md) §2.3): the project canvas
is the main view, the chat docks beside it, the timeline is a lens, and every area of the registry above opens inside that
shell. The area registry of this ADR stays the way areas are declared.

### What is built

- The registry is `frontend/src/lib/areas.ts`: chat, map, projects, memory, agents, automations, models, machines,
  extensions, settings, then the log. "Assistant" keeps its 2.2 name, Chat. "Server and network" is Machines for now; the access
  settings stay in Settings. The Dashboard is not registered: the welcome of the chat and the approval queue do what
  it would do today, and an area without a function of its own must not appear.
- On a phone, four areas stay in the bottom bar (chat, map, projects, agents) and the others are under "More".
- Every 2.2 address is rewritten in place to the new one, so the history of the browser is not polluted.
- The service worker (`src/lutin/standalone_pages.py`) does less than planned, on purpose: it caches nothing. The files
  of the build are already kept for good by the browser (`ASSET_CACHE`), and the page carries a token, so it must never
  be stored. What an installed application lacked is a page of its own while Lutin is stopped: that is what it holds,
  and that page opens Lutin again, where the person was, as soon as the server answers.
- The manifest is written in the language of Lutin, with its colours from the tokens and three shortcuts.
- The Log came after (2026-12-23), an eleventh area. The width of each panel is kept by the server, for each device.
- The creations came on 2026-12-25 (ADR 0062), a twelfth area between the projects and the memory.
- Four areas are always shown since 2026-12-25 (chat, projects, creations, models), with the settings. The seven others unfold under "More", on a
  computer as on a phone; the rail remembers it, and "More" carries the signs of what waits behind it. Twelve icons at once were too many for who opens Lutin for the
  first time; nothing was removed, no address changed.
- Not built: the condition that hides an area; none needs it today.
