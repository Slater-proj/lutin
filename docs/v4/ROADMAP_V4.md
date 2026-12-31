# Lutin 4.0 — plan

> **Design page, proposed.** Written on 2026-12-31, while 3.0 is in release candidate. Nothing here is started or promised.
> It judges a list of ideas against what Lutin already does, says what 4.0 would be, and which trials decide. It completes
> the versions after 3.0 of [ROADMAP_V3](../v3/ROADMAP_V3.md) §6; where the order differs, §4 says so.

## 1. In one sentence

**3.x completes the tool. 4.0 changes what it is: a Lutin that does work for you and can always show what it did.**

Today one opens Lutin, asks, and it answers. In 4.0 one opens it and part of the work is done: a few things ready, one
question, the rest in order.

What 3.0 taught, and what every choice below follows:

1. A small model is weak alone and useful when Python checks around it. Most of the progress of 3.0 comes from there.
2. Most people have no large graphics card. A 4.0 that asks for one misses its public.
3. Too many screens frighten. Fewer areas helped more than any new feature.
4. Trust comes from what is seen: before and after, the source, the Undo button.

## 2. The ideas, judged

Interest is for a person who runs Lutin at home. Feasibility counts the risk as much as the work.

| # | Idea | Already in Lutin | Interest | Feasibility | Verdict |
|---|---|---|---|---|---|
| 1 | Triggers for automations | Times and cron, read-only | Very high | Good | **3.1**: a file dropped, an email received, a web call |
| 2 | Supervision and replay | Local measures, replay step by step; a step cannot be run again | High | Good | **3.1**: run a failed turn again with another model or instruction |
| 3 | Automatic evaluation | Benches, a second answer beside the first | Very high | Medium | **4.0**, on the person's own requests (§3.2) |
| 4 | Projects and knowledge | Project pages, map, search by meaning | Very high | Medium | **3.1** for scans and tables, **4.0** for the whole library (§3.3) |
| 5 | A smarter memory | Sources, confidence, contradictions, expiry, versions | High | Good | **3.1**: finish it with « what Lutin knew on that day » |
| 6 | Visual workflows | The engine (conditions, parallel steps, checkpoints), no editor | Medium | Medium | **3.1, simple**: a sentence makes the workflow, the drawing is for reading it back |
| 7 | Autonomous browser | A connector that drives a real Chrome | High | Hard | **3.2**, then 4.0 (§3.5): seen live, taken over at any time |
| 8 | Mobile application | The page, paired by QR code | High | Medium | An installable page first, an application later |
| 9 | Several people | Devices and rights, no accounts | High in a family | Hard | **3.3**: it touches all the data |
| 10 | Specialised agents | Team, profiles, budgets, review | Medium | Done | **Measure before adding**: no gain is proven yet |
| 11 | Generated applications | Creations and preview | High | Good | Part of « My tools » (§3.1) |
| 12 | Comparison of models | Yes | Medium | Done | Nothing to do |
| 13 | Messaging | Telegram; WhatsApp through a bridge the person hosts | Medium | WhatsApp has no free official API | Better Telegram (§4), no WhatsApp add-on |
| 14 | API and SDK | An OpenAI-compatible endpoint, off by default | Low | Good | **3.4** |
| 15 | Marketplace | A store of skills and connectors | Medium | Hard to keep safe | **3.4**: a signed catalogue; no ratings, no open publishing |
| 16 | Notes, whiteboard, calendar | Memory notes only | Low | Good | **No**: others do it better; connect to them |
| 17 | Central server for an organisation | Docker | Low | Medium | **No**: another public, another product |

**What the list does not see.** A scheduled task and Telegram can only read: nobody is there to approve. Triggers and
workflows are worth little until Lutin can prepare the work, ask « shall I do it? » on the phone, and act on that answer.
**The approval from the phone comes first**; it widens no right: the same decision, asked elsewhere.

## 3. What 4.0 would be

### 3.1 A repeated request becomes a tool — the main bet

