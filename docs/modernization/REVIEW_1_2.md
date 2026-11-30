# Review of the 1.2 work

1.1 cleaned the code without changing behaviour and listed what it found ([REVIEW_1_1.md](REVIEW_1_1.md)). 1.2 works through that list. Each
behaviour change below comes with a test that fails on the old code; each split was preceded by tests that pin the old behaviour.

## Bugs fixed

| Bug | Fix |
|---|---|
| An answer still empty after the last retry was reported as a finished turn. | It is now a failed step (`agent/model_call`), so the user gets the message and the turn does not claim success. |
| `server.do_POST` read the JSON body of `/api/noeud/*` before authenticating (400 or 413 before 401). | The node routes authenticate first, then read the body. |
| `offline.is_active` keyed its cache on the mtime of the file only. | The cache is keyed on mtime and size. |
| Several user-visible texts were not translated (`web`, `tools/image_tool`, `approvals`, `backup`, engines, Ollama start, agent messages). | They go through `_t`, with their English entries in `langues/messages.en.json`. French users see the same text as before. |
| `HTTPError` bodies were read and never closed (unclosed sockets, `ResourceWarning`). | The response is closed after its body is read. |

## Structure

- `agent/model_call._call_model` and `agent/turn._run_turn` are cut into named steps around a small state object (they were 415 and 282 lines).
- `server.Handler` is the package `server/` (handler, relay, node routes, pages, chat stream, guards, transport) instead of one file.
- `core` is under 1,000 lines: the engine-memory and Ollama-process functions moved to `engine_memory` and `ollama_process`; `core` still
  re-exports their names.
- Import order: `lutin.storage`, `lutin.health`, `lutin.web_search`, `lutin.observatory` and `lutin.notifications` can be imported first.
- Tests no longer depend on their order (`test_engine`), and two stubs that were never undone are real now (`test_ollama_sharing`,
  `test_comfyui`).

## Renames

The French public Python identifiers listed in [REVIEW_1_1.md](REVIEW_1_1.md) are English now, one family per commit, with every keyword
caller, string read by name (`hasattr`, `getattr`, `patch.object`) and test double updated. No alias was kept: the add-ons are the built-in
`lutin.addons_*` modules and nothing loads Python code from a user folder, so no outside code calls the old names.

- The engine protocol (`engines.Engine` and every engine class, the Ollama client, `Routing`): `nom` → name, `statut` → status, `faire` →
  perform, `chat_flux` → chat stream, `demarrer`/`arreter`/`installer` → start/stop/install, `modeles`, `capacites`, `vecteurs`, ...
- `agent.turn(conv, text, emit, settings, stop, replace_from, identity, read_only, images, attachments)`.
- The private methods of `server.Handler` (`_envoyer` → `_send`, `_authentifie` → `_is_authenticated`, `_noeud_*` → `_node_*`, ...) and the
  `helpers` keys of `tests/fixtures/api_contract.json`; the route list is untouched.
- Injection-point parameters (`lanceur`, `delai`, `chemin`, `dossiers`, `maintenant`, `modele`, `essai`, ...).
- `PendingApproval` (`EN_COURS` → `PENDING`, ...) and `Buffer` members.

Stored keys, wire keys, CLI flags and texts did not change (ADR 0001).

Still French: `LlamaCppEngine.dossier`, the Ollama client methods `installes`/`telecharger`/`supprimer`, a few non-engine parameters (`texte`,
`donnees`, `reglages`, `jeton`, ...) and the private `_run_turn(r, pieces)`.

## What 1.2 leaves for later

- Self-test details of `health.run_selftest` and some health measures are still composed of French fragments that the dictionary does not cover.
- Texts the model reads (prompts, tool results meant for the model, the automatic note appended to conversations), logs and stored data stay
  French on purpose and are not wrapped in `_t`.
- Node-to-node error messages (`server/node`, `server/relay`) stay French: the other machine matches some of them by their words.
