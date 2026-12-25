"""The console of Lutin: what `lutin` shows in a terminal, a conversation with the same tools, approvals and history as the page.

`screen` draws (colours, width of characters, a zone at the bottom that is redrawn), `markdown` formats the answers line by
line as they arrive, `keys` reads the keyboard on Linux, macOS and Windows, `editor` is the message box, its menu of commands
and the lists chosen with the arrows, `host` runs the server behind the screen, `app` puts it all together. Only the standard
library (ADR 0053). Without a real terminal (a pipe, a service, a file) nothing of this is used: `terminal_chat` answers.
"""
