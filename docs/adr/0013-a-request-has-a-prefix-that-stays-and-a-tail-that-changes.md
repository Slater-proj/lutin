# ADR 0013 — A request has a prefix that stays and a tail that changes

Status: accepted, implemented (plan step 5, item 6). Code: `src/lutin/prompt_layout.py`, `src/lutin/agent.py`, `src/lutin/recall.py`, `src/lutin/web.py`;
tests: `tests/test_prompt_layout.py`, `tests/test_engine.py`.

## Context

An engine keeps what it has already read: a request that starts like the previous one only costs what follows the common start (the prompt cache of
llama.cpp and Ollama). The loop sends one request per step, and a working turn has many steps: what a request costs is what differs from the one before.

The system message, first in every request, held two things that change:

- **the task list** (`text_tasks`), rewritten each time the model calls `taches`, in the middle of a turn;
- **the recalls drawn from the documents** (`automatic_recalls`), which follow the last question, so they change at every request of the user.

Each change moved the first difference to message 0: the engine read the whole conversation again. The progress sheet and the extracts of the thread were
already placed just before the last question, for that very reason.

Measured on the fake engine of `tests/test_engine.py` (characters of the serialized messages; Lutin counts three for a token), same replies before and after:

| Conversation | Sent | Read again, before | Read again, after |
|---|---|---|---|
| nine requests in two turns, the model writes its task list three times | 105 691 | 38 263 (36 %) | 14 748 (14 %) |
| five requests for three questions in scenario mode, recalls differ | 52 559 before, 52 971 after | 27 753 (53 %) | 20 631 (39 %) |
| the same work with no task list and no recall (reference) | 63 793 | 12 363 (19 %) | 12 363 (19 %) |

Before, a request that followed a change first differed from the previous one in the system message: three times in the first conversation (8 000 to 9 400
characters read again each time, the whole conversation), at each question in the second. After, a step that follows a change of the list reads 400 to 530
characters again, and the first difference is the end of a message already read. In the second conversation the third question reads 479 characters again
instead of 8 005; the second still reads 7 940, because the previous turn is read once more (see the consequences) and that turn is nearly all of this short
conversation. What is left in every row is the first reading of each new tool result. These conversations are short: before, the cost of a change grew with
the conversation, since it was all of it each time.

## Decision

1. **The prefix is the system message, and nothing in it follows the request.** It holds the instructions, the mode, the two memory files, the skills, the
   project map, the date and the folder of the conversation.
2. **What follows the request goes just before the last question**, in one pair of messages (a user message, a short acknowledgement, so that roles still
   alternate): the progress sheet, the extracts of the thread, and now the recalls drawn from the documents. It is read once for the turn and does not change
   between two steps. From one question to the next, everything before the previous question is kept by the engine.
3. **What changes inside a turn goes at the very end**: the task list is written at the end of the last message of the request (the question at the first step,
   the latest tool result afterwards), under a bracketed label, as the execution directive already is. It is never a message of its own (some chat templates
   refuse two user messages in a row, or a system message that is not first), and it is added after the request has been fitted to the window, so a long tool
   result cut to fit never takes the list with it. When the list changes, the request differs from the previous one only after a message the engine had read
   to its end. The conversation that is saved never contains it.
4. **Recalled passages share one budget**: a tenth of the window for the extracts of the thread and the recalls of the documents together, the thread first
   (it is this conversation's own lost detail), the documents with what is left, and none below 300 characters. Each keeps its own ceiling (1 800 and 2 200
   characters), so nothing changes from a window of about 13 400 tokens up; a 4 096-token window no longer gives half of its room to recalls.
   The progress sheet keeps its own budget, and the task list is bounded by its tool (twelve lines of 140 characters).
5. **The words the model reads do not change** (ADR 0007): the same titles and sentences, at another place. The label of the task list is new.

## Not chosen

