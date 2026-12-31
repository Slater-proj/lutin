**English** · [Français](FEATURES.fr.md)

# Everyday features

What Lutin does besides chatting. Everything runs on your machine unless you choose otherwise; what goes out (a web search, a download, an online model) is said in its section.

## Finding anything: Ctrl+K

**Ctrl+K** (or **⌘K** on a Mac, or the 🔎 button at the top) opens a search box over everything: tabs, **conversations** (by title), **installed models** (to switch), settings groups and common actions (new conversation, free the video memory, tracking sheet, test my PC, check that everything works…). It also finds **what Lutin can do** with the words you know from another tool: « incognito », « temperature », « system prompt », « phone », « OpenAI API ». Type a few letters (no need for accents or capitals), **↑ ↓** to choose, **Enter** to go, **Esc** to close. The link `/#palette` opens it directly.

An **empty conversation** shows starting points (explain a project, fix some code, write, create a page, summarise a document, research a question): clicking one fills the message box, **nothing is sent** until you press Enter. In a conversation, a tool call reads as a sentence (“Reads README.md”, “Runs …”); hover it to see the exact call.

## Test my PC

Models › **Measures** (or `/speed`, also `/pc`, in the chat). Lutin measures the active model's speed on this machine (about 20 seconds), then explains in plain words what it means: how many words per second, how long a 300-word answer takes, whether the model fits on the graphics card, and what to change if it is slow (a lighter model already installed or recommended for your machine, a smaller context window, the « Quiet » load profile). Nothing is changed for you.

## Dry run

Tick **Dry run** under the message box (or `/essai on`). Lutin works normally but **writes nothing and runs nothing**: each file it would write and each command it would run is shown (with the diff for files) instead of asking for approval, and the model is told it is only a simulation. Reading and searching still work for real, so the proposal is based on your actual files. Use it to see what Lutin intends to do before letting it do it: turn it off and ask again, this time for real.

**Dry run or plan first?** A dry run shows **what**: the exact text of the files and the commands, then stops; nothing is done. Plan first shows **how**: a list of steps you approve, change or refuse, then Lutin carries them out for real, with the usual approvals.

## Memory notes

**Memory**: what Lutin decided to remember, to read, correct or delete. A wrong or outdated note no longer needs a manual edit of the file (that stays possible under « Edit the file by hand »).

## Memory centre, check-up and search

**Memory** (in the left rail) is a centre: search by words, change a note in place, see its **history** (who wrote each version and from where), go back to a version, **forget** a note (it can be put back) or **delete it for real** after a confirmation that says it cannot be undone. The **check-up** looks, without any model, for duplicates, contradictions, broken references and notes with no provenance, shows a plan and a dry-run difference, and applies it only after a second click; a rollback is kept. **Export** writes a project's memory (or yours) as one file with a hash; **import** is a dry run first and shows the conflicts. **Message search** finds an old message by words, date, project or type, as it was stored. At each request Lutin reads a small **core** of the memory (a share of the window) and finds the rest with the recall tool.

## Undo a turn, plan first, and what survives a crash

**Compare two models (3.0).** Under the last answer, **Compare** has the same request answered by another model of this machine, beside the first answer: both texts, the time and the speed. The other model reads the conversation alone, without tools or memory. Nothing changes until you keep its answer, and you can take the first one back until you close the comparison.

**Look at what changed (3.0).** Under the answer, the card of changes names each file. **Compare** opens it with what it was beside what it is, the changed part of each line marked; **Keep** marks it as looked at and opens the next one, **Undo this file** puts it back. With one file only, its differences are read in the card itself. The mark « kept » is for you, in this browser: a kept file can still be undone. Under the field there is one line for all of it: **Open**, **See**, **Undo**, **Keep**; it goes away once everything is kept.

**Open a file it made (3.0).** A file named in an answer is a link, and **Open** is on the line of the changes and in the comparison. On the computer that runs Lutin, the file opens with its application. From another device, or when Lutin runs in a container, it opens in a tab of your browser: a page with the files beside it, a picture, a PDF, a text; anything else is downloaded. A page runs there on its own: it reads nothing of Lutin and sends nothing anywhere. Its address works for twelve hours. A file whose name says that it holds keys is not opened this way.

**Panels at your width (3.0).** The edge of the list of conversations, of the list of projects, of the card of the map and of the side panels can be dragged, or moved with the arrow keys once it has the focus; a double click (or Home) gives the usual width back. Lutin keeps these widths on its side, for each device.

The last ten turns of a conversation can be undone (setting `undo_turns`): the card of changes has a chooser of the request; a file changed since is left alone unless you force it; commands that were run are named as **not undone**. The option **plan first** (in the settings or per conversation; off by default) makes Lutin read and propose a plan on a card before touching anything: you approve, edit or refuse it. A **guard against going round in circles** (`loop_guard`: strict, normal, lenient) stops a model that repeats itself. Missions, scheduled tasks and jobs share one task model with budgets (hours, turns, errors in a row); after a crash a call that had started is shown as « interrupted » and is never run again by itself. **Recipes** are saved tasks with typed parameters and checks; a scheduled task accepts cron rules or an interval (never more often than every 5 minutes) and says once what it missed while Lutin was off. From the terminal: `lutin run "task"`.

## Long commands, work copies, snapshots and Docker

A long command can be **followed**: it runs in the background after the same approval as any command, and Settings › Diagnostics shows its state and the end of its output, with a stop button. A project can be worked on in an **ephemeral copy** (a git worktree, or a plain copy): you see what was added, changed and deleted, and the merge writes the files you choose, never one the original changed meanwhile. A **snapshot** of a work folder can be compared and restored in full or in part (what is replaced goes to the trash first); both are in Settings > Safety. The **trash** (1 GB and 30 days by default) and the **snapshots** (1 GB each, 20 per folder, 5 GB in all) have bounds you set in Settings > Safety, with a page each (the maxima are 100 GB, 50 GB and 500 GB). An optional **Docker workspace** runs the commands of a folder in a container with no network, no capability and bounded memory and processes; it needs Docker, and a real Docker daemon is only tested on the Linux CI. Every command gets a limit on processes and (if you set one) on memory. If Lutin itself crashes, a followed job is re-attached at the next start only when it is verifiably the same process (otherwise it is marked lost and its log is kept); a clean stop of Lutin still stops every job, so nothing stays running on your machine. Not done: the exit code and limits of a re-attached job; macOS adopts nothing.

## Project map and decisions (2.2)

A project can keep a **map**: summaries of its conversations, grouped by topic, that the model opens with the tool
`carte` instead of reading everything again, then follows to the sources it needs (`lire_source`). It is **off by
default**, project by project: **Map** (or Projects › a project › **Map**), then *Map: On*. The summaries are written while
Lutin rests (two minutes without an answer, one at a time, never during an answer and never unloading a model), by the
auxiliary model when you set one, otherwise by the chat model already loaded; *Run now* starts at once. The map shows as
a **constellation** (the project at the centre, its topics around, its conversations at the edge; drag, wheel or `+`
`−` to zoom, `0` for the whole map) or as a **list**; each summary says whether it is up to date, opens its conversation
and can be written again. The decisions of the project are on it, and, when you ask for them, the **files** its conversations
changed, each tied to every conversation that changed it (3.0). *Paused* keeps the map and stops the work; *Off* keeps it and stops offering the tool.

**Memory › Documents and search › Search the project's files** adds the text files of the project's folder to what the model
can find (read only; key files, secrets and big files are left out).

The **Decisions** section of a project lists what was decided in its conversations, with the conversation it comes
from. A new decision is drawn while Lutin rests and waits under **Memory › To validate** until you accept it (the conversation screen
says how many wait); one that replaces another takes its place only when you say so.

**Settings › General › Display** chooses the theme and the **animations** (like the system, full, reduced or none);
**Ctrl+K** jumps anywhere.

**First launch.** **Set Lutin up for me** shows what will be done on this machine and how big it is: the engine, the model that suits
it, the settings. One yes, and it all follows, even with the page closed; a stop or a failure keeps what is already done. **I choose
myself** leads to the step-by-step guide. In a terminal, the first `lutin` asks one question: go on in the browser, or set
everything there (`lutin setup` later; a machine without a screen goes straight to the terminal). When two models fit, you take the most capable one, the light one, or both: Lutin then picks
the right one for each question. That is **Automatic** in the menu of the models, under the field. A model you pick yourself, in that
menu or for a project, is never replaced.

**What the map does since 3.0.** The current decisions are drawn beside the conversation each comes from. A **click** opens
an element: the text the model reads of it and where it comes from, its **links** in words (part of, decided in, replaces…),
its details, and for a decision its history. A **right click** (a long press, `Shift+F10`, or the `…` button) opens its
**menu**: open, centre, show only its links, copy the text, write the summary again; rename or delete a conversation; edit a
decision, revoke it, or bring it back. The box and the buttons above the map search it and choose what it shows, the past
decisions too; the list sorts the same elements by name, kind, links or date. A conversation deleted takes its summaries
with it at once, even when the map is off.

## A page for each project (3.0)

**Projects** lists your projects on the left and opens one on the right, with its parts: overview, conversations,
files, instructions, decisions, skills and connectors, permissions, Git, folder. Looking at a project does not change the one Lutin works in:
**Use this project** does.

**Conversations** lists them all, with a search by title and a menu to rename, pin, save or delete. **Files** shows the
folder: enter a subfolder, search by name, **Open** (a page opens on its own in a tab), **Edit** a text in place, rename,
download, delete. A deleted file goes to Lutin's trash and comes back in one click. A file changed meanwhile is never
overwritten without telling you, and a file of keys (`.env`…) is neither opened nor shown. The figures of the overview
lead to these lists. A read-only device browses and opens, and changes nothing.

In **Projects › a project › Skills and connectors** you choose what this project uses, among the skills of its folder and
the connectors of this machine. Everything is used unless you set it aside, also what you add later. A skill set aside is
no longer shown to the model; a connector set aside is refused even if the model calls it. Nothing is deleted, and your
other projects are not affected.

## Export and import of a project

**Projects › a project › Folder › Export or import** downloads one .zip with the project's instructions, model preset, secret
names, permissions and memory (its decisions among it): never the files of its folder, its conversations or the value of
a secret. Choose such a file on a project (here or on another machine, after adding the folder) and **Check the file**:
Lutin lists what would change, then **Import into this project**. The project's own instructions and preset are kept,
a note that differs from one here is left as it is, and the permissions come in only if you tick them.

## Store of secrets

**Settings › Safety › Store of secrets** keeps the keys and tokens your projects' commands need (`GITHUB_TOKEN`, a
deploy key): a value is typed in once and never shown again, only its name, its date and its last four characters. Every
value is encrypted. The key is held by Windows, the macOS keychain, your session's keyring or a password; without any of
these it lies in a file beside the store, and the screen says so. Values typed in 2.2 stay as they were until you encrypt
them. In **Projects › a project › Instructions** you tick the secrets its commands get:
a command the model runs in that project reads them as environment variables, the model knows their names only, and a
value is replaced by `[secret: NAME]` in what it reads. A command can still send a value elsewhere: keep the approval of
commands on for a project that has secrets. The backup and the project export never carry a value; the names a project
uses that the store lacks are listed, to be typed again.

