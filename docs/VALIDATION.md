**English** · [Français](VALIDATION.fr.md)

# Validating Lutin on real hardware

Lutin's automatic tests use fake services (a fake Ollama, a fake Telegram, a fake paired PC). They prove the logic is right, **not** that your Ollama, your graphics card or your second PC behave as expected. This list is the manual pass to do once per important version: one tick per line, one sentence in the report when it fails.

For each line: **Do** what is written, **see** what is expected. If not, note the line and paste the output of `lutin doctor` (no personal content) into a problem report.

## 1. Engines (one by one, on a machine that can run it)

Models › Engines: only the engines that can run on this machine are offered (the others are folded away, with the reason).

| Engine | Do | See |
|---|---|---|
| Ollama | "Install" (or use your existing install), download a small model from the Models tab | The model shows in the list; an answer arrives within seconds |
| llama.cpp | "Install", pick a suggested GGUF model, "Start" | State "running", an answer arrives; "Stop" frees the memory |
| LM Studio | "Install" (Linux: the libatomic library is installed, or the exact command is given) | Server started, installed models listed |
| ExLlamaV3 (NVIDIA, not in Docker) | "Install" (watch the five numbered steps), then Models tab: browse, pick a quantization, "Install" | Card visible on NVIDIA only; the server starts by itself after the install; "My models" shows the size and the verdict for your card; an answer arrives |
| Colibri | "Prepare the model" from the Models tab | No command to type by hand; state becomes "ready" |
| Every engine | "Compare engines" with the same model | Speed and memory measured, no error |

For **each** engine: the installed models are listed, a model downloads in one click with a progress bar, and "Test" returns an answer. Note the one that fails and at which step.

### llama.cpp from the command line (`lutin engine-trial`)

A real trial with a report, outside the page. `lutin engine-trial llamacpp --test-model` checks in about 30 seconds (a 1 MB model) that the program installs, starts and answers. `lutin engine-trial llamacpp --model unsloth/Qwen3-4B-Instruct-2507-GGUF/Qwen3-4B-Instruct-2507-Q4_K_M.gguf` (2.5 GB) adds a conversation with its speed and a tool call. Expected: `✔` lines for each step; a `⚠` on the tool call means the model did not call the tool. If the build chosen does not start, retry with `--variant vulkan`, then `--variant cpu`. Send back what the command printed, or the `essai-llamacpp-….json` file it names (no conversation, no key: the system, the hardware and the measurements). Run the second command twice and keep the second figures (the first load is slower).

Passed on 6 November 2026 (0.16.5, Windows, NVIDIA, CUDA build): about 247 tokens/s, first token in 0.04 s, full tool call. The `moteurs` workflow runs the same trial in Docker's light image on every change to the engine code.

## 2. Several computers

Do this with two real PCs (A = where you work, B = the other one).

| Step | Do | See |
|---|---|---|
| Pair | On B: Machines › Lend this machine, turn on lending, copy the code; on A: "Add a machine" | B appears, green status within 10 s |
| Wake | Switch B off, "Wake" button on A | B starts; the status turns green without a second click (the machine is probed every 2 s) |
| Icon | On B, after Windows starts | Lutin's icon sits next to the clock (maybe under the "^" arrow) |
| Answer here | Choose "This machine" or "B" in "Who answers your messages?" | The answer really comes from the chosen engine (engine name shown in the conversation) |
| Permission | On A: "Ask" for the update right | On B: the bell lights up; accept; on A the right appears. **Nothing is granted without B's answer** |
| Update | "Update" B from A | B shows the new version after restarting |
| Refusal | Withdraw the right on B | A can no longer update B, and says so |

## 3. Notifications and scheduled tasks

| Step | Do | See |
|---|---|---|
| Channel | Automations › Notifications: add Gotify / ntfy / Telegram / webhook, "Send a test" | The message arrives on your phone or your Discord/Slack channel |
| Task | Create a "tell me the time" task, run it twice | One conversation, two dated exchanges |
| Result | Attach the channel to the task, run it | The task's answer arrives on your channel |
| Failure | Switch the engine off, run the task again | The conversation shows the reason (not silence) and the notification says it |

## 4. MCP connectors (catalogue)

| Step | Do | See |
|---|---|---|
| No program | If Node.js or uv is not installed, connect "Time and time zones" | Lutin installs uv on the way (the "Programs used by the connectors" block shows it, with a button to remove it) |
| Time | Connect "Time and time zones" | "Connected" with the number of tools; ask for the time in Tokyo in a conversation |
| Files | Connect "Files" with a test folder | The model reads that folder; refuses to write while the connector is read-only |
| Broken | Connect with a folder that does not exist | Clear message, nothing is added |
| Home Assistant | Connect with the `/api/mcp` address and a long-lived token | "Connected" with its tools, or a clear error (its transport is not confirmed by the official documentation: check on your side) |
| Removal | "Remove" | The connector disappears, and its tools too |

