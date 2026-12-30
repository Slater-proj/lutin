**English** · [Français](PRIVACY.fr.md)

# Privacy

**Lutin sends nothing about you anywhere.** No account, no telemetry, no statistics. Your conversations, memory and files stay on your machine; the program that receives your messages is the engine on your machine (or in your container), unless **you** choose an engine elsewhere and allow it for a project.

The network contacts Lutin can make, and when:

| Contact | When | What is sent | Turn it off |
|---|---|---|---|
| An engine on another machine of your network, or of an online provider, that **you** set up | only for the projects where you allowed « Local network » or « Internet » (both are off) | your request and what Lutin reads to answer it (files, memory, pages), the secrets that are recognised masked first | leave the two switches off, or strict offline mode |
| A coding program of another maker (Aider, Claude Code, Codex) that **you** installed and gave to an agent of a team | only when that agent works, in a project that allows its provider | the agent's copy of the project, read and sent by the program itself: **Lutin masks nothing in it**. The files that usually hold keys (`.env`, `.pem`…) are taken out first. Aider with a model of this PC sends nothing | give no agent such a program (none has one by default), or strict offline mode |
| `api.github.com` (latest release of Lutin) | at start, then once a day at most | an anonymous request (your IP address and Lutin's user agent, as for any web request) | setting « check for updates » (`verifier_maj`), or strict offline mode |
| `raw.githubusercontent.com` (model catalogue) | at start, once a day at most, and when you click « Look for better models » | an anonymous request | same |
| `registry.ollama.ai` (model fingerprints) | with the model update check | an anonymous request naming the models you have installed | same |
| `ollama.com` (model download) | only when **you** install a model (done by Ollama) | what Ollama sends | strict offline mode refuses it |
| `ollama.com`, `huggingface.co`, `civitai.com` (models for ComfyUI) | when **you** search for a model, look at its precisions or download it | the words typed, the name of the model; your Hugging Face or Civitai key if you gave one, to that site only | strict offline mode refuses it |
| `github.com`, `nodejs.org`, `pypi.org` | when **you** install or update an engine, an extension or a program a connector needs | an anonymous request | strict offline mode refuses it |
| `openrouter.ai` (prices of the models) | only when an online provider is set up | an anonymous request | strict offline mode |
| Public libraries of web pages: `cdn.jsdelivr.net`, `unpkg.com`, `cdnjs.cloudflare.com`, `ajax.googleapis.com`, `code.jquery.com`, `esm.sh`, `fonts.googleapis.com`, `fonts.gstatic.com` | when Lutin tries a page it wrote, and that page loads one of them; the browser that opens it reaches no other address | the address of the library | untick « Preview a page » in the tools, or strict offline mode |
| Your SearXNG (if you set one up; it queries other engines for you), Brave Search, Tavily, Exa, Perplexity (only if you gave a key), DuckDuckGo, Bing, and the web pages you ask for (see [WEB_SEARCH.md](WEB_SEARCH.md)) | only if the « Web » box is ticked, when the model searches or reads a page | the search words, or the page address | untick « Web », or strict offline mode |
| Telegram, your mail server, X (only if **you** enable the matching addon) | while the addon is on | what the addon sends: the replies written for the messages you receive or the posts you approve, and the credentials needed to sign in (stored apart, never logged) | leave the addon off (they all are by default), or strict offline mode |
| GitHub and PyPI | only while running the install scripts or `lutin update` | an anonymous request | do not run them |
| `api.github.com` and `raw.githubusercontent.com` (third-party skills) | only when **you** search, open or install a skill in the store | the repository and folder you look at; your GitHub token, if you gave one, goes to `api.github.com` only | strict offline mode refuses it |
| `skills.sh` (directory of skills) | only when **you** search the directory in the store (the choice is shown before you search) | the words you typed, as an anonymous request; never your GitHub token, and nothing about your files or conversations | choose « My sources » instead of the directory, or strict offline mode |
| Your OpenTelemetry collector (OTLP/HTTP), only if **you** turn the trace export on and type its address | at the end of each turn, or when you ask for an export | the turn's spans: identifiers, times, outcome, failure category, stage and tool names, counts; the text of messages only if you also turn on `otlp_content` and the trace level kept it | off by default; refused in strict offline mode; an address that is not this machine is refused unless you allow a remote one (settings `otlp_export`, `otlp_endpoint`, `otlp_allow_remote`, `otlp_content`) |

**Web searches are cleaned before they leave.** For every outside search service (Brave, Tavily, Exa, Perplexity, DuckDuckGo, Bing) Lutin first removes from the query what should never leave: e-mail addresses, phone numbers, bank card numbers (checked with the Luhn key), IBANs, keys and tokens, local network addresses, paths that contain a user name. It tells you which categories were removed (never the values), without calling any model, so there is no delay. A SearXNG at your place receives the query as typed. The last 300 searches are kept (`sorties.jsonl`).

**An online model is your choice.** Without a key of yours, Lutin reaches no provider. The setting *Only this machine* (Models › Online) refuses any send to an online model, even from a project that allows it. With one, the project still keeps its texts here: the first request stops, shows you word for word what would leave and the most it can cost, and waits. You send it once, allow the project, or answer on your machine. E-mail addresses, phone numbers, IBANs, card numbers and the account name in paths leave under a stand-in and are put back in the answer. **Names of people are not recognised**: read the text when it matters. Nothing is sent beyond the month's budget. What a provider does with a request it received is set by its own terms.

**The Log shows what left.** Every request to a model elsewhere, web search, page read, connector call, notification and extension request has a line: when, to whom, how far (paired machine, local network, Internet), why, and what was removed first. For a request to a model, the exact text is one click away, kept 90 days. If the line cannot be written, the request is not sent. An answer that did not come from your machine says so in the conversation. The log stays on your machine; you can export it, delete the texts, or clear it. « Permissions », beside it, holds what each project lets leave.

**Strict offline mode** (`lutin offline on`, the « Offline » box, or `LUTIN_HORS_LIGNE=1`) blocks every contact above; only this machine and Ollama are reached. A test watches the real connections.

What stays on your disk: configuration, conversations with their creations and the passages read for their researches, memory, action log (never the file contents nor the command output), backups of modified files. See [SECURITY.md](SECURITY.md) for who can reach the page.

Third-party components: Ollama and the models have their own privacy and licence terms; Lutin ships no model.