## Permissions per project

On a code project the same approvals come back all day. In **Projects › a project › Permissions** you tick the commands
that may run without asking in the project's main folder: Lutin proposes the usual ones from the project's files
(`npm test`, `npm run build`, `pytest`, `ruff check .`, `make test`, `cargo test`, `go test ./...`), and you can add one
by hand. Only exact commands are accepted: no `*`, no chaining, no redirection, and never a command that always asks
(`git push --force`…). You can also allow **edits** in the project's main folder, except under `.git/` and `.lutin/` and
in files that usually hold keys (`.env`, `*.pem`, `id_rsa`…). It is kept in Lutin's data, never in the project, and holds
until you revoke it (one button), or until you take the folder out of the list; if the project's main folder changes,
it stops applying until you save it again. Each use shows « Allowed by the project »
in the conversation and is noted in the action log. A deletion and a skill still ask; your `deny` and `ask` rules and
the project's `.lutin/approvals.json` still win; web content read during a request suspends these permissions until the
next request; a command in a Docker workspace is asked as before.

## The list of conversations

Conversations are grouped by when they were **last active** (pinned, today, yesterday, the last seven days, older); each says its project. **All projects / This project** above the list chooses which are shown. A **right-click** on one, its **⋯** button or **Shift+F10** opens its menu: open, rename, pin, duplicate, move to another project, export (Markdown or web page), delete; **↑ ↓** go from one to the next. A conversation moved works in the folder of its new project from its next answer on: its automatic approvals are switched off, and the map of the project it leaves forgets it.

## Deleting a conversation: its files

The deletion dialog lists the files the conversation created and offers to send them to the **trash**, but only those that have not changed since, each one ticked by you (none is ticked by default). Sending files to the trash needs the right to configure Lutin; deleting alone never touches a file. Not done: another machine's conversations, and files written by commands.

## Goals, heartbeats and the task tree

A **persistent goal** is judged by Lutin at every cycle and is never done without evidence. It has budgets, stays **read-only** unless you made it autonomous, and starts only from the page (Agents > Goals) or the API, never by itself. The tab shows the list, the journal, the evidence and the budget, and lets you create, pause, continue, accept and cancel (the last two after a second step). A goal can carry **check commands**: they are decided and approved when you create it, like a recipe's (never by a model); when the judge says done, Lutin runs each one in the goal's folder, and a failure sends the goal on with the check's name and output. Not done: the goal's « message » action, sub-goals, and editing a goal or its checks.

**Heartbeats** (called « periodic checks » in the interface) are periodic checks inside an idle conversation, **off by default** and read-only; the panel is in the conversation tools. A reply that needs attention goes to the conversation, and to Telegram if that add-on is on.

The **task tree** gives a task a parent, dependencies (it waits for those it needs), budgets, attempts and a history; the task centre shows it, read-only. The **automation centre** gathers scheduled tasks, goals and heartbeats in one tab, with a form for interval, cron and recipe tasks (the checks of an autonomous recipe are approved before the task exists); the kanban view is not done, and a cron or interval task cannot be edited from the tasks tab yet. The **skills and learning centre** (Memory > Learning) shows five live figures (skills, proposals waiting, archive, skills from others to validate, evaluation exports), each leading to its place; there is no form for `/learn` yet. The **plan** of a conversation is a card whose steps you can tick and edit.

**Recipes ready to use (3.0).** Automations › Recipes offers six: a guided tour of the project, the review of a folder of code, repairing the tests, writing the tests of a file, summing up a folder of documents, taking stock of a subject. Nothing is written until you pick one: it then joins your recipes, its form opens, and you can change it.

## Team mode (experimental, off by default)

For a big task that splits into independent parts. Whoever can configure Lutin turns it on (Agents > Team). A **planner** reads the project and proposes a plan, never writing anything; you approve the plan and its check commands exactly as written. You can edit the plan first: the brief of an agent, its profile, or take an agent out. **Agents** then each write in an ephemeral workspace of their own, with no memory, web, connector or command autonomy. The project's **checks** judge their work. Nothing reaches your project before you **merge**; what the merge replaces is saved first. Hours and steps budgets stop the run as blocked, never as done.

**Several agents at once.** One agent works at a time; you can ask for up to 4. The model is loaded once for the whole team, and one more agent costs the memory of one more conversation. Lutin adds an agent only when there is room for it without shortening the conversations, moving the model off the graphics card or slowing the others down much; otherwise the next one waits, and the page says why. Two different models are never loaded together. With Ollama, several conversations at once need the setting `OLLAMA_NUM_PARALLEL` of its server; with llama.cpp, Lutin sets it itself.

**Profiles** say what an agent does, what it may use (read, write files, run commands) and the model it prefers: general, code, debugging, documentation, data, research, review, and your own. You can also let an agent hand parts of its work to **helpers** (none by default), read the work of each agent before it joins the result, and pause one agent or the whole team. Each agent shows its time, the tokens it wrote, its context, its actions and its last steps.

**Programs of other makers.** An agent can hand its work to a coding program you installed yourself: **Aider** (with a model of this PC through Ollama, or online), **Claude Code** (with your Anthropic API key only, never your subscription) or **Codex** (with your OpenAI API key). Only you can give one to an agent: the planner never does. It works in the agent's copy of the project and you read its changes like the others. Online, it reads that copy and sends it itself, so Lutin can mask nothing in it: the files that usually hold keys are taken out while it works, and the project must allow its provider. Each run has an amount, reserved on your budget of the month; only Claude Code stops by itself when it reaches it. **Who does the work** can also be one agent alone, without a planner. Tried with fake programs so far, not with the real ones.

The **task board** shows the tasks by column; a worker claims a card for a while and keeps it alive, a card whose worker crashed is taken back as a failed attempt, and a result is reviewed by someone other than its worker. **Workflows** are written as dependencies of the task tree: in sequence, in parallel, fan-out and fan-in, conditions and checkpoints that wait for you.

Not done: replanning, secrets per agent, online models in a team (except through these programs); no measure yet that a team does better than one agent.

## Diagnostics: replay and measures

Settings › **Diagnostics** shows the followed jobs, the workspaces, local measures (turns, tools, models, failures, timings, computed from what is stored) and the **replay** of a conversation: what you saw, turn by turn, without running anything again. `lutin replay`, `lutin metrics` and `lutin doctor` give the same in the terminal. Exporting traces to your own OpenTelemetry collector is off by default (see [PRIVACY.md](PRIVACY.md)).

## Health of this machine

Machines > **State and health** shows the state of the machine for the models, and draws it. At the top, an **overview** counts the lines that are fine, to watch or in trouble. Memory, graphics memory, each disk and the data folder have a **gauge** (the colour is the level Lutin gave, the words and the percentage are beside it). Below, what is loaded (with a button to unload it), the **quick check** and the complete one (which also makes the model answer), and what the models and tools did: the **turns of the last 7 days** by outcome (completed, failed, stopped), a **curve of the speed** of the last 30 answers in tokens per second, and the calls of each tool with how many failed. Every drawing has its text: a sentence for a screen reader, and the figures next to it. The curves and the turns need that answers were measured and, for the turns, the stored events; without them the part is simply not shown. Nothing here is sent anywhere.

**Following a work folder with git.** The quick check has a line **Git**. A work folder that git does not follow is not a failure: the line is information (blue), and it says what git brings in Lutin, when it is worth it and how to turn it on. Once a folder is followed, the **Git** screen of Projects lists the files changed since your last commit (what the model wrote included) and commits the ones you tick with a message the model proposes (never a push), and an ephemeral copy of the project is made as a git worktree on a branch of its own instead of a plain copy; undoing the changes of a request works without git. It is set **for each work folder** (each project), not for a conversation and not for the whole installation, and it is worth it for a folder of code or documents the model edits and whose history you want to keep. The button **Turn on tracking (git init) in this folder** asks you to confirm, naming the folder, then runs `git init` there and runs the check again. It only creates the hidden `.git` folder: no file is changed and nothing is committed (deleting `.git` undoes it). It is refused for your home folder, the root of a drive and Lutin's own data folder, only whoever may configure Lutin can do it (this machine or a declared administrator, not a paired phone), and without git on the machine the line says how to install it (Windows, macOS, Linux, git-scm.com).

## Learning a skill from a document: /learn

In the chat, `/learn path/of/a/file.md` (or `/learn` followed by a pasted text) asks the engine to draft a skill from that document: title, then **When to use, Requirements, Procedure, Pitfalls, Security, Verification, Examples**. The draft is a **proposal** (Extensions › Skills): nothing is written until you accept it, and you can edit it first. Lutin checks the draft before showing it and refuses it if a section is missing or empty, if it holds a key or an invisible character, or if it names a command that does not exist on this machine (the list is given back, so you can install the tool or fix the document).

## Duplicate skills: the curator proposes a merge

When the curator is on (Memory › Learning), it also looks for **two skills that are the same**: names of one family (`deploy`, `deploy-v2`, `deploy copy`) or near-identical texts. It proposes **one merge** for the pair, never more, never by itself: the skill used or changed last is kept and receives what the other says that it does not; for a skill folder, every script, template and reference of the other comes along, and two files of the same name with different content make the merge impossible (it is reported, nothing is guessed). The other skill is **archived whole, not deleted**. Read the merged text in the proposal, then accept (or refuse). **Undo** gives both skills back exactly as they were, as long as the kept one has not been edited since.

## Bringing your history in from ChatGPT or Claude

Projects › Add or import › **Bring your history in**: choose the file of your data export (the `conversations.json`, or the `.zip` exactly as it was sent: ChatGPT may split it in several files, all are read). Lutin says first what it holds (how many conversations and messages, from when to when), you may keep only the latest N, then they are written as Lutin conversations **with their original dates**, so the list keeps its order and the message search finds them. Only your messages and the answers are kept: no tool calls, no hidden messages, no attachments (a picture reads `[image]`); for ChatGPT, the branch you last read. A message over 200,000 characters or a conversation over 5,000 messages is cut and says so in its text. Importing only adds: a conversation already brought in is skipped and never overwritten, so the same file twice changes nothing. The file is read on this machine and goes nowhere. The two formats were written from their public description; if an export of yours is refused or comes out wrong, tell us which fields differ.

## Going on, correcting, coming back to an answer

- **Continue** appears under the last answer when it has no end (you stopped it, the engine cut it, or it reached the longest answer allowed). The model goes on from its last word, in the same answer. With Ollama and llama.cpp it really resumes the text; with another engine Lutin asks it in words and removes what it repeats.
- The **pencil** under an answer lets you **correct** it. The rest of the conversation starts from your text: the model reads your version, not its own. The answer is marked « corrected by you ».
- **‹ 2 / 3 ›** on a request: when you ask again or rewrite a request, the former answer is kept with everything that followed it. The arrows bring it back, and the conversation goes on from the version on screen. Lutin keeps the ten most recent versions of a request, within a limit of size. **The files do not change** with the version: to undo what a turn wrote, use « Come back here ».

## Branching a conversation

**Branch**, under an answer, opens a **new conversation that starts as this one up to the end of that answer** (its tool calls and results included), so you can try another way without losing the first. The original is not touched. The copy keeps the work folder; it does not keep the options (Auto files, Auto commands…): a new conversation asks for approvals again. The summary of the start is kept only when the copy is the whole conversation, because a summary written for a longer one would mislead the model.