## 5. Memory and search

| Step | Do | See |
|---|---|---|
| Recall | State a precise fact, chat for a long while, ask for it again in other words | The fact is found (plural, accents, rewording) |
| By meaning | Turn on meaning search (embeddings model), ask again with a synonym | The fact is found; without the model, word search carries on with no error |
| Measure | `python tools/measure_recall.py` | Recall@1 of at least 92% on the reference corpus |
| Measure | `python tools/measure_recall.py --meaning` (Ollama running, embedding model installed) | The two searches merged at least as good as the words alone on the rephrased questions, and better without a common word; few questions without an answer above the threshold |

## 6. Security

| Step | Do | See |
|---|---|---|
| Secrets | Ask the assistant to read Lutin's data folder | A flat refusal (reserved folder) |
| Channels | Reload the Notifications page | No token shown again |
| Access | Open Lutin from another device on the network | The PIN code is asked |

## 7. Conversation

| Step | Do | See |
|---|---|---|
| Scrolling | While a model thinks for a long time, scroll up in the conversation | The conversation stays where you left it; a ↓ button takes you back down; sending a message takes you to the bottom |
| Loop | Ask it to read, change then re-read a file several times | No cut while the result changes; if the model really repeats itself, it is stopped and says so |
| Window and model | Choose a small model, then a big one; look at Settings › General. Then type a size and change models again | The context size changes with the model; the typed one stays |
| Full window | With a small window (8k), chain several web searches | A "The conversation is longer than what the model reads again at once…" message says, once, what was shortened |
| Dry run | Turn it on, ask for a file to be created | The model says "here is what I would do", never "it is created"; the file does not exist |
| Background job | Create a job on a folder with more than 3 documents, "Stop after the first 3" ticked | It stops at "to validate"; the report can be read; "Validate" processes the rest |

## 8. Install, update, go back (2.x)

Before you start: make a backup (Settings › « Your data », or `lutin backup`) and keep the archive outside Lutin's folder.

| Step | Do | See |
|---|---|---|
| New machine | Install `lutin-setup-<version>.exe` on a Windows that never had Lutin (a virtual machine will do) | The installation ends without administrator rights; the page opens; the welcome guides you to a first model that answers |
| Update from 1.x | On a copy of your 1.2 data (or on your machine after the backup), install 2.0.0 | Your conversations, missions, scheduled tasks and notes are there; a file `sauvegardes/avant-v2-M<n>-<date>.zip` exists for each migration |
| Back to 1.x | Install 1.2.0 again on the same data | It opens and reads conversations, missions and notes (what belongs to 2.x is not shown) |
| Restore | Restore the archive made before you started | Everything is as before; an archive from a newer version is refused with a clear message |
| Docker | `docker compose up` with the image `:latest` (or `:next` for an rc), then « Install » an engine in the page | The page answers on the expected port, locally only; the installed engine stays after an image update |
| Linux or macOS | If you have one: install the wheel (`pip install lutin-<version>-py3-none-any.whl`), run `lutin` | The page opens; `lutin doctor` reports nothing blocking |
| Update notice | On an older version, wait for the notice | The latest stable is offered; an rc never is |

## 9. New in 2.1 (pre-releases `2.1.0rcN`)

| Step | Do | See |
|---|---|---|
| Form asked | « Test my level of English », « Quiz me on Docker », « Ask me the questions to plan my trip » | A form above the message box: one choice, boxes to tick, text, yes/no, « Other… »; your answers go as your next message |
| Form taken from the text | The same request in Discussion mode, or with a small model that writes its questions | The questions at the end of the answer are shown as a form, with the note « Lutin took these questions… »; nothing is required |
| No false form | Ask for a FAQ, or an explanation that ends with « Shall I go on? » | No form |
| Best llama.cpp setting | With a mixture-of-experts model: Models › Engines › llama.cpp › advanced settings › « Find the best setting » | Each setting tried with its speed; nothing changes before « Apply »; « Stop » gives the engine back and answers resume |
| Engine cache | Two messages in a row in the same conversation (llama.cpp) | Under the message box, the number of tokens taken from the cache on the second message |
| Measure to send | `python tools/llamacpp_measure.py --server <llama-server> --model <file.gguf>` | Paste the output in a report: it decides what Lutin turns on next (slot pinning, n-gram speculation) |

