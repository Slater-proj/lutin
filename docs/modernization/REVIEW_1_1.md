# Review of the 1.1 clean-up

The 1.1 clean-up changes **the code, not the behaviour**: same routes (inventory and contract test unchanged), same stored data, same
user-visible texts. This page says what was done, how it was checked, and gives an honest opinion of what is still weak.

## What was done

| Area | Result |
|---|---|
| Layout | `ruff format` over the whole tree; a written style, [CODING_STYLE.md](../CODING_STYLE.md); CI lint pinned and stricter (the debt list of the linter is empty). |
| Large modules | `agent`, `api_v1`, `tools`, `cli`, `machines`, `llamacpp_engine`, `addons_comfyui` are packages by responsibility; `core` gave six modules back (`action_log`, `icons`, `serving`, `settings_bounds`, `startup_news`, `ui_translation`) and still re-exports their names (`_m.NAME` keeps working for tests and callers). `api_v1` registers the same 244 routes in the same order. |
| English | Comments, docstrings, local and private names, import aliases of every module, package and test; test files and developer scripts have English names (`tests/run_tests.py`, `tools/next_version.py`, …). |
| Interface | `Chat.svelte` 1,823 → 547 lines, plus 8 components and 9 modules; same markup, classes, ARIA attributes and order of effects. |
| Dead code | Constants and names with no reference removed (`recall.FORMATS_READ_BY_EXTRACTION`, `notifications.RE_TEXT`, `mission.ACTIVE_STATES`, `prompt_layout.PRIVATE`, one write-only local). Eleven names are used only by tests and were kept (list at the end). |

## How it was checked

- Each module was compared with its previous version by syntax tree (docstrings dropped, names masked): only comments, names and the listed
  lint rewrites differ; every string literal (texts, keys, regular expressions) is identical.
- The whole suite (one process per file) ran after each wave on Windows, Python 3.14; the last run is recorded in `CONTINUITY.md`. The
  interface was rebuilt and `npm test`, `svelte-check` and the browser test of the chat screen passed after its split.
- **Not run here**: Linux, Docker, the installers, the Docker/CI workflows. They are checked by CI after the push.

## Rewrites that are not pure renames

Lint rules made the code change form without changing behaviour; the ones worth a second look:

- `raise X from error` / `from None` added where an error is re-raised (only `__cause__` and `__suppress_context__` change).
- `zip(..., strict=False)` everywhere (same behaviour as before: the shortest wins).
- `docker_engines._pids_ollama` and a few loops now use `extend` / comprehensions; results are identical, including the partial results kept
  before an `OSError`.
- `page_preview` builds its list with `[*nav, …]`, which now also accepts a tuple where `nav + […]` raised `TypeError` (a widening, not a
  regression).
- A deliberate `# noqa` stays where the lint rule would change behaviour (for example `core._free_other_engines`: a comprehension would lose
  the names already freed if a later stop raised).

## An honest opinion: what is still weak

### Long functions (more than 100 lines; the style target is 60)

`agent/model_call._call_model` (415 lines) and `agent/turn._run_turn` (282) are the heart of the assistant and the hardest code to change
safely: retries, engine fall-back, streaming, approvals and the progress sheet live in one body each. They deserve to become small steps with
a shared state object, **but only with their tests first**; this clean-up deliberately did not touch them. Next: `engine_trial.run` (269),
`cli/arguments.parser` (359, a table in disguise: fine as data), `server._chat` (153), `health.run_selftest` (147), `agent/loop.agent_loop`
(144), `tools/commands.run_tool` (142), `llamacpp_engine/llamacpp.demarrer` (130), `setup_wizard.run` (124).

### Modules still over 1,000 lines

`server.py` (1,054; it is now the package `server/`) and `core.py` (1,057) are above the 1,000-line limit of the style. `server.Handler` is the one place where the HTTP
verbs, relay, node routes and the legacy chat stream still meet; a split by route family (like `api_v1`) is the natural next cut.

### French names that remain (public, so renamed together later)

They are used by keyword by other modules, tests, add-ons or the model, so renaming them is one coordinated change, not a clean-up:

- the engine protocol (`engines.Engine` and every engine class): `nom`, `genre`, `statut`, `actions`, `faire`, `vecteurs`, `chat_flux`,
  `capacites`, `en_memoire`, `demarrer`, `arreter`, `installer`, `modeles`, …;