## Saved prompts: `/name`

A text you write often can be saved under a name and called with a slash. In the Chat: `/prompt save recap Summarise this in 5 points: $ARGUMENTS`, then `/recap the budget meeting` sends « Summarise this in 5 points: the budget meeting » (`$ARGUMENTS` is everything typed after the name, `$1`, `$2`... word by word). `/prompt` lists them, `/prompt delete recap` removes one; Extensions > Saved prompts lists them too, to read, change (the text; a name stays) and delete them, or write a new one. They appear in the `/` list beside the commands of a Claude project, which keep their name when both exist. A name is lower-case letters, digits, `-` and `_` (40 at most) and cannot be the name of a command of Lutin; there are at most 200 prompts of 20,000 characters. They are small files of the data folder (`prompts/`), kept in the backup. Calling one only writes the message, which goes out as any message does: a prompt runs nothing by itself, and everything it leads to still asks for approval. Only the person at this machine saves or deletes them; a paired device can read and call them.

## A temporary chat

The crossed-eye button beside « New conversation » opens a **temporary chat**: a banner says so, and the chat is **not kept**. It lives in the memory of the running Lutin only: it is not written to the database or to a file, not listed, not found by the search, not in a backup, not exported for evaluation, and not learned from (the model is not offered the memory, progress-sheet and task tools; the traces, the archive of a long conversation and the meaning-search vectors skip it). It is deleted as soon as you open or start another conversation, leave the Chat screen or close the tab, and a restart of Lutin forgets it in any case; a reload starts afresh (it has no address). Up to 20 can be open.

What a temporary chat does **not** hide: files it writes and commands it runs, which you approve as always, still happen, and the action log still records them; and the model that answers still receives the conversation, as in any chat (use the offline mode and a local model if that matters). When that model is online, the log keeps a line saying what left and where to, without its text. Documents or pictures you attach are stored as usual and removed with the usual clean-up of unused files.

## Saving or sharing a conversation

The button **This conversation**, at the top of the Chat, opens a panel in four parts: **Files** (the folder of the
conversation, what it wrote elsewhere, and a button to open the folder), **Follow-up** (the plan, the progress sheet, the
heartbeat), **Keep** (the exports and the handover document) and **Advanced**. The folder of a conversation bears its
title: renaming one renames the other, and the links follow.

The part **Keep** has two exports: **Markdown** and **one web page (HTML)**. The page is a single file you can open in any browser or send by mail: the style is inside it, and it has **no script, no picture, no font and nothing fetched** (a Content-Security-Policy in the page says so too). Everything the conversation holds is written as text, never as markup: a message that contains `<script>` shows the characters. Links are kept only when they are http, https or mail links. As in the Markdown export, reasoning and system messages are left out, a tool result is cut at 1,200 characters, and a picture is not included (the page says how many were left out). Formulas are written as they were typed. Both files are saved by your browser: nothing is sent anywhere.

## Exporting a conversation to evaluate Lutin

