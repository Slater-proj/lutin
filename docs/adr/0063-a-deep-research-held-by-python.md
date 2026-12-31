# ADR 0063: a deep research held by Python, not by the model

Status: **accepted** on 2026-12-25 (3.0). Deep research is one of the three priorities the maintainer chose after the study of the other tools. The
choices below are this ADR's.

## Context

ChatGPT, Gemini, Perplexity and Claude read dozens of pages and write a report. Their local counterparts hand the whole task to an agent: a large
model follows it, a model of 4 to 8 billion parameters forgets the question after the third page, repeats a search, or cites a page it never read.
Lutin must do it on a modest machine, and say what its report is worth.

## Decision

- **Python holds the thread** (`lutin.research`); the model does one small thing at a time (`lutin.research_steps`): a list of questions, « is
  something missing? », one part of the report, one word for a claim. Each request fits in a small window.
- **The person agrees on the plan first.** They change, remove or add questions. No page is read before that.
- **What is kept of a page is a passage, word for word** (`lutin.passages`, 1,500 characters at most), chosen by the words of the question. A page that
  holds none of them is not a source. At most three pages of one site.
- **The report is written part by part, from the numbered passages only.** A number that was not given is removed. The sources are numbered
  again in the order they are cited, and the ones nobody cites are left out.
- **Every claim that cites a source is checked.** First by Python: a figure that is not in the cited passages is enough to doubt. Then the model
  answers yes or no from those passages. What fails is listed in the report under « To check before you use it ». The report never says « true »:
  it says what was found again and what was not.
- **Each step is saved.** A pause, a restart or a failure of the engine loses one step. The person can also have the report written with what
  was read so far.
- **The person goes first.** When a conversation asks for an answer, the text being written is dropped and asked again after.
- **It stays local.** The model is the one of this machine or of a near one, never an online one, whatever answers the conversation. What leaves is
  what a web search sends: the words of each search, cleaned of personal data, and the addresses of the pages, both in the Log. Offline, only the documents of
  the project are read.
- **The report is a creation** (ADR 0062): it opens beside the chat, can be edited, exported and changed passage by passage. The conversation
  gets the question and the main points only, so its context stays small.

## What was left out

- **Several researches at once**: one model works at a time on most machines. A second one is refused with the reason.
- **Reading the links of a page**: more pages, much less related. A second and a third search from what is missing find better ones.
- **An online model for the writing**: the passages of the project would leave. It can be asked for later, as an explicit choice.

## Consequences

- One more table, `researches`, created on first use: 2.2 ignores it. It goes with its conversation; a temporary chat keeps it in memory. The backup
  holds the report, not the passages: after a restore, the numbers of the report lead to the list of sources.
- A « yes » of a small model is a weak sign. The check on the figures is certain, the rest is a help; the words on the screen say so.
- Limits: 10, 25 or 60 pages; 10, 30 or 90 minutes of reading; 3, 5 or 7 questions.

Proof: `tests/test_research.py`, `tests/test_web_app_research.py`, `frontend/src/lib/research.test.ts`; what real small models do with it is measured
in [VALIDATION.md](../VALIDATION.md).