- **The task list read once per turn, next to the progress sheet.** It would go stale as soon as the model updates it, and in a long turn the tool call that
  holds the newer list is among the first exchanges removed to fit the window.
- **A message of its own at the end** (user or system role): it breaks the alternation of roles on templates that require it, and after a tool result a
  small model answers it as a new request.
- **Keeping the recalls in the conversation**, so that nothing ever moves: the saved conversation would grow by two thousand characters per question.

## Consequences

- A task list costs its own length at each step instead of the conversation at each change; a list that does not change costs slightly more than before.
- A request that follows a question with a sheet, extracts or recalls reads the previous turn once more (the pair that preceded the previous question is no
  longer there). This was already so for the sheet and the extracts.
- The model reads its task list last, close to where it writes, instead of first.
- `tests/test_engine.py` checks the same texts at their new place, and that a request starts like the previous one when only the task list changed.

## Not done yet

- The memory notes, the project map and the date stay in the prefix: a note written by `memoriser`, a map rebuilt in the background or midnight still change
  the start of the next request. Moving the map is a question of order for the review of step 7.
- **Reading the system message once per turn was measured and not kept** (2026-11-17, on `cf30e93`). Built once in `_preparer_boucle` instead of at each
  step, a change no longer reaches the engine in the middle of the turn, but at the first request of the next one: the reading is postponed, not saved,
  and by then the conversation is longer. Same fake engine and method as above; a turn that reads a file, calls `memoriser`, reads another file and
  answers, then a second question with one search:

  | Turn | Read again, read at each step | Read again, read once per turn |
  |---|---|---|
  | the project map is rebuilt during the turn, then the note is written (two changes) | 3 584 | 3 233 |
  | the map is already built, only the note is written (one change) | 2 727 | 3 233 |

  It only gains when two changes fall in the same turn; with one, it costs what the conversation grew between the change and the end of the turn. The map
  changes when files have changed, at most once a turn, and a note is occasional: one change is the common case. What would save the reading is taking
  what changes out of the prefix (a new note told at the tail until the system message is next rebuilt for another reason, the map moved), not reading
  it less often; that belongs with moving the map, in the review of step 7.
- Nothing is measured on a real engine: the prompt tokens actually read again on llama.cpp and Ollama belong to plan step 6, item 2.

## Review before 2.0 (2026-12-06): the map no longer follows every edit, and what a project adds is sized to the window

- **The map in the system message is kept per conversation while the same files are there** (`project_map.conversation_sections`). After one edit of one file
  the system message differed from the previous turn's from the map on (measured: the common start went from the whole message to 1,441 of 1,807 characters,
  and everything after the message, the whole history, is read again). An edit changes a line count or a function name, not the set of files: the
  conversation keeps the map it has until a file appears or disappears; the model made the edit and has it in front of it, and the map already says it may be
  late. A new conversation reads the current map. A task with no conversation reads the live map, as before. This is a smaller answer than moving the map
  after the history (which would read about 2,000 tokens at every turn to save them when files change).
- **What a project adds is bound to the window**: the skill list (6 %, the sheets that say when to read them first, a line saying how many exist), the
  project instructions and `AGENTS.md` (8 % each), the lists of a Claude project (5 % together), the connectors' tools (15 %, in their order, a tool too big
  for what is left skipped; the person is told how many were left out). On a project with forty skills, a long `AGENTS.md` and twenty-five connector tools
  (`tools/measure_prompt_budget.py`) the system message and the tools took 298 % of a 4,096-token window, 173 % of an 8,192-token one and 60 % of the default
  one; they now take 66 %, 72 % and 46 %. Each bound is a function of the window alone, so the start of the request stays the same between turns. A large
  window (the ceilings of before) keeps everything.
- **The small tasks have a ceiling** (`num_predict`): the search query, the title, the hand-over document and the progress sheet update. A model that went
  round in circles on a one-line answer ran to the timeout with the card taken.

## Way back

One commit; the saved conversations are not concerned (neither the list nor the recalls were ever stored in the messages).