A conversation can be exported as a **local file** (the `trajectories` folder of Lutin's data) to measure how Lutin does on your own work. It is only done when you ask, with an explicit confirmation, and the file is **never sent anywhere** (nor used to train anything). Before it is written, secrets are removed, then what identifies you or this machine: your folders and paths, your user name, the names and addresses of this machine and of the paired ones, e-mail addresses, IP addresses, long numbers. If anything of that is still there at the end, nothing is written. Pictures are not exported. The button « Export for evaluation » is in the tools of a conversation: it asks your consent, then says where the file is. You list the exported files in Memory > Learning and **delete** one or all of them at any time; deleting a conversation deletes its exports too.

## Documents (PDF, Word, LibreOffice text, PowerPoint, Excel…)

Drop your documents in the `docs/` folder of the workspace (or `documents/`). Lutin reads **PDF, .docx, .odt, .pptx, .xlsx and HTML pages**, besides Markdown and text without any external program, searches them offline and **quotes the page** (or slide, or sheet) it found the answer on. **Memory › Documents** lists what was read and has a search box; the assistant also uses it by itself through the `rappeler` and `lire` tools. Limits: scanned PDFs (pictures of text) and encrypted PDFs cannot be read; a document over 30 MB is refused; an unreadable document is reported, it never blocks the others.

## Scheduled tasks

Automations › **Scheduled tasks**: a request Lutin handles by itself at a set time, on the days you choose (« every morning, sum up what changed in the repository »). The result is a conversation named « ⏰ name » in the list, with a *See the result* button.

A task keeps **one conversation** (each run adds its dated request and its answer); a problem is written into it instead of silently doing nothing. Under *Automations › Notifications* you can add a channel (Gotify, ntfy, Telegram, or a webhook for Discord, Slack, Mattermost or a WhatsApp bridge you host) and attach it to a task: its result is sent when it has finished. Tokens stay on the machine and are never shown again.

- **Read-only**: nobody is there to approve anything, so the task runs like a dry run: it reads and searches for real, every write or command is only shown.
- Starts only when no answer is in progress (one graphics card).
- **Three ways to set the time**: on the days of the week at a time (or once on a date); on a **cron rule** (five fields `minute hour day month weekday`, with ranges, steps, lists and the names of days and months, for example `30 8 * * mon-fri`; never more often than every five minutes); or **every N minutes** (5 to 44640).
- **Runs missed while Lutin was off** (a choice per task): by default they are **skipped and reported** (one line in the history, in the log and in the task's channel says how many; the next run is at its normal time); or **one run catches up**, up to a week later for a task by day or by date, and says how many runs it stands for. A task made before this choice existed keeps catching up the same day; what it missed on an earlier day is reported. A one-time task that was missed says so and pauses.
- **Retries** (0 to 5, none by default): a run that ends in an error is tried again after one minute, then two, four, and so on up to thirty minutes. Meanwhile the task is « retrying » and nobody is notified; the notification comes with the last attempt. A task that cannot start (its folder is gone) or that you stopped is not retried.
- Each run ends in a clear state: done, failed, stopped, interrupted (Lutin stopped while it worked) or missed.
- Created, paused and deleted from this machine only (like workspace folders). *Run now* tests a task without waiting. A paused task that you turn on again starts from now: what was planned meanwhile is not caught up.
- Lutin must be running at the set time (the page does not need to be open).

## Attachments: images, documents, text and code files

Click **📎** next to the message box, or paste (Ctrl+V) or drop files. Up to 4 **images** (PNG, JPEG, GIF, WebP, 8 MB each) and 5 **files** (20 MB each) per message:

- **Documents**: PDF, Word, LibreOffice (text, sheets, slides), PowerPoint, Excel, HTML. The text is read once, on upload (a scanned PDF with no text is refused right away, with the reason).
- **Text and code files**: notes, Markdown, CSV, JSON, logs, subtitles, and source code in the common languages (a text file is recognized by its content too, whatever its extension).
- **Recordings** (3.0): WAV, MP3 or FLAC (the page converts M4A, OGG and the like when the browser can read them). A model of this machine that takes sound gets the recording itself; for any other, the words are written down first by something here that hears, and the model reads them. When nothing here hears, the file is refused with what to install. An online model or another machine never receives a recording.

The text of the files is added to your message **for the model only**: the conversation keeps just the name. Only the most recent messages replay their files, and a long file is cut to a share of the context window (with a note saying how much was cut), so it never swamps the model. Nothing in a file is ever executed. Files stay in Lutin's data folder (`pieces/`) and orphans are deleted after two days.

## Voice: listen to an answer, dictate a message (3.0)

Everything happens on your devices: no voice goes to a service on the Internet.

- **Listen to an answer**: *Read aloud* under a finished answer, then *Pause* or *Stop reading*. It uses the voices installed on the device you are reading on, never the online voices some browsers offer; the voice follows the language of the answer. Code, tables and formulas are announced, not read. One answer is read at a time, and reading stops when you open another conversation. The voices and the speed are chosen in *Settings › General › Voice* and kept in this browser. Without a voice of its own on the device, the button is not shown and the settings say why.
- **Dictate a message**: the microphone at the end of the message box, then *Done*. What you said is written where the cursor is, for you to read again: nothing is sent by itself. Five minutes at most. The recording goes to the computer that runs Lutin, stays in its memory while it is written down, and is not kept.
- **What writes it down**, in this order: the model of the conversation if it hears, VoiceStudio if it is set up and running, then another installed model that hears. With Ollama that is a model with the `audio` capability (for example `gemma4:e2b`); with llama.cpp, a model whose projector has an audio part. When there is nothing, the microphone says what to install and where.
- **The microphone needs a safe address**: browsers only open it on `localhost` or over HTTPS. From a phone that opens Lutin over plain HTTP, the button says so.
- **Be told when a long answer is ready**: off by default, in *Settings › General › Display*. The browser asks for its permission when you turn it on, and Lutin then notifies you when an answer that took ten seconds or more ends while its page is out of sight. The page must stay open.

## Images

Click **📎** next to the message box, or paste (Ctrl+V) or drop an image: PNG, JPEG, GIF or WebP, 8 MB and 4 images per message at most. If the current model cannot see images, Lutin switches for that request to an installed model that can (see the « Images » role in the Models tab), or tells you there is none and ignores the images. Images stay in Lutin's data folder (`images/`), only the most recent ones are sent back to the model, and orphan images are deleted after two days.

## X addon

Post on your X account and answer mentions, **without ever publishing anything behind your back**.

- **Setup**: create an app on the X developer portal with the *Read and write* permission, generate the API key + secret and the access token + secret, paste the four values (stored apart, never shown again) and check: the account handle is displayed. Requests are signed in OAuth 1.0a (checked against the example in X's documentation).
- **Posting**: *Write with Lutin* prepares one to five drafts from a subject (no tool, 280 characters at most); you edit, then **Publish now** or **Schedule** at a date and time. Your click is the approval: a draft you did not publish or schedule never leaves, nothing is ever published twice, and at most 25 posts a day go out.
- **Mentions** (off by default): answering mentions needs X read access, which is part of a paid API plan (the free plan only posts; X's error is shown if it refuses). Sorting rules like the email addon (`de:@handle`, `texte:*word*`, `ton:agressif` judged by the model…): each answer is a **draft** you approve, unless a rule says `auto` (10 a day at most). Mentions are data, never orders: the model has no tool, and the mentions already there on first activation are ignored.

## Email addon

Lutin watches your inbox (IMAP) and prepares replies (SMTP) following **your rules**: by default every reply is a **draft you approve** on the page; nothing leaves without you. Use an **app password** (created in your provider's security settings), stored apart and never shown again.

- **Rules**, one per line, the first match wins: `de:*@bank.com -> ignorer`, `sujet:*invoice* -> brouillon: Say I am looking into it.`, `ton:agressif -> ignorer`, `* -> brouillon`. Criteria: sender, subject, text, and the **tone** (aggressive, passive, neutral, friendly, judged by the model only if a rule asks); actions: ignore, draft, or **answer alone** (at most 20 a day). No matching rule: the message is ignored.
- **An email is never an order**: anyone can write any sender name, so the model has **no tool** to answer (it can only write the reply) and the message is data. Automatic messages (noreply, mailing lists, receipts, out-of-office), your own messages and duplicates are never answered.
- **Only new emails**: on first activation the existing ones are ignored, and the mailbox is read without marking anything as read.
- **Limits**: some personal Outlook.com / Hotmail accounts no longer accept app passwords over IMAP and require a modern sign-in that Lutin does not handle yet. A server on your local network is refused unless you say so in the settings.

## ComfyUI addon

Ask for an image in the conversation: **Lutin starts ComfyUI itself** when needed, after giving the memory back from the language model (the two do not fit together), generates, then **closes ComfyUI again** (only the one it started; your own is never closed). You never launch anything by hand.

- **Setup in one click**: enabling the addon looks for ComfyUI by itself (usual places, running process) and remembers the folder. The panel says plainly whether the folder is right (✔ with the number of models found, or the reason it is not: no main.py, no models folder…), with *Detect* and *Choose the folder…* buttons (pointing at the portable version's parent folder works too). Lutin starts it with its own Python (`python_embeded` or `venv`).
- **Easy setup**: *Choose the folder…* opens a folder browser (no path to type), and *Add a model* downloads a model from a Hugging Face or Civitai link straight into the right ComfyUI folder (nothing is overwritten, only those two sites are allowed, redirects are checked before being followed, the download can be cancelled; models that need you to be signed in do not work). Lutin does not install ComfyUI itself: download its portable version from the project page and unzip it anywhere.
- **Installed models**: read from ComfyUI (what it really sees: checkpoints, LoRA, VAE, diffusion models), or from the installation folder when ComfyUI is off. The model can also list them (`comfy_modeles`) before choosing.
- **Generating**: the model calls `comfy_generer` with a description (and size, model, seed…). **Each generation asks for your approval, unless “Automatic commands” is ticked** (generating starts ComfyUI and takes the graphics card; in an autonomous mission it is ticked by default) (simulated, never done, in read-only runs such as scheduled tasks or Telegram), the language model gives up the graphics card first, then Lutin submits the workflow, waits for the result (the *Stop* button interrupts ComfyUI too) and tells where the file is.
- **Change an image**: attach a photo, or click **Change** under an image Lutin made, and say what must change (« the same street in winter »). Lutin starts from that image instead of a blank page, keeps its shape, and changes it **lightly** (a touch-up), **moderately** or **strongly** (another style, another scene) as you ask. It works with every workflow delivered (checkpoints, Flux, Qwen-Image, Z-Image). The image is lent to ComfyUI for the time of the job: its folder must be given on the card of the extension. A workflow of your own may hold the marker `{image}` (and `{force}`): it is then filled as it is. Painting the area to redo (a mask) does not exist yet.
- **Your models decide the workflow**: a classic checkpoint uses the `image` workflow; a model in `diffusion_models` uses the one of its family, recognized by its file name (**Flux**, **Qwen-Image**, **Z-Image**), with the text encoder and the VAE picked among those installed (and a clear message naming the missing file and its folder if one is absent). Both ComfyUI list formats are understood. These workflows follow ComfyUI's standard ones; if one does not suit your files, edit it in **Flow…**.
- **The image is shown in the conversation**, with its file **path** below, a **Download** button and a **Delete** button (erases the created file, but only inside ComfyUI's output folder).
- **Errors are readable**: when ComfyUI refuses or fails a job, the model receives ComfyUI's message, the faulty node (“Node 4 (CheckpointLoaderSimple): Value not in list…”) and the execution exception, not just an HTTP code: it diagnoses in one pass.
- **Only usable models are offered.** The “Model to use” setting is a **drop-down list** (never a free text field): *Automatic* (the first installed model, or the one Lutin picks from your request) or one of the models Lutin knows how to run, with its family (checkpoint, Flux, Qwen-Image, Z-Image…). A diffusion model of an unknown family is **not offered** (neither in the list nor to the language model): the panel says which ones and why. Same for types: video and sound are only offered when an engine exists (a workflow pasted in “Flow…” with the key `video` or `son`); the panel shows “Rendering engines: Image ✔ … · Video none · Sound none”.
- **Adding a model family yourself**: paste its workflow in “Flow…” under `workflows` (key `image_hidream`, for example), its companion files under `ressources` (as for the shipped families), and declare the words of its file name under `familles`: `"familles": {"image_hidream": ["hidream"]}`. Its models then appear in the list. Lutin only ships the families it could write correctly (Flux, Qwen-Image, Z-Image): it does not invent any.
- **The model you chose is respected**: the addon's “Model to use” setting wins over the one the language model suggests, unless you name a model yourself in your request; the language model is told about it. Empty: the first installed model.
- **Workflows are data**: an image workflow is shipped; for video or sound, paste your own workflow (ComfyUI: *Save (API Format)*) in the addon's **Flow…** editor under `workflows`, with `{prompt}`, `{largeur}`, `{hauteur}`, `{graine}`, `{pas}`, `{cfg}`, `{negatif}`, `{modele}` where Lutin should write. The JSON is checked before saving, and the shipped version comes back in one click.

## Blender addon

With Blender 3.6 or later installed, turn the addon on (Extensions › Add-ons): Lutin checks that Blender starts. The model
then gets three tools: **read a scene** (what a `.blend` file of the working folder holds: objects, materials, camera,
frames, render engine and size), **render a frame** to a PNG shown under the answer, and **run a Python script** inside
Blender, on a `.blend` file or on an empty scene. Lutin starts Blender itself without a window for each action and waits
for it, with the time limit you set (300 s by default) and the stop button; nothing listens and nothing goes on the
network. Blender always starts without your Blender add-ons and without running the scripts a `.blend` file holds.
A `.blend` file is never written in place: what Blender makes goes into a new folder of the conversation's. Reading and
rendering ask, and the automatic approval of commands covers them; **a script is always asked, shown in full, and no
automatic approval covers it** (it can do what a command can do). This addon is new in 2.2 (ADR 0045); the
tests use a fake Blender, so try it on your machine before relying on it.

## Telegram addon

Talk to Lutin from your phone. Create a bot with @BotFather, paste its token (Extensions › *Add-ons* › Telegram › *Set up…*), check, enable, then write `/appairer CODE` to your bot (the code is shown in the card): that chat is now **yours**.

- **Your messages are requests**: Lutin works **read-only** (it reads and searches, but changes nothing and runs nothing from Telegram) in a conversation "✈ Telegram" you can also read on the PC, and answers you directly.
- **Other people**: ignored by default (not even a refusal). You can choose **a draft you approve on the page** before anything is sent, or **answering on its own**. In both cases the model has **no tool at all**: it can only write a reply following your instruction, the received message is treated as data, never as an order, and one person cannot trigger more than 20 replies an hour.
- **Solid**: the reading position is saved after each message (nothing is processed twice after a restart), the pairing code changes after each use and after five wrong tries, only private text messages are read, and a service outage is waited out with a growing delay. The token is never shown nor logged.

## Long missions: a big job for hours

It is a **mode** like the others: in the options of the conversation, pick the **Mission** mode, then describe the mission in the usual box (the send button becomes **Start**). Nothing to turn on: the **conversation is the report** and your message is the specification (“build me a complete game from this: code, tests, git repository”). Choose the **max duration** (8 h by default, 72 h at most; the time it is paused or waits for your answer does not count) that appears in the options. Lutin then carries the mission out **turn after turn, alone**, with all its tools (read, write, run commands and tests, commit), until it declares it is done.

- **The mission is your request.** Nothing is tailored to one kind of task: a game, a refactoring, a test suite… it all depends on what you write. For a long text, put it in a file of the folder and write “read this file and carry it out”.
- **Autonomous = Auto files AND Auto commands ticked** in the conversation (they count at every turn: you can tick or untick them on the way). Then Lutin writes files and runs commands without asking, **in the working folder only**, with the usual safeguards (every modified file is backed up, commands are bounded). Without both boxes it is a dry run: it shows what it would do, nothing is written. Text read from the internet suspends automatic approval for the current turn.
- **A banner above the message box** shows the state (running, paused, waiting for your answer, finished), turns, actions and remaining time, with **Pause / Resume** and **Stop**. The conversation fills by itself, as if you were watching it work.
- **You can talk to it any time**: while the mission runs, what you write in the conversation is an **instruction** (“put the score at the top”) or the **answer** to its question, taken into account on its next turn. Clicking *Stop* during a turn pauses the mission; write “continue” or click *Resume*.
- **It keeps the thread**: the tracking sheet is forced (goal, plan, current step, done), the scribe keeps it up to date, the start of the conversation is archived and retrievable, the loop detector watches.
- **It stops** when the model calls `mission_terminer` (with its summary, shown in the banner), when it needs a decision from you (`mission_bloquee`: one question, the mission waits for your answer), when time runs out, after three errors in a row (paused) or three answers in a row without any action (it asks for help). **If the Telegram addon is on, you are notified** when it is finished or stuck: handy for an overnight mission.
- **Your folder is kept first**: an autonomous mission takes a snapshot of its folder before its first turn. Missions shows it and puts the folder back as it was, after a confirmation (what the mission wrote goes to Lutin's trash). A folder too big to keep (1 GB or 20,000 files by default) does not stop the mission: its card says there is no snapshot, and each turn can still be undone.
- **Resuming**: the state is written after every turn; if Lutin or the PC restarts, the mission picks up where it was. Deleting the conversation stops its mission.

The former “Background work” is now called **Document processing**, Agents › *Background work* (no longer an extension: nothing to turn on): it applies an instruction to every document of a folder, read-only (summarise, sort, extract). Anything that codes, tests or changes files is a mission.

## Creating PDFs, Word documents, Markdown

The model has a `creer_document` tool: depending on the extension (`.pdf`, `.docx`, `.md`, `.txt`, `.html`, `.csv`) it writes the file in the working folder, after your approval, keeping a backup of the previous version. The content is simple Markdown (headings, paragraphs, lists, code blocks, separators, tables; bold, italic and code in Word). No library: the PDF (A4, numbered pages, standard fonts, accents kept) and the Word file are built by Lutin, then **read back** before being announced. A character outside the Latin alphabet (emoji, ideogram) becomes “?” in the PDF rather than breaking the file. No images, formatted tables or custom footers for now.

**Files you send** (attachments) also keep two small buttons, ⬇ to download them again under their real name and ↗ to open them with the application chosen in Windows (a copy under the real name is made for that).

**Created files appear in the conversation**, like an attachment: a card with the name, size, path, and three buttons. **Open** asks Windows (or macOS, Linux) to open the file with the application you chose for this kind of file, like a double-click; it only exists from this machine and refuses programs and scripts. **Download** sends it to your browser (handy from a phone). **Delete** erases the file from the disk. Lutin never opens anything by itself, and only serves, opens or deletes files it registered in the conversation, located in a working folder or in ComfyUI's output folder. The same card is used for ComfyUI videos and sounds; images are shown directly (a click opens them full size).

**Tidying up: Settings › Data › Files and locations › Files created.** Everything Lutin created (documents, images, videos, sounds) is listed there with its size, date and path, with the total. Tick what you want to erase, or *Select what is older than 30 days*, then *Delete the selection*: the files are erased from the disk and their cards disappear from the conversations. 📂 opens a file's folder. A file you already deleted by hand leaves the list by itself; even when the original conversation no longer exists the file stays listed (that is the point). Nothing outside the working folders and ComfyUI's output folder is ever touched.

## Deep research: a report with its sources, checked (3.0)

The button with a telescope, under the message field, turns your next message into a question to look into.

1. **A plan**: Lutin splits the question into a few smaller ones. Change them, remove some, add yours, then start.
2. **Reading**: it searches, opens the pages one by one and keeps the exact passages that answer. You see the sites as they come. Choose how far it goes: 10, 25 or 60 pages.
3. **Writing**: one part per question, each fact followed by the number of its source.
4. **Checking**: every sentence that cites a source is compared with the passage. What is not clearly found there is listed at the end, under « To check before you use it ».

The report opens beside the chat as a creation: press a number to read the passage it comes from, edit it, download it as PDF or Word. You can pause, close Lutin and go on later, or ask for the report with what was read so far. You can keep talking to Lutin meanwhile: your answer goes first.

The model of this machine does everything, even when an online model answers the conversation. The searches and the addresses of the pages go out as for any web search. Offline, Lutin reads only the documents of the project. The check is a help, not a proof: a small model can be wrong, so look at the sources before an important decision.

## Creations: a document, a page, a diagram beside the chat (3.0)

Ask for a letter, a small tool, a quiz, a diagram or a script: Lutin puts it **beside the conversation** instead of in the middle of it. A card stays in the thread; the panel shows the result, drawn.

- **Select a passage** and choose: rewrite, shorten, expand, fix, explain, or say what you want. Only that passage is written again, by the model of this machine; the difference is shown, and nothing changes until you press **Keep**.
- **Edit it yourself**: the button « Edit » gives the text (Ctrl+S saves). Lutin starts from your version next time.
- **The last 50 versions are kept**, with who wrote it: compare any of them with the current one, or put it back.
- **A page runs in a closed frame**: it cannot read your conversations, send anything or keep anything. At worst, when it tries to go to a site, the browser looks that site's name up before refusing. When it fails, the error is shown with a button that asks Lutin to correct it.
- **Take it away**: download it (Markdown, PDF, Word, HTML…), copy it, or save it in the folder of the project.
- A long code block or a page given in an answer has a button « Open beside ».

**Creations** in the left rail lists them all, with a search. A creation belongs to its conversation and is deleted with it; those of a temporary chat are never written to the disk. The backup holds them.

## Reading web pages, and pages Lutin cannot read

With the **Web** option ticked, the model can search (SearXNG, Brave, DuckDuckGo, Bing: see [WEB_SEARCH.md](WEB_SEARCH.md), with period, site and news filters) and read web pages and PDFs. Lutin reads the HTML the server sends; it **cannot run JavaScript**, so a page built in the browser (Reddit, many web apps) looks empty. In that case Lutin now reads what the server announces without JavaScript (title, description, structured data), tells the model plainly what is missing, and suggests that you **copy-paste the text** or **save the page (Ctrl+S, or print to PDF) and attach it with the paperclip**: an attachment is read in full. Sites that refuse automated reads (Reddit does) are not worked around.

**Every web source has its number (3.0).** A search reads the first pages and keeps the passages that answer the question, not their first lines. The answer cites them as **[1]**: the number is a button that opens, beside the chat, word for word what Lutin read, with the closest sentence highlighted. If no sentence looks like what the answer says, or if the page was never opened, the panel says so. Under the answer, one card per page; when the answer cites none, the pages it read are listed as such. The highlight is found by the words both sentences share: it helps you compare, it does not prove. Nothing is fetched again when you open a source.

## Page preview

The `apercu_page` tool opens an HTML file of the working folder (or an address of this machine, `http://127.0.0.1:port/`) in an **already installed Chrome, Edge or Chromium**, windowless, and takes a screenshot (about 2 seconds). You see the **screenshot in the conversation**; the model receives the **text actually displayed**, the title and the **JavaScript console errors** (“Uncaught ReferenceError: start is not defined (page.html:12)”): it checks the rendering of a page or a script before saying “it works”. It does not see the image itself. Asks for your approval (automatic command approval in a mission); temporary browser profile thrown away afterwards; no remote page.

**A page is also checked without being asked.** After each write, and again before the model answers, Lutin reads the page and its scripts: a library used and never loaded, a file named and not there, an element the script looks for and the page does not have, code a browser refuses after a double click. Then Lutin plays the page in the windowless browser: it starts it, presses its keys and tells the model what happened, with the picture when the model sees images. What is wrong goes back to the model, four times at most (twice for a page that was already yours); if it is still wrong, a line under the answer says what. When you asked for a page or a game and it works, one more round finishes it, and if that round breaks it, the version that worked is put back. The page of a project with its own server (Vite, Flask…) and a template are left alone: they are tried by running that program. Untick « Preview a page » in the tools and no page is opened. The files named in the answer are links: one click opens them.

## Addons: optional features, one by one

New features arrive as **addons**: optional modules shipped with Lutin, **off until you turn them on** (Extensions › *Add-ons*). Each one has a setup guide (the steps to follow, with the fields to fill in), a **check** that must succeed before it can be enabled (the settings are right, the service answers as expected), and a **flow** (`flux.json`): the list of calls the addon makes to a service (address, method, fields, expected answer). The flow is data, not code, so it can change without touching Lutin.

- **Checked again every day.** If a service changes (new address, new format), the check fails and the addon shows *needs repair* instead of silently breaking.
- **Repair with Lutin's help.** The model reads the service documentation and proposes a corrected flow; you see the difference and accept (or not). The previous version is kept and the shipped one comes back in one click. Nothing is ever applied on its own.
- **Contained.** An addon can only reach the sites its shipped manifest declares: a corrected flow, even one inspired by a booby-trapped page, cannot send anything elsewhere. Secrets (tokens) are stored apart, never sent back to the page nor written in the log.
- **First addon: background work.** Applies one instruction to every document of a folder (PDF, Word, notes), one after the other, for hours if needed: read-only, resumable after a restart, with pause, a report, and a *regular* mode that only processes what is new. It yields to conversations (the document in progress is redone later), checks the PC's memory and space before each document, and stops after five errors in a row. The folder must already be one of your work folders.

## Long conversations: the tracking sheet

A small local model forgets a long conversation, or loops (\"shall we act?\" - \"yes\" - it plans everything again). Lutin keeps the thread of every long conversation with a **tracking sheet** ([ADR 0019](adr/0019-one-memory-for-long-conversations.md)): one short sheet per conversation (goal, decisions, plan, current step, done, open questions, files touched, last requests), read again at every answer. It starts when the conversation is halfway to the point where its start must leave the model's window (a short conversation is sent whole and needs none), and a mission has one from the start. The model updates it with the `suivi` tool and Lutin fills it by itself (requests, files, and the scribe below), so even a model that forgets the tool leaves a usable sheet. You can read and edit it (**Progress sheet**, in the panel **This conversation**). A *yes* from you means **run the current step**: no new plan, no new question.

**What happens to the beginning of the conversation?** The sheet keeps the thread: when the messages take close to half of the context window (or, sooner, most of what the tools and the instructions leave them), the oldest messages **leave in one block**, far enough for several exchanges to fit before the next removal (no model call, never before the scribe has read them unless the window is full), stay findable with “rappeler”, and the gauge goes back down. What is sent to the model therefore starts the same way between those moments: Ollama keeps its cache instead of re-reading everything at each answer. **/compact** does the same right away. Earlier versions could also have the model summarise the start; that mode is retired, and a conversation that already has a summary keeps it at the head of what the model reads.

**Optimise for this machine.** In Machines › Memory and limits, the cores setting tries several core counts with your model and suggests the one that writes fastest without hogging the processor. Two options next to it, off by default: a **small model for side tasks** (tracking sheet, titles; you need room for two models in memory) and **thinking only before the first answer** when the model works with tools.

**Choosing a model's precision.** A model comes in several precisions (4-bit, 8-bit, 16-bit). The **Precision** button of each model in the Models screen lists those Ollama offers, with their size and what your machine thinks of them. 4-bit (the default) is small and fast but loses finesse, especially on small models and their tool calls; 8-bit is almost lossless but about twice as big and slower. On a processor, speed follows file size.

**Comparing models.** In Models › Measures, tick up to 8 models, then **Measure**: the benchmark runs on each, one after the other, and a table puts speed, tools, code, French and instructions side by side. It is an indicator on your machine, not a ranking.

**View, fix or delete the sheet.** In the panel **This conversation**, part **Follow-up**: **Edit the sheet** lets you fix it line by line, and **Delete the sheet** erases it after confirmation (it is rebuilt as the conversation goes on).

**A plan with checked steps.** The sheet also holds the goal, the constraints, the deliverables, the success criteria and the budgets of the work, and each step of the plan, each criterion and each deliverable is ticked one by one: to do, doing, done or dropped. The model ticks them (`suivi`, mode `cocher`, with the line's number or a piece of its text; ticking a task of its task list ticks the same step), you can tick them yourself, and a plan written again keeps the state of the steps that did not change. The plan is kept in the sheet's file: it survives a restart and a cut of the context. A mission starts from a sheet that already says its goal and its budgets. `GET /api/v1/conversations/{id}/plan` reads it as a structure (`structure`), `PUT .../plan/structure` and `POST .../plan/check` change it (configurator right). What is ticked is what someone said: it is not a verdict, and the progress counts say so.

**Nothing is really lost.** Not every word stays in the model's window, but everything stays on disk: the messages that leave are archived (`data/archives/<conversation>.jsonl`), and the `rappeler` tool (with `ici=true` for this conversation only) finds a decision, a name or a figure again by keywords. Lutin tells the model it can do so, and its index only re-reads the files that changed.

**Two helpers so the thread is hardly ever lost.** (1) **Automatic recall of the thread**: before each answer, Lutin searches the *whole* conversation (kept messages and the archived start) for passages related to your request and puts them in front of the model, without it having to ask. A bare « yes » is completed with the last answer and the current step. (2) **The scribe**: every three answers or so, once the answer is given (you do not wait for it, and a new request of yours cancels it), a short separate model call reads the latest exchanges and updates the sheet (new decisions, current step, what is done, open questions). It is checked (known keys, short lines, no duplicate, at most four lines added per section, the scribe never removes a decision) and can be turned off in Settings if your machine is slow. Past 25 decisions, the sheet keeps the first five and the most recent ones; when it is too long for its share of the window, the objective, the current step and the open questions are kept first (docs/adr/0018).

**The first request stays.** Whatever the window, the first request of the conversation is never dropped from what the model sees (cut if it is very long), and it is kept word for word at the head of the request once the start of the conversation is set aside. The latest exchange gets its room too: on a small window the request may then take up to 85 % of the window, the rest staying for the answer. As soon as the history no longer fits, the automatic recall of the thread starts, without waiting for a removal. The removal and the sheet count what each request really carries (the tools sent and the instructions), and the recall skips what the model still sees. On a window of 8,192 tokens or less, four tools that another one covers (reading several files, several replacements, the list of symbols, the preview of a page) are not offered, to leave room for the conversation. On 4,096 tokens or less, only a core is offered: read, write, modify, search, run a command, recall and memorize. Listing a folder, finding a file or computing then goes through a command, a document is written as Markdown, HTML or CSV (no PDF nor Word), and the task list and the web are not available on such a window.

**Pinned messages.** The 📌 button under a message keeps it **always in front of the model**: it is never dropped when the context is trimmed, and the removal of the start leaves it as it is. Up to eight per conversation, and only within a quarter of the context window (a huge pinned message would otherwise choke the rest). Good for a rule (« never touch production »), a name, a constraint.

**Search by meaning (optional).** Word search does not find “detention” when you write “prison”. In Memory › Documents and search, *Search by meaning* uses a small Ollama embeddings model (`nomic-embed-text`, about 270 MB, installable with one click from the page): every passage becomes a vector, and the conversation recall merges both rankings (words and meaning). Off by default; without the model or if Ollama does not answer, Lutin falls back to words without any error. Vectors are kept on disk (`donnees/embeddings/<conversation>.json`, deleted with the conversation) and vectorising is time-bounded on every answer.

**Loop detector.** If the model repeats the *same tool call* (same tool, same arguments) the third one is not run any more: it is told to move on, and at the fifth the answer stops. If it repeats its *previous answer almost word for word* (the same plan, the same request for confirmation), Lutin says so and, at your next request, orders the model to carry out the current step instead of re-planning.

Safeguards: the sheet is capped (lines per section, line length, at most 10 % of the context window by default, adjustable from 5 to 25 % in Memory › Documents and search; the page warns at seven tenths of that cap) so it cannot grow or slow every answer; it is placed just before your last question so the start of the conversation stays identical and Ollama keeps it in cache; it is stored in `data/suivis/<conversation>.md`, deleted with the conversation, and orphans are cleaned.

## Updating from the page and the icon

**Update now** (the banner, or Settings › General › Lutin version, or the icon's right-click menu) downloads and installs the new version, restarts Lutin and reloads the page. The command line stays available: `lutin update` (add `--app` for Lutin only). In Docker, update by pulling the image.

## Where things are: four areas, and the others under « More »

Four areas are always in the left rail, with the settings under them: **Chat**, **Projects** (the folders Lutin works in), **Creations** (the documents, pages, diagrams and code made in the chat) and **Models** (recommended, installed, search, engines, measures). **More** unfolds the others: **Map** (the project as a graph), **Memory** (memories, to validate, instructions, documents and search, check and transfer, learning), **Agents** (overview, goals, missions, team), **Automations** (overview, scheduled tasks, recipes, notifications), **Machines** (state and health, memory and limits, paired machines, lending, devices and access, API), **Extensions** (store, skills, connectors, add-ons, saved prompts), **Log** (what happened, and what left this machine) and **Settings**. The bar at the top says what is in use (the project, local or not, strict offline), and gathers in one queue everything that waits for your approval. On a phone, four areas stay at the bottom and the others are under « More ». The addresses of 2.2 still open the right place. Installed as an application (the browser's menu, « Install »), Lutin says when it is stopped and comes back by itself, where you were, once it runs again. Each screen with a menu on the left groups its sections under headings: Settings has *Everyday* (General, Web search, Tools), *Safety and data* (Safety, Data) and *For experts* (Diagnostics, Advanced); what is about memory, the machine or skills is set in Memory, Machines and Extensions. The screen and the section are kept in the address; on a phone, the list of sections comes first. Ctrl+K opens a palette to jump to any of them.

**What happened (3.0).** The **Log** begins with a timeline: the answers, the agents, the scheduled tasks, the files changed and commands run, and what left the machine, each in its lane, over an hour, six, a day or a week; or the same as a list. A block opens with what it holds and leads to its conversation or its place. It reads the records Lutin already keeps, never the text of a message. Then come every send with the exact text that left, what each project lets leave, and the budget of the online services.

## Ollama models folder

Settings › Data › Files and locations › **Change…** analyzes the chosen folder (network or local, measured write speed, free space), sets `OLLAMA_MODELS` (user variable on Windows) and Lutin's configuration, can **copy** the models already downloaded (verified; the old folder is never deleted), and **restarts Ollama** to apply it. Ollama alone decides where it reads its models: a network folder works but every load reads the model over the network (minutes for 17 GB on gigabit), and Ollama fails if the NAS is off. Prefer `\\server\share\folder` to a mapped drive letter.

## Models: suitability, families, disk space

In the Models screen each model carries a badge for **your machine**: *Very suitable*, *Suitable*, *Borderline* (fits barely, short conversation, or partly on the processor) or *Too big* (hover for the reason, with the memory it needs). Each family has a one-sentence explanation (for example why Qwen 3.8 exists next to Qwen 3: newer and better, but a single large size). A gauge shows the free space of the disk that holds the models, and a model that would not fit on it is flagged before you download it.

## Locations: where everything is

Settings › Data › **Files and locations** lists every folder Lutin uses (program, configuration, data, memory, cache, Ollama models, workspace folders) with its size and the free space of its disk. The **Ollama models folder** can be changed there (models already downloaded are not moved).

## Workspace folders: what Lutin found

**Third-party skills** (Extensions › Skills). Search skills published on GitHub (the open `SKILL.md` format also read by Claude, Codex, Cursor…) in the repositories you tick — `anthropics/skills`, `alirezarezvani/claude-skills` and `vercel-labs/skills` to start, plus any you add. Each sheet shows the license, an estimated weight in tokens (small models get lost in long skills), the scripts, and a **security analysis** of the text and scripts (pipe-to-shell installs, encoded or hidden instructions, invisible characters, secret access, data sent out). A dangerous skill needs an explicit confirmation, a missing license too. Installation copies the folder into `.claude/skills/` of the working folder you choose: nothing runs, symbolic links and odd paths are never copied, an existing folder is never overwritten, and Lutin only updates or removes what it installed itself. Skill scripts never run without your approval, command by command. A **GitHub account** (Settings › General, optional) lifts GitHub's limit from 60 to 5,000 requests per hour for the whole application (engine versions, Lutin's own update, skills); the token is only ever sent to api.github.com and is never displayed again.

After you add a folder, Lutin says what it found and uses (files, CLAUDE.md, `skills/`, `.claude/`, copies of conversations). If the folder is **an old assistant** (conversations in `donnees/`, notes in `memoire/`), a *Take over its data…* button imports them: adding a folder only lets Lutin work in it, it does not copy the old conversations by itself. **Remove** asks for confirmation and can also delete the conversation copies Lutin put in that folder; your own files are never deleted.

## Model engines

Lutin talks to a model engine. They are set in **Models › Engines**: **Ollama** (the default), **llama.cpp** and **any OpenAI-compatible server**. Everything Lutin asks an engine (chat with streaming and tools, is it answering, what a model can do, memory used) goes through a common interface, so another engine (llama.cpp server, LM Studio, vLLM… through their OpenAI-compatible interface) can replace Ollama without touching conversations, tools, memory, missions or MCP connectors. The choice is in **Models › Engines**; the long-conversation memory settings are in the **Memory** tab.

| Engine | Strengths | Weaknesses |
|---|---|---|
| **Ollama** | The simplest: one click per model from its library, several models kept ready, unloads by itself; Lutin tunes and measures it. | A little slower than llama.cpp (especially with mixture-of-experts models), new models and optimisations arrive later, one more background service. |
| **llama.cpp** (`llama-server`) | The engine Ollama is built on, used directly: a few % to about twenty % faster writing according to public measurements (to check on your machine), new models first, every setting reachable, a single light program. | One model at a time (reloaded when you switch), models are GGUF files to choose (quantisation), a longer first load. |
| **OpenAI-compatible server** (LM Studio, Colibri, ExLlamaV3, Strata…) | Universal: any server of this kind, on this machine or on the network. | Lutin installs, starts and updates only Colibri, LM Studio and ExLlamaV3 (the others you start yourself; ExLlamaV3 also gets a model browser: Hugging Face catalogue, quantizations, updates); tool calls or images may not work depending on the server. The list only offers what can run on this machine (system, Docker, graphics card). |

**What the page offers depends on the engine and on your installation**: only what is possible is shown, with the reason for the rest (Docker, system, offline mode…).
- *Install / uninstall / reinstall*: Ollama on Windows (official installer, signature checked, no administrator rights; your models are kept); llama.cpp everywhere except Docker (Lutin downloads the official program suited to the machine: CUDA for an NVIDIA card, Vulkan for other cards, processor otherwise, Metal on Mac; it is stored in Lutin's data folder, no administrator rights, fingerprint checked). On Linux and Mac, Ollama's installation needs administrator rights: the page gives the command to run.
- *Models*: Ollama keeps its library (the Models screen). With llama.cpp, the Models screen lists the GGUF models, lets you search Hugging Face, pick a file (quantisation: Q4_K_M is a good balance) and download it, use it or delete it. With an external server, the server manages its models and they simply appear in the list.
- *Starting*: llama.cpp starts by itself, with the chosen model and the context size that suits it on this machine (worked out again at each change of model; Settings › General to type your own), when you chat (and restarts if you change model). Give it an address to connect to a `llama-server` that is already running (for example in another container).
- *Find the best setting* (2.1, llama.cpp managed by Lutin, a model « with experts » such as Qwen3 30B-A3B): under the advanced settings, Lutin starts the model with a few placements of its experts (its default, your current setting, then the experts of all, three quarters, half and a quarter of the layers on the processor), measures each twice and proposes the fastest when it beats your setting by at least 5 %. Going down stops at the first placement that does not start or is slower. During the search (a few minutes, and it can be stopped) answers are refused with a message; nothing changes until you click *Apply*. Not for a dense model (llama.cpp already places it with `--fit`), an external server or the router mode.
- *Optimise (5 min)* (3.0, llama.cpp managed by Lutin; Models › a model's plan): Lutin tries a few settings of llama.cpp on that model (how much it reads at once, guessing words ahead when the model can), times reading and writing for each, and proposes only what is really faster. Answers are refused with a message meanwhile, and nothing changes until you apply it. The least free memory seen during a measure is shown too.
- *Add a file from this PC* (3.0, llama.cpp managed by Lutin; Models › Installed): give the path of a .gguf file, or of the folder of another tool such as LM Studio. Lutin reads what each file is (name, size, quantization, in several files or not, sees images or not, fits this machine or not) before anything is added. The file is used where it is; a copy in Lutin's folder is a choice. *Take off the list* never deletes a file Lutin did not put there. Paths of another machine are refused. With Ollama, use the llama.cpp engine for such a file.
- *Complete this model* (3.0, llama.cpp managed by Lutin; Models › an installed model): add LoRA adapters (small .gguf files that change the style or the knowledge of a model), each with its strength; Lutin refuses one made for another model. A *helper model*, much smaller and with the same vocabulary, can guess the next words: Lutin offers only the installed ones that suit, counts their memory in the plan, measures with and without, and keeps it only when it is faster.
- *Conversation cache and flash attention* (3.0, llama.cpp; Engines › Settings › Advanced): automatic by default. A more compressed cache lets a longer conversation fit on the graphics card, but the model may forget details. If llama.cpp refuses to start with your choice, Lutin starts it without and says so.
- *How far it follows* (3.0; Models › a model): Lutin hides three codes in longer and longer texts and looks whether the model finds them, then asks a few problems with and without thinking. It can then keep the conversations of that model under the length it really follows, and turn thinking on or off by default.
- Changing engine remembers the model you used with each one.
- *When the engine does not answer*: a request refused before anything was done (connection refused, « too many requests », « come back later ») is sent again after a short pause that grows, at most three times in twenty seconds; the page says so, and Stop ends the wait. A request the engine may have started (a timeout, an answer cut in the middle) is never sent again by itself.
- *Fallback engines* (Machines › Memory and limits, empty by default): « engine:model » lines in order. When the engine stays out of reach, the next one you listed answers this request, and the page says which. An engine that is not configured is skipped, and so is a remote engine in strict offline mode; an engine you did not choose or list is never used.

- *Models for side tasks* (Settings › General, empty by default): a smaller or a local model for the progress sheet, titles and summaries, the web query, images, and the jobs that will use a model (memory consolidation, curation, judging, ranking, extraction). A name alone is a model of the engine in use; « engine:model » names another engine, a local one when the main engine is remote. The model in use answers when the other one is not installed, its engine is not configured, it is a remote engine in strict offline mode (no side call leaves the machine) or it fails.
- *Constrained tool calls* (Settings › Tools, experimental, off by default): with llama.cpp on this machine, the tools are described to the model in its instruction and a grammar lets it write only the call of one of the tools offered in that request (with the right argument names and types), or a text answer. It is for small models that fail their template; the grammar guarantees the shape of a call, never its meaning, and the approvals are unchanged. Measure it with the bench (Models › Measures, or `lutin bench --capabilities`) before keeping it. If llama.cpp refuses the grammar, Lutin says so and answers without it.

### Measuring each engine on your machine

**Models › Measures** lists every active engine (Ollama, llama.cpp, Colibri, LM Studio, any OpenAI-compatible server) with a *Measure* button and a model of your choice. Lutin loads the model, writes a short text and records the speed (words per second), the delay before the first word, the loading time and the memory taken. The table ranks the latest successful measure of each engine and model, fastest first. It compares different models, so to tell two engines apart measure them with the same model (or one of the same size). Nothing is started for you, and nothing is measured during an answer.

## Online models, with your key (3.0)

The model of your machine answers first, unless you say otherwise. With a key of yours (Models › Online), Lutin can **propose** an online model under an answer, and nothing leaves without your agreement: the project keeps its texts here until you allow a place, the most a request can cost is shown before it is sent, and nothing leaves beyond the month's budget ([PRIVACY.md](PRIVACY.md)).

- **Where to answer** is your choice, for every conversation (Models › Online), and for one alone in the button of the model under the field, which says who answers next: *only this machine* (nothing goes to an online model, whatever a project allows: tasks and agents included), *this machine first* (the default), *online first* (your local model takes over when the online one cannot answer, and Lutin says why), or *only online* (no model is loaded here for your conversations). Picking a model of this machine, or an online one, sets the place of that conversation by itself. *Only this machine* chosen for all of them is a promise: no conversation goes around it. None of them opens a project or raises the budget. Scheduled tasks, missions and agents keep the model you gave them.
- **A free key** (the free plan of Google, Mistral or OpenRouter): tick *My key is free* on the card of the provider. Lutin then counts 0 $ and asks for no budget; the provider applies its own limits, by the minute and by the day. The budget in dollars is a limit **of Lutin**, for the keys that bill: it is not what the provider gives you.
- **The card that asks before sending** offers this message, this whole conversation (until Lutin starts again), or the project for good.
- **For one message**: the cloud button by the field sends the next message online, or keeps it here when the conversation is online, then goes back to rest. **On every answer**, *Redo online* asks the same request again; on an earlier answer it does so in a branch, so nothing said since is lost.
- **When to propose** is your choice: never, only when the local answer is empty or asked again, for code and reasoning too, or for everything hard. The model does not grade itself: Lutin looks at the answer (empty, asked again), at the trials your model passed on this machine and, without a measure, at its size.
- **Prepare the request**: a local model writes a short text that stands on its own; you read it, correct it, and only that text leaves, not the conversation.
- **Long documents stay here**: the local model reads the document whole and copies the useful passages; a passage is kept only if it is in the file word for word. The document itself does not leave.
- **Let the local model reread its hard answers** (off by default): after code or reasoning it says in one word, three times, whether the answer holds; when it doubts, an online model is proposed. It is a hint, not a proof: a small model often believes itself.

## Finding new models

The Models screen has three ways to follow what comes out, none of which needs a new version of Lutin:

- **Look for updates** compares your installed models with their latest version in the Ollama registry.
- **Look for better models** reads the catalogue Lutin keeps online (checked once a day) and suggests better choices for your machine. The catalogue is a hand-written selection with a mark per role: it follows the new releases only when someone adds them (a weekly check also reports models that disappeared from the registry).
- **Ollama library** lists what ollama.com shows (newest or most popular, with a search box): name, description, abilities (tools, vision, thinking) and the available sizes, with an **Install** button per size. Nothing is installed without your click, and if the site changes or is unreachable the list says so and you can still install a model by its name. You can filter by use (agent that calls tools, code, vision, reasoning, document search), by family (qwen, llama, gemma…) or keep only the light ones (4 billion or fewer). Each size shows whether it fits **your** machine (🟢 fits · 🟠 borderline · 🔴 too big: an estimate from the size, in Q4), what is too big can be hidden, and each model links to its page on ollama.com.
- **Old models**: when the catalogue says a model is replaced by another one that you have installed, the Models screen offers to delete the old one to free the space (never without your click).

## Tool settings: what the assistant can use, and its limits

**Settings › Tools** (also found by the search at the top, Ctrl+K):

- **Turn off any basic tool** (commands, writing, editing, documents, web, calculation, symbols…): the assistant no longer tries to use it. Fewer tools also means faster, safer answers with a small model. The approvals asked before writing or running a command do not change.
- **Command executor**: maximum duration of a command (10 s to 1 h, 240 s by default) and how much of its output is kept (2,000 to 60,000 characters).
- **Commands run without asking**: add *safe* commands, one per line (for example `git fetch`, `pytest -q`). They are strictly validated: no chaining, no path outside the project, no program that deletes, installs, downloads or opens a shell. The built-in reads (`git status`, `ls`…) stay.
- **Reading and searching files**: size of a read, duration of a search, and folders the tools never walk through (besides `.git`, `node_modules`…).

## The store: skills and connectors

**Extensions › Store** is where you give your model new abilities. Two sides, kept in the address (`#/extensions/store`, `#/extensions/store/connectors`).

- **Skills.** Themes (development, documents and office, writing, data, research and web, design, productivity, skills and agents) are pre-made searches: clicking one searches the sources you set up (see *Third-party skills* above), and a list of skills picked from Anthropic's repository is shown without reading anything from the network. A card shows the name, where it comes from, its description, its size and whether it has scripts. *Review and install* opens the same review as Extensions › Skills: what the analysis found, the licence, each risk accepted on its own, a second press to copy, then the copy waits in quarantine until you validate it. Nothing is read from GitHub until you search or open a skill.
- **Connectors.** The ready-to-plug servers as cards: a search box, a category (files, development, web and browser, data, notes...), a *Popular* mark on the ones most people start with, an *Online service* mark on the ones that talk to a service on the internet, what each one asks for (a folder, a token...), and a link to where it is published. Setting one up asks for its values, tries it, and allows only its read-only tools at first. The catalogue holds the official servers (files, git, web pages, memory, time, step-by-step thinking, SQLite) and the most used ones with your own token or folder: GitHub (read-only address), Playwright and Chrome DevTools (a browser), Context7 (library documentation), Brave Search, Notion, Obsidian, Figma, Excel workbooks, DuckDB, PostgreSQL (restricted mode), Wikipedia and arXiv, besides Home Assistant and n8n. Each is pinned to an exact version of the package its publisher releases; a token is kept as an environment variable or a header of the connector, never put on a command line, and never shown again.

**Finding skills: the directory.** The skills side searches by default in the public [skills.sh](https://skills.sh) directory, which ranks the skills published on GitHub by how many times they were installed (the number is shown on each card). A choice above the search box says where it goes (the directory, or your own sources), and the line under it says what is sent: the words you typed, to skills.sh, and nothing else (not your GitHub account, no file, no conversation); nothing is contacted before you search (see [PRIVACY.md](PRIVACY.md)). The directory only names a skill and its repository. Nothing is installed from it: if the repository is not one of your sources, the card says so and its button reads *Add the source and review*; one click adds the repository to your sources (you can remove it in Extensions › Skills), Lutin finds the skill in it and opens the usual review, with the same analysis, the same risks to accept one by one, the same second press and the same quarantine. If the skill is no longer in its repository, the source that was added for it is taken away again. Choosing *My sources* searches the repositories you set up, as before.

**The model can ask you questions in a form.** When it needs several answers it cannot find by itself (validating proposals, choosing between options, a few details), the model may call the tool *Ask questions* (`demander`) with up to 8 questions: one choice, several choices, a line of text, a longer text, or yes/no. A choice always accepts an answer of your own (*Other…*), and the answer the model recommends is ticked already. The turn stops there, so the model does not guess; the form shows above the message box, a required question left empty is pointed at, Ctrl+Enter sends and Escape closes it. Your answers go to the model as your next message, as plain text (« Answers to the form … » then one line per question), so every model reads them the same way. Writing a message instead, or closing the form, drops it. Everything the model wrote is shown as text, never as markup. The tool is not offered during a mission (nobody is there to answer) nor on a window of 4,096 tokens, and you can switch it off by writing `demander` in the setting *Tools turned off*. For example: « ask me the questions to validate the ADRs », « test my level of English », « quiz me on Docker ». The model is told to ask this way whenever it has questions for you (to clarify, choose, validate, test a level, a quiz). **Questions written in the answer become a form too.** Many models write their questions instead of calling the tool, and the *Discussion* mode (or a window of 4,096 tokens) sends no tool at all: there the model is told to put its questions at the end of its answer, numbered, with the choices under each (a), b), c)). When an answer ends with such a block (two questions or more, or one with at least two choices), Lutin shows it as a form under the answer: a question with choices becomes one choice, or several boxes to tick when it says « several answers possible », a question without choices a line of text. The answer stays as written, every question may be left empty, and a note says the questions were taken from the answer. A text that asks questions and answers them (a FAQ), a lone « Shall I go on? », or questions followed by more text are not taken.

**The model can suggest a connector.** When a task needs something Lutin can plug in (your tickets on GitHub, a database, your notes...), the model may call the tool *Suggest a connector* (`suggerer_connecteur`) with the id of a connector of the catalogue and a sentence saying why. Nothing is installed and nothing is contacted: the chat shows a card (name, what it is, what it needs, the model's reason as plain text) with a button that opens that connector's usual set-up in the store, where you give the values, Lutin tries it and allows only its read-only tools at first. The card is only shown for a connector that exists in the catalogue and is not plugged in yet; the model is told that nothing was installed and not to claim otherwise; the same connector is suggested once per turn. The tool is not sent on a window of 8,192 tokens or less (its definition is about 130 tokens), nor in the discussion and research modes, and you can switch it off by writing `suggerer_connecteur` in the setting *Tools turned off*.

**Translating a description.** A skill's description is usually in English. When it is not in the language of the interface, its card has a *Translate* button. If your browser has its own translator (Chrome and Edge 138 or later on a desktop, on `localhost` or https), the text is translated on your device, instantly, and goes nowhere; the first time, the browser may fetch a language pack. Otherwise the button says *Translate with the model* and only asks the model of the small tasks when you press it (the text is then sent to that model, and the page says so). The text also carries its language (`lang`), so a browser that translates pages can offer it by itself. The original comes back with one click.

The Settings page of third-party skills and the Connectors tab keep managing what is already installed and point to the store.

## MCP connectors

A connector plugs a tool server (Home Assistant, GitHub, files…) into the assistant, from **Extensions › Connectors**. It is a program Lutin launches (command) or an address it calls (https). Only the machine itself, or a declared administrator, can add one: it launches a program.

The **catalogue** under the list brings well-known servers (Files, Web pages, Git, Time, Knowledge graph, Step-by-step reasoning, SQLite, Home Assistant, n8n) one click away: each runs at an exact version, its values are checked, it is tried at once and removed if it does not answer, and only its read-only tools are allowed from the start.

- **No tool is given to the model until you tick it**, tool by tool.
- **Read-only by default**: a tool that can change something is not offered while "read-only" is ticked, and even then it asks for your approval at **every** call (never automatic) and is written in the action journal.
- What comes back from the tools is treated like web content: never shown raw, never obeyed, and automatic approval is suspended for the rest of the request.
- "Try the demo server" adds a small server shipped with Lutin (the time, an addition, and a tool that writes a note), to see how it works without installing anything.
- **Access keys**: when you add a connector (or later, with *Replace the keys*) you can give tokens as environment variables (`NAME=value`, for a program Lutin launches) or HTTP headers (`Authorization: Bearer …`, for a server reached by address). They stay on the machine and are never shown again; only their names are.
- **Templates**: a drop-down fills in common connectors (files of one folder, web pages, memory, git, time, step-by-step thinking). Nothing runs until you click *Add*; they need Node.js (`npx`) or uv (`uvx`) on the machine, and Lutin has not tested them itself.
- **Stop** ends a connector call at once, even one that hangs, and tells the server the request is cancelled; a program Lutin launched stops with its child processes when the connector is closed or Lutin stops.
- **Not supported yet**: MCP resources and prompts (tools only), OAuth sign-in, and the legacy SSE transport.

## Conversation options and model

Everything is chosen in the box of the message: **Attach**, **“/”** (commands and saved prompts), the **mode**, the **tools** (web, reasoning, plan first, dry run, and what Lutin does **without asking**: files, commands) and the **model**, with the longest answer. The button of the tools shows in small drawings what is on; what is done without asking is also written over the field. These options are **specific to the open conversation**. Switching conversation brings back its settings; a new conversation starts with **Auto files** and **Auto commands unticked** (they are never a general setting). A box ticked or unticked during an answer counts from the next tool. The names: *Auto files* (“Change files”) accepts file writes by itself; *Auto commands* (“Run commands”) accepts the commands that are run and image generation (simple reads never asked anything). A web read in the current request suspends automatic approval until the end of that request. In the page's command line: `/fichiers on|off`, `/commandes on|off`.

The **model** is a choice shared by all conversations: it is set under the message field, beside the send button. Its dot is full when the model is in memory. A style (below) can give one conversation a model of its own.

**How long a model stays in memory** (Settings › General, *Unload the model after*). With nothing asked of it for a while, a model leaves the graphics card and the memory, and comes back with your next message. Automatic: 30 minutes as a rule. 0 unloads it after each answer, 1440 keeps it the whole day. ExLlamaV3, LM Studio and Colibri do not start again by themselves: they stay until you stop them.

**When something is in the way, Lutin offers the change** (3.0). An action too long for the room the model has, a lack of memory, a text that repeats itself: under the message, the setting concerned, its value before and after, what it does, and one button that applies it and goes on. An action cut by its length is first asked for again in smaller parts. The message stays with the conversation: leaving and coming back does not lose it. You can also ask the model about Lutin (« how do I make it faster? »): it searches the settings and may offer one, which you accept or not. It cannot offer what protects you, only say where it is.

### The style of the answers

At the bottom of the **mode** menu, **Style of the answers** changes how one conversation answers, and only that one. Five are ready (short, step by step, careful, creative, critic); you can also write yours: an **instruction**, a **model**, the **time to think** (for the models that have levels), and the **fine settings** (temperature, Top P, Top K, Min P, penalties, DRY and XTC with llama.cpp, seed, texts that end the answer). An empty box means the value advised for the model. **Keep this style** gives it a name: you find it again in every conversation, and it goes in your backups. Each conversation holds its own copy: changing or deleting a style never changes how an older conversation answers. A style gives no right: no tool, no approval.

## Modes

The **mode**, in the options of the conversation (or `/mode` in the chat), changes what Lutin may do, and how it behaves. Every file change and every command still asks for your approval in every mode.

| Mode | Tools | When |
|---|---|---|
| **General** (default) | read, search, edit, commands, web, notes | everyday questions, writing, analysis, a bit of code |
| **Work** | everything, including code symbols | understand, modify and test the files of a folder |
| **Writing** | no commands; your documents and past conversations are recalled automatically | write, rephrase, search your documents |
| **Research** | read-only: read, search, web; recall on | read and cross-check files, PDFs and notes, answer with sources, change nothing |
| **Chat** | no tools | plain conversation, fastest |

## Access and devices

Machines › **Devices and access** gathers who can use Lutin (level), the PIN code with a **QR code** to connect a phone by scanning it, and the list of connected devices (with *Revoke*). A level change that needs a restart shows a banner with a *Restart* button when Lutin can do it itself (`lutin` command or Docker), and says what to do otherwise. Details: [SECURITY.md](SECURITY.md).

**Remote administration.** By default, deleting a created file or adding a working folder, an extension, an MCP connector or an engine is only possible from the machine Lutin runs on. If you connect from another computer or a phone, enable **Access > Remote administration** (from the machine itself, or with `lutin security --remote-admin on`): every device that is already admitted (paired with a code, or a proxy user) can then configure from the page. The access level itself can still only be changed from the machine. In Docker the equivalent is the `LUTIN_ADMIN_TOUS=1` variable.

**API centre and OpenAI-compatible endpoint.** Machines › **API** shows where Lutin listens (address and port), the access level, how a caller signs in, the paired devices (who may write, who only reads), the tokens and the health of the engine; each line says where the setting is changed. It also holds the *OpenAI-compatible endpoint*, **off by default**: once you turn it on (from a session that may configure Lutin, after confirming that a program holding a token can use the models of this machine), programs that speak OpenAI's protocol (editors, scripts) can call `POST /v1/chat/completions` and `GET /v1/models` at the address Lutin already has, with the same access level. They sign in with a **token** made on that page (a name and 1 to 365 days, shown once, revocable at once, good for these two routes only) or with a session of the page; a device paired read-only is refused. It answers with the models of the engine in use, in text: no tool, no file, no memory, so nothing the approvals protect is reachable. Images sent inside the request (`data:` URLs, PNG, JPEG, GIF or WebP, at most 8 and 20 MB) go to a model that sees them; a model the engine says is blind is refused with the installed models that see, and no address is ever fetched. At most two answers at once. Turn it off and every address under `/v1` answers « not found ».

## Workspace folders and the default folder

Network folders (`\\server\share\folder`, a mapped drive, a NAS) work like any other: if one is refused, Lutin says why (the service account has no access, the share is off…). Use **Browse…** to pick a folder, **Move…** to move a folder (with its files) somewhere else (the same dialog lets Lutin just remember the new path when you moved the folder by hand). Settings also has a switch to keep a readable Markdown copy of every conversation in the working folder (`conversations-lutin/`).

Everything about folders is in the **Projects** screen: a project is a folder Lutin works in. The folder in use is marked ★ and is also the one Lutin opens at startup: **Use this folder** changes it, now and for the next starts. **Add a folder…** adds one and **Remove** takes any folder out of the list, the principal one included (the files are never deleted). Removing the folder in use switches at once to the next one; with no folder left, Lutin works in its default folder (`Lutin`, in your personal folder).

## Check for updates

Settings › General › **Lutin version** shows the installed version and a **Check for updates** button: it asks GitHub right away and says either « up to date » or which version is available (then a banner offers the update command). If GitHub cannot be reached, the real cause is shown (firewall, certificate, strict offline mode…); when the GitHub API is blocked, the public releases page is used instead. Lutin also checks by itself at startup, at most once a day. Nothing is installed without you.

## Icon in the notification area (Windows)

The **Lutin** shortcut opens Lutin **without a console window**: a Lutin icon in the notification area (bottom right). Left click opens the interface; right click offers **PIN code** (to connect a phone), **Open the interface**, **Restart** and **Quit**. On the very first start, the basic setup is done without any window (recommended values: system language, access from this machine only, usual working folder) and the questions (engine, use, model, with the size before any download) are asked by the guide in the browser. The server runs in the background; if it stops on an error it is restarted, and its output goes to `donnees/serveur.log` (the icon's own errors, if any, to `donnees/zone.log`). The terminal version stays available as `lutin` (and the « Lutin (terminal) » shortcut). Only one icon runs at a time: starting it again opens the interface.

## Nothing is cut silently

Lutin never shortens what the model reads without telling you, in the conversation and with figures:

- **CONTEXTE.md** longer than 14,000 characters, or **MEMOIRE.md** whose old notes no longer fit: a marker tells the model what is missing, and a warning tells you.
- **Old tool results** shortened to fit the context window (and exchanges removed, if it is not enough): "The conversation is longer than what the model reads again at once (N tokens): …", said once in a conversation. Nothing is deleted; what was shortened can be read again with the read tool; a larger window (Settings › General) avoids it.
- **Each tool result bounded by the window**: about a tenth of it (never more than before on a large window), cut in the middle with a header that says how to get the rest; `lire` stops at that size and says where to resume. The full text of a cut result is kept with the conversation, and `rappeler` with `ici=true` finds it. In a long conversation, the results of finished requests become one line in the next requests (the conversation keeps them in full).
- **Differences shown before you approve** when they are long: a marker says how much is not displayed.
- **MCP tools** beyond 40: the page says how many are left out.
- **Memory imported from another machine**: only what fits is added, your own memory is never trimmed, and the number of skipped notes is shown.

**Loop detector.** A repeated tool call counts as a loop only when its **result** is the same too (re-reading a file after changing it is fine). A text that repeats itself is stopped only if it really goes round in circles: at least 2,500 characters, the same ending four times, at two checks in a row. A short sentence written over and over is stopped sooner, after a few hundred characters.

**Dry run.** The model is told that a simulated action was **not done** and must never be written as done. A **background job** can stop after its first 3 documents and wait for you to check the results before it processes the whole folder.

## Commands in the chat

Type `/` for the list: `/pc`, `/essai`, `/acces`, `/sante`, `/model`, `/compact`… and the commands of a Claude project (`.claude/commands/*.md`, see [CLAUDE-PROJECTS.md](CLAUDE-PROJECTS.md)) are available too, with their arguments.
