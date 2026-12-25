# ADR 0062: a creation area beside the chat

Status: **accepted** on 2026-12-25 (3.0). The maintainer put the creation area among the three priorities taken from the study of the other
tools, with deep research and the look. The choices below are this ADR's.

## Context

A letter, a small page, a diagram or a script given in the thread is read once, then lost in the scroll. To change one sentence, the whole
text is written again, slowly on a modest machine, and the earlier text is gone. ChatGPT (Canvas), Claude (Artifacts), LibreChat and Open
WebUI open such a text beside the chat. None of them runs the page on a machine that must stay closed to the network, and few let a small
local model change one passage only.

## Decision

- **A creation** is a text with a kind (`document`, `page`, `diagram`, `code`), a title and **versions**. It belongs to a conversation and goes
  with it. `lutin.creations` keeps it in the database of the conversations, in two tables created on first use: 2.2 ignores them. The
  creations of a temporary chat stay in memory.
- **The model has one tool, `creation`**: create, replace an exact extract, or read. No approval is asked, because nothing outside Lutin
  changes; writing a creation into a folder of the person goes through the rights of a configurator. On a very small context window the tool
  is left out.
- **The person** opens one from its card or from a code block, edits the text, sees each version with who wrote it, compares and puts one back.
  A change names the version it starts from: when the model wrote in between, nothing is merged in silence: the
  page says so, the change is saved after the newer version, and both are kept.
- **One passage at a time.** A selected passage goes to the model of this machine with an action (rewrite, shorten, lengthen, correct, explain,
  or a request). It comes back as a difference to keep or to leave. Only the passage is written again, which a small model does well and fast.
- **A page runs in a frame that has nothing**: `sandbox="allow-scripts"` without `allow-same-origin`, a document served with its own
  `Content-Security-Policy` (`default-src 'none'`, inline scripts and styles, `data:` and `blob:` images). It reads neither the address, the
  storage nor the session of Lutin, and sends nothing. A policy of Trusted Types and a few functions taken away close what the
  `Content-Security-Policy` leaves open (nested frames, `<meta>` redirections, WebRTC). One thing stays: when the page tries to go to another
  address, the browser may look its name up and open a connection before it refuses; no content of the page leaves. What it tries to load and the errors it meets are shown, with a button that asks
  the model to correct them.
- **A library** (« Creations » in the rail) lists them all, with search. The backup holds them, and they are put back with their versions.

## What was left out

- **Libraries from a CDN** in the pages: that would open the network from a page the model wrote. A page is whole in itself.
- **A frame on another origin**: a second port for a program that listens on the loopback only is one more thing to open. The opaque origin of
  the sandbox gives the same separation from Lutin's data.
- **Editing by several people at once**, and comments.

## Consequences

- The page gets one more area (twelve) and one more panel, loaded when a creation is first opened.
- Limits: a million characters a version, 50 versions a creation (the oldest goes first), 200 creations a conversation.
- Going back to 2.2 keeps the conversations; the creations are not shown there, and come back with 3.0.

Proof: `tests/test_creations.py`, `tests/test_web_app_creations.py`, `frontend/src/lib/creations.test.ts`.