The third time one asks « sort this month's invoices », Lutin offers to make a tool of it. It writes a small program, tries
it on a copy and shows the result. The program then runs without a model: fast, and the same every time. The model comes
back only for a case it does not know.

- A modest PC becomes strong: the model works once instead of every week.
- Each tool has its own checks and stops when they fail.
- « My tools » shows them as applications, each with one large button.
- Base in 3.0: recipes and their checks, creations in a closed frame, ephemeral copies of a project.

### 3.2 It gets better at night, and measures it

Plugged in and unused, Lutin runs past requests again with another model, setting or instruction. A change is kept only
when it is measured better **on this person's requests**, and is proposed in the morning, never applied in silence.

### 3.3 The library of a life

« Where is the oven's guarantee? » opens the exact page. Papers, photos, emails and notes are read and sorted on the
machine; nothing leaves it. These are the documents people do not want to give to an online service.

### 3.4 One screen: Today

What is ready, one question, my tools, and the field to ask. The screens of 3.0 stay behind it for who wants to adjust.
No new area: whatever 4.0 adds goes in Today, My tools or the conversation.

### 3.5 Later: hands, devices, a household

- Hands **with a rehearsal**: the work is done in a copy, shown, then approved. What cannot be undone (paying, sending,
  deleting) always asks the person.
- One Lutin on every device, synchronised directly and encrypted, with no server in between.
- One Lutin per person, with its own memory and secrets, and a few shared things.

## 4. Order proposed

| Step | Content | Goes on when |
|---|---|---|
| 3.0 stable | The trials of the release candidates; nothing new | No blocking defect left |
| 3.1 | 1. approval from the phone; 2. triggers; 3. run again with another model; 4. scans and tables; 5. dated memory; 6. simple workflows | A task started by a file is prepared, approved from the phone and undone |
| Trial 1 (§5) | Before any code of 4.0 | At least 7 tasks out of 10 |
| 4.0 | Tools, then Today, the night, the library: one at a time, each worth it alone | Its own trial |
| After | Browser with rehearsal, other devices, several people | Real trials |

Compared with ROADMAP_V3 §6, 3.1 starts with the approval from the phone, the triggers and the second run; the visual
studio becomes a simple reading view; the development studio is no longer in the first half of 3.1. The rest is unchanged.

## 5. The trials that decide

Small, thrown away when they fail, none touches 3.0. Their documents and results stay local.

| # | Trial | Decides |
|---|---|---|
| 1 | 10 repeated tasks; a small model writes the tool; how many work ten times in a row | **7 out of 10, or 4.0 needs another heart** |
| 2 | 50 requests run again with two models | Is the winner measured the one the person prefers, blind? |
| 3 | 500 documents, 30 questions | How often the right page opens |
| 4 | A clickable mock-up of Today, shown to three people who do not know computers | Is it understood without a word? |

## 6. What 4.0 will not do

- Become an online service, even an optional one.
- Act without an approval because it is faster.
- Run after the largest models instead of serving the machines people have.
- Add areas to the rail.

## 7. Risks

| Risk | Known early by |
|---|---|
| A small model does not write tools that are reliable enough | Trial 1, before anything else |
| The work of the night changes nothing visible | Trial 2 |
| A Lutin that proposes becomes annoying | Three proposals a day at most, and « never this again » |
| Reading a life is slow on a small PC | A measure on 5,000 documents before any promise |
| An email, a page or a web call that starts work carries orders | What comes from outside stays data: it starts a task chosen beforehand, never writes one |
| Too large for one maintainer | One part at a time |

## 8. Open questions for the maintainer

1. **For whom first**: one person, a family, or a small business? A family brings the accounts forward (9), a business the
   workflows and the supervision (2, 6).
2. Is « a repeated request becomes a tool » the right heart?
3. The phone: needed from the start, or later?
4. May Lutin propose things unasked, when it is rare and easy to turn off?

Kept for after 3.0 (decided on 2026-12-29): starter bases for a game, a site, a script or an application, **proposed, never
imposed**, with the libraries the model suggests and the person accepts.
