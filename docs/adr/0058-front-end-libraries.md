# ADR 0058: front-end libraries for a modern interface

Status: **accepted** on 2026-12-22: the maintainer chose a broad modernisation of the interface's libraries
([ROADMAP_V3.md](../v3/ROADMAP_V3.md) §2.2 #4), within ADR 0053.

## Context

The 2.2 interface (Svelte 5, TypeScript, Vite) has hand-made Markdown, code colouring, formulas and 21 icons, and draws
the project map in SVG (1,000 conversations: ~0.4 s first display and 24 fps; 5,000: ~3 s and 4–5 fps —
[AUDIT_V2.md](../v3/AUDIT_V2.md) §5). The visual is the central element of 3.0.

## Decision

| Need | Library | Backing | Licence | Loaded |
|---|---|---|---|---|
| Project map | **cosmos.gl** or **Sigma.js** + graphology, after the prototype on the same data | OpenJS incubation / Sigma team | MIT | on demand |
| Animation orchestration | **Motion** | independent, sponsored | MIT | core |
| Icons | **Lucide** (plus Lutin's own in the same style) | community org | ISC | core, tree-shaken |
| Long lists and chats | **TanStack Virtual** | TanStack | MIT | core |
| Markdown | **micromark** + GFM extensions, output sanitised | unified collective | MIT | core |
| Code colouring | **Shiki** | Shiki org | MIT | on demand |
| Formulas | **KaTeX** | Khan Academy | MIT | on demand |
| Accessible primitives | **bits-ui** | Svelte community (Huntabyte) | MIT | core |
| Code editor (later) | CodeMirror 6 | Marijn Haverbeke, exception noted | MIT | on demand |
| Diagrams | Mermaid, in a sandboxed frame | Mermaid org | MIT | on demand |

Fonts Inter and Geist (OFL), self-hosted. Avoided: GSAP (proprietary licence), Rive, Workbox, paneforge, Monaco, Prism.

## Consequences

- The CSP stays `script-src 'self'`: every library is bundled, never loaded from a CDN; a Worker for the map layout is
  served by Lutin as a file, not a `blob:` URL.
- The existing renderer tests become the acceptance corpus for micromark, Shiki and KaTeX: same output or a reviewed
  difference.
- Bundle budgets are checked in CI (first screen under 250 KB of JavaScript after compression; heavy libraries lazy).

## Way back

Each library is wrapped in one component or module; the hand-made renderers stay in history and can be restored.

## Update of 2026-12-23: what the first screens settled

- **Motion waits for a need it alone answers.** Motion 15 depends on framer-motion, whose peers are React packages. The
  shell uses Svelte's transitions and CSS; the Web Animations API comes next. Motion is added the day a real screen
  needs what these cannot do, in its own commit.
- **Fonts**: Inter for the text and Geist Mono for code, both under the OFL, served by Lutin.
- **bits-ui** is used for the menus and the approval queue, wrapped in `Menu.svelte` and `ApprovalTray.svelte`.
- **Texts are loaded for one language only**, which took the JavaScript of the first screen from 250.7 KB to about
  199 KB after compression, for a budget of 250 KB.