## 10. New in 3.0 (pre-releases `3.0.0rcN`)

The automatic tests use fake engines, fake cards and fake programs: these lines need real ones. What was already tried for real is [below](#tried-with-real-models). Start with the first two lines, on a copy.

| Step | Do | See |
|---|---|---|
| Your data, on a copy | Lutin closed: `python tools/try_migration.py` in a copy of the repository | Counts of conversations, memories and secrets, the same before, after and once back; « the original did not move » |
| Encrypted store | After a backup: Settings › Safety, or `lutin secrets migrate` | The keys you had still work; the files of 2.2 hold none any more; `lutin secrets undo` puts them back |
| A model over the card and the memory | Models › Recommended: a model of experts larger than your card (a Qwen 4 35B for example), installed with llama.cpp | The three reservoirs are close to what the system shows once it is loaded; it starts without an error |
| Measured speed | On its plan: « Measure its speed here » | The speed and the wait before the first word; the forecasts of the other models move with it |
| Optimise | On its plan: « Optimise (5 min) » | Each setting tried with its speed; nothing changes before you apply; « Stop » gives the engine back |
| How far it follows | On its plan: « How far it follows », « Measure » | The lengths where the codes are found, then lost; the conversation is kept under that length only if you ask |
| Two models compared | « Compare » under an answer, another installed model | Both answers side by side; « Keep this one » replaces the answer; the first one can be taken back |
| Online, with your key | Models › Online: a key, a small month budget; then « Redo online » under an answer | A card shows the exact text and the most it can cost; nothing leaves before your click; the Log keeps the send and what it cost |
| Stopped at the budget | A month budget lower than the most a request can cost | It is refused before anything leaves, and the message says why |
| Several agents | Agents › Team, two agents at the same time, a task that splits in two | The second one starts only when the page says there is room; the changes wait for you before they reach the project |
| An outside program | An agent profile with Aider, Claude Code (API key) or Codex, whichever you installed | It works in its copy; its changes are reviewed like the others; its cost is in the budget |
| Engines for very large models | Models › Engines: Strata, Basalt or Basalt-Ada, if your card is one of theirs | The page finds the folder, starts the model and answers with it; « Stop » frees the card |
| On a phone | The page of a paired device, installed as an application | Four areas at the bottom, the others under « More »; once Lutin is stopped, it says so and comes back by itself |

To send with your report: `python tools/measure_self_check.py --model <model>`, `python tools/measure_recall.py --meaning` and the bench of
[team mode](v2/TEAM_GATE.md). They decide what is on by default next.

### Tried with real models

What does not depend on the machine: how right the models are. Speeds are not given here, Lutin measures them on yours.

| Question | Answer |
|---|---|
| Can the model use its tools? (`tests/eval/runner.py --real`, 17 runs) | `qwen3:8b` 14 of 17, `granite4:tiny-h` 8 of 17: the small one follows a simple request, and often misses one with several steps or an approval |
| Does the search by meaning help? (`measure_recall.py --meaning`) | On rephrased questions: words 96 % first, meaning 92 %, both 96 %. With no word in common: words 0 %, meaning 50 %, both 33 %. Worth turning on; the threshold of 0.55 is kept |
| Can a small model check an answer? (`measure_self_check.py`, 24 answers) | `granite4:tiny-h`: 75 % of the errors found, 82 % of its alarms right. `qwen3:8b`: 100 % and 92 %. `qwen3:4b`: nothing, it always thinks. The check stays off by default |
| How far does a model follow? | `granite4:tiny-h` finds the three codes at 3,992, 7,883 and 15,666 tokens, the longest its window allowed |
| Deep research with a small model | `granite4:tiny-h`: a plan of 5 parts, 25 sources, 40 claims checked, 17 sentences left without a source and counted |
| A page made in the conversation | `granite4:tiny-h`: a mistake in its script; `qwen3:8b`: right |

What a small model did wrong, and what Lutin does about it since: it said « corrected » with no edit made (sent back to it), forgot the number of its web
pages (Lutin puts them back), looked for a file in the search of contents (the search says so), made up a date (Lutin names the figures no page holds; it
does not correct them). Not caught: a source that said the opposite, a spelling mistake it did not see. Use a larger model when the answer matters.

**Still to be tried on real hardware**: llama.cpp with a model larger than the card, « Optimise », larger cards, AMD and Intel cards, several agents at once,
the outside programs, an online provider with a real key, the engines for very large models, a phone.

## When everything is ticked

Put the date, the version (`lutin --version`), the system and the graphics card in your report, with the lines that failed. A version is ready to become stable when every line passes on at least one Windows and one Linux machine.