- `agent.turn(conv, texte, emit, r, stop, remplacer_depuis, identite, lecture_seule, images, pieces)` and its callers (add-ons, scheduler,
  missions, `server`);
- `server.Handler` private methods read by name by `api_v1`, `mcp` and the contract fixture (`_envoyer`, `_authentifie`, `_noeud_*`, …);
- many public parameters named `lanceur`, `delai`, `chemin`, `dossiers`, `maintenant`, `modele`, `essai` (injection points of tests);
- `tools` classes (`PendingApproval.EN_COURS`, `.titre`, `.retenir`, `Buffer.tete`…).

Stored keys and wire keys (`nom`, `etat`, `reglages`, …) are format, not style: they stay French by decision (ADR 0001).

### Gaps and doubtful code found on the way (not changed: each would change behaviour)

- **Untranslated user-visible texts**: some `ToolError` messages in `web` (« Adresse introuvable : »), `tools/image_tool`, `approvals.answer_pending`,
  `backup.verify` (« Manifeste illisible. »), `core.free_vram` (« Aucun modèle en mémoire… »), `core.measure_disks` labels used as dict keys.
- **Possible bugs**: `agent/model_call` reports a finished turn when an answer is empty and no retry is left; `server.do_POST` reads the JSON
  body of `/api/noeud/*` before authenticating (400/413 before 401); `offline.is_active` keys its cache on the file mtime only.
- **Dead shims**: `agent/scribe.long_memory` ignores its arguments and always returns « fichier »; `answer_memory_choice` ignores `keep`;
  `background_jobs.one_step(modele_pret=…)` never reads its parameter; `loop._step_messages` uses a redundant `getattr`.
- **Import cycles**: `import lutin.storage`, `lutin.health`, `lutin.web_search`, `lutin.observatory` or `lutin.notifications` as the *first*
  import fails with a circular `ImportError` (they import `core`, which imports them); importing `lutin.core` first works, which is what
  every entry point does. Existing before this clean-up; a lazy import or a split of `core` would end it.
- **Function-level imports without a stated reason** in `startup`, `page_preview`, `web_search`, `tray`, `updates` (cycles not verified).
- **Fragile coupling**: `cli/serve.command_serve` builds by hand the `Namespace` that `setup_wizard` reads (a new option must be added in
  both); `tools/windows_job` uses `Popen._handle`; `extensions._catalog_view` and `_connectors_view` convert by hand keys that are French in
  storage.
- **Test hygiene**: two clean-ups restored a name that does not exist, so a stub was never undone (`test_ollama_partage` `aide_serveur`,
  `test_comfyui` `DELAI_DEMARRAGE`); `ResourceWarning` (unclosed socket) printed by several tests that pass.
- **Test order**: `test_engine` relies on the alphabetical order of its tests (two tests use the state left by an earlier one: the
  `test_remove_a_model` / `test_reminders_are_automatic` names were chosen to keep the order). `test_machines` keeps a dead branch
  (`... == "Poste" if False else ...`). Both should be made independent in 1.2.
- **Scripts in `tools/`**: `measure_recall` prints accents as mojibake on a Windows console (no `stdout.reconfigure`);
  `measure_tool_prompt` creates a temporary `LUTIN_HOME` when merely imported; `check_package.problems` carries an inline exclusion tuple that
  differs from its `FORBIDDEN` list; `tools/api_inventory.py` has no `check` mode (the argument is ignored).

### Used only by tests (kept)

`addons.visible_texts`, `engine_catalog.presets`, `loaded_resources.vram_windows_process`, `modes.mode_ids`, `news.asks_for_news`,
`no_console.stop_trace`, `qr.matrix_with_mask`, `store.export_files`, `tool_table.LOST_ON_TINY_WINDOW`, `web_app.sources_stamp`,
`web_app.build_stamp`.

## Suggested order for 1.2

1. Tests around `_call_model` and `_run_turn`, then split them (the biggest risk reduction for the cost).
2. Split `server.Handler` by route family; end the circular imports at the same time.
3. One coordinated rename of the French public names above, with a deprecation alias where an add-on may call them.
4. Wrap the untranslated user-visible texts in `_t` (a behaviour change for French/English users: one commit, with the locale files).
