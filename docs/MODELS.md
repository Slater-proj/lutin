**English** · [Français](MODELS.fr.md)

# The models

## Which models for which engine

Not every engine accepts everything. Lutin **never offers** a model the chosen engine cannot run: the Models tab hides the others (with a "N models hidden" fold-out saying why), installing an incompatible model is refused, and the roles (all-round, fast…) are recomputed **on compatible models only** (`lutin models recommend --engine llamacpp`).

- **Ollama**: the whole library.
- **llama.cpp managed by Lutin**: the same GGUF files (downloaded from Ollama's library, without Ollama), unless a capability the model needs (tools, reasoning, images) is "not supported" by that engine in its capability grid.
- **External server (LM Studio, vLLM…)**: it has its own models; only the ones it offers are shown.

Each line shows the **format** (GGUF), the **quantization** (from the name, otherwise the library default) and the **estimated memory** (weights + 8,192-token conversation + margin). `lutin bench --engine llamacpp` measures a model with an engine other than Ollama.

## Estimating before loading

Before loading a model, Lutin **estimates** the memory it will take: the model file, plus the conversation memory (depending on the chosen window and cache type), plus a margin. It says **where** it will go (graphics card, RAM) and grades the result:

| Level | Meaning |
|---|---|
| fits | everything fits on the card (or, without a card, in RAM with room to spare) |
| partial | part on the card, the rest in RAM: usable, slower |
| barely fits | almost nothing stays free: the PC may slow down |
| does not fit | do not load |

A model that does not fit, or barely, is flagged **before** loading: in the banner at the top of the page, and in the conversation (once per model per half hour). It suggests what would make the model fit: a shorter conversation, a lighter cache (q4_0), and for a **mixture-of-experts** model a processor preset.

- **Mixture-of-experts models** (few active parameters per word), for example a 24 GB card and 32 GB of RAM: the experts stay in RAM (llama.cpp's `--n-cpu-moe`, set in Models › Engines › llama.cpp › Advanced settings) and the rest fits on the card. The number of layers is **estimated** (48 by default), not read from the file: adjust from the video memory actually used.
- **Cautious mode**: on a modest machine (under 8 GB usable, or no card and under 16 GB of RAM), the page suggests an 8,192-token conversation and a single model loaded at a time. Never applied without your agreement.
- **Estimate against measurement**: the engine bench (`lutin bench-engines`) compares the estimate to the memory actually used (`estimation.ecart_pct` in the result: positive = overestimated). **No gap has been measured on real hardware yet**: until real results exist, read the estimate as an order of magnitude, not a guarantee.

## How Lutin chooses

1. It reads your machine: graphics card and its memory, RAM, disks.
2. It computes a **memory budget**: 85 % of the card's memory (NVIDIA, AMD), 75 % of the memory of a Mac with an Apple chip, otherwise 60 % of the RAM (no graphics card: slow but usable).
3. For each role, it keeps the **best rated model that fits**: model weights + context memory (halved thanks to the compressed cache) + a margin. The context is reduced (32,000 tokens, then 16,000, then 8,000) as long as it does not fit.
4. A « mixture of experts » model (few active parameters per word) may spill over into RAM: it is offered with the mention « slower ».
5. Only models able to **call tools** are offered: without that, Lutin can neither read nor modify your files.

The result is shown by `lutin models` and in the guided installation. You can always choose something else in the Models tab.

## Getting the best of a large model

- **Its size does not say what it is worth.** Mistral Small 4 (119 billion) has 0 % on Terminal-Bench 4.1 without any compression, where Qwen 4
  (35 billion) has 21 %, both measured by Artificial Analysis in December 2026. For code, a game or a page, take a recent model first, a large one
  second. With 24 GB on the card and 32 GB of memory: Qwen 4 35B, or Qwen 3.8 27B whole on the card. With 64 GB of memory, larger ones begin to be worth a try.
- **Its maker's numbers.** The temperature and the other numbers that choose the words are those of the card of each model, with and without
  reflection (`src/lutin/model_advice.py`). The box « Creativity » is empty as long as you leave it to Lutin; a number you type wins, and so does a style.
- **What it thought before** goes back to the models whose makers ask for it (Qwen 4, Qwen 3.8, Mistral, GLM, MiniMax), not to the others (Gemma, gpt-oss).
- **Where it goes**: with llama.cpp and an NVIDIA card, what serves each word is on the card, the experts wait in the memory, and the ones asked most
  often are copied to the card. A model that fits on the card whole starts as before, without any of this.
- **On Windows, close what uses the card.** The NVIDIA driver does not tell a program what the others hold; Lutin counts it and leaves the room. The
  memory they take is still a part of the model that goes slower.
- **The memory at its real speed**: many PCs run theirs slower than what is written on it until a profile (XMP or EXPO) is chosen in the BIOS. Published
  measures go from 10 to 24 words a second on a large model for that alone.
- **Qwen 4 larger than the card, on Windows**: « Safe » (the start) or « Fast » in Models › Engines › llama.cpp. The fast way is about a fifth quicker, and
  sometimes picks a wrong word there.
- **Whatever you ask to be made**, a page, a script or a change in a large project, the model works in rounds: write, try, read what happens, correct. Lutin
  opens a page and presses its keys itself; for any other code, the model runs the tests or the program, with your approval. It goes on by itself while the
  work moves forward, with a longer window when it keeps its speed.
- **A page is opened in a browser without a window**, in its own sandbox, that reaches no address but the public libraries, and none at all in strict offline mode.

## Without a graphics card, or with integrated graphics only

A graphics card is **not required**, in Docker or elsewhere: without one, Ollama uses the processor and the RAM.

- **Integrated graphics** (Intel UHD / Iris / Arc Graphics, AMD « Radeon Graphics », Radeon 780M…) is **ignored** when choosing models: Ollama does not use it (or badly), and its « memory » is only a share of the RAM. Such a PC is treated like a PC without a card, and `lutin doctor` says so. A card you declare yourself (`LUTIN_GPU`) is always believed.
- The budget is then **60 % of the RAM**: about 19 GB on a PC with 32 GB. Models of that size fit, but they run on the processor: expect a few words per second with a model of 7 to 14 billion parameters, faster with a « mixture of experts » model (few active parameters per word). Those are orders of magnitude, **not measurements**: `lutin bench` measures your machine.
- In Docker, the NVIDIA card needs `--gpus all` (see [DOCKER.md](DOCKER.md)); AMD and Intel cards need their own compose file and are not verified. Without a card, nothing to add.

## Not crushing the PC

Machines › **Memory and limits** (with the safeguards):

| Setting | What it does |
|---|---|
| Profile | ready-made values: **Quiet** (half of the cores, model kept 2 minutes, context of 8,192 tokens at most), **Normal** (all automatic), **Maximum** (all the cores, model kept 30 minutes) |
| CPU cores used | how many cores the model may use. Fewer cores = slower answers, but the rest of the computer stays responsive. Mostly useful when the model runs on the processor |
| Keep the model in memory | minutes before the model is released after the last answer. `0` = released right away (the memory goes back to the PC, the next answer starts slower) |
| Context window | the bigger, the more memory (and the slower the first words) |
| Resource safeguards | before each request, Lutin checks free RAM, video memory and disk, and suspends the request with an explanation instead of crashing the PC |
| « Free the graphics memory » button (Machines › State and health) | releases every model now, also from the RAM |

Changing the cores makes the model reload once (a few seconds).

## The roles

| Role | For | Ticked by default |
|---|---|---|
| General | doing everything, every day | yes |
| Fast | almost instant answers | only if it weighs less than 5 GB |
| Creative | writing, stories, ideas | no |
| Code | programming, scripts | no |
| Images | understanding images, screenshots, documents | no |

## Advanced models

Some models are modified by the community so that they no longer refuse requests. They are hidden by default, never chosen automatically, and shown with a warning when you tick « Uncensored only », in the recommended models or in Search. Such a model asks you before each action until you trust it. You are responsible for them.

## The catalogue

`src/lutin/data/modeles.json`: data, not code. Each model has a one-sentence description (140 characters at most), its size, its capabilities, its licence, and 1 to 10 ratings per role.

**The current ratings are editorial: they have not been measured.** They are used to rank models against each other for the same role, not to compare roles. To correct them, open a « Suggest or correct a model » proposal explaining what justifies it. The `verifie` field will become a date once the weekly CI (`tools/check_catalog.py`) has confirmed that the model exists in Ollama's registry.

## The benchmark: measure instead of believing

`lutin bench [model]` (or Models › Measures; « Speed only » for the short one) measures **this model on this machine**:

| Measure | How |
|---|---|
| Speed | tokens written per second on a 150-word text, model loading time |
| Tool calls | 3 requests: open a file, search a function, and **not** call a tool for a simple hello |
| Code (reading) | 4 small programs whose result must be given |
| French | an answer in one sentence, and exactly three bullet points |
| Instructions | a valid JSON object, with no text around it |

The answers are checked automatically; **no code written by the model is ever executed**. A single pass at temperature 0: it is an **indicator**, not a scientific ranking. Results are kept in the cache, shown in the model list, and exportable (`lutin bench --export`) to propose a rating correction to the catalogue.

Measured ratings (0 to 10): *code* = 60 % code + 40 % tools; *creative* = 60 % French + 40 % instructions; *general* = average of the four; *fast* = scale on tokens per second (capped at 4 if the model does not call tools: unusable for Lutin). The formulas are in `lutin/bench.py`: challenge them.

### Capabilities, not only speed

`lutin bench --capabilities [--engine ollama|llamacpp|...] [--only schema,planning] [--speed] [model]` runs the same kind of fixed questions on **eight capabilities** and prints a score out of 10 for each, with the failed tests named: tool calls, **schema respect** (JSON with the right types, keys and values, and tool arguments of the right type), **planning** (putting steps in an order that respects what depends on what), code, **search** (searching when the answer is not known, not searching when it is, keeping the right result among a look-alike, not inventing what was not found), French, instructions and **loop resistance** (not repeating a failing call, answering once the result is in hand). It runs on any engine configured in Lutin; in strict offline mode a remote engine is not measured. The speed is only measured with `--speed` and is never part of the overall note. Results are kept per engine and model in the cache (`capabilities.json`), so a model can be compared with another, or with itself on another engine. Same limits as above: about forty questions at temperature 0 are an indicator, not a ranking.

## Updates

At launch (at most once a day, never blocking), then on demand with the buttons of the Models tab or `lutin update`:

- **Look for updates**: compares the fingerprint of each installed model with that of Ollama's registry.
- **Look for better models**: downloads the online catalogue (if configured), then compares with what you installed for each role. A proposal appears if a clearly better rated model fits your machine, or if yours no longer fits.

Nothing is downloaded without your approval. « Stop suggesting » remembers your refusal.
