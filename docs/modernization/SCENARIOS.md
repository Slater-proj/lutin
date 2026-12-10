# Customer scenarios

`tests/test_web_app_scenarios.py` plays short stories in a real Chrome, against a real server and the fake engine (the harness of
`tests/test_web_app_chat.py`). A story crosses several screens and checks that they agree: what one screen did is what the next one shows,
and what the server kept is what the person was told. The tests are hermetic (temporary folders, a temporary configuration file) and are
skipped without a build of the interface or a browser. They are tagged "end to end" in the traceability.

Personas: a beginner who installs Lutin, a developer who works on a project, an expert who automates tasks and pairs other devices.

| Story | Persona | What it covers |
| --- | --- | --- |
| 01 | Beginner | First launch in English: the guide asks the language first, the person skips the model, the chat says no model is there, the catalogue is in English, an engine that refuses connections is explained in words, the model is downloaded later. |
| 02 | Beginner | Conversation lifecycle: create, search by a word, rename, pin, export (file name dated on the local day), delete the open conversation, "new" mark, Back and Forward, Settings and back keep the conversation, a dead bookmark falls back to the list. |
| 03 | Beginner | The model named in the settings is not installed: the chat says so before the message, and the installed model answers. |
| 04 | Beginner | No model at all, or the engine stopped: the chat does not look ready, names the real cause, and the Models screen is one click away. |
| 05 | Beginner | Stop an answer (the server really stops, what was written is kept), ask again, edit an earlier message. |
| 06 | Developer | Add a working folder, refuse then accept a proposed change, undo it, allow a command for good with a rule. |
| 07 | Developer | Memory: the model keeps a note (user and project scope), it waits for validation, the person corrects it, the next conversation uses it, forgetting removes it. |
| 08 | Developer | Write a skill, see it listed for the model, run a project command from the chat, delete the skill. |
| 09 | Expert | Scheduled task: create, run now, the overview counts it, the result conversation is in the Chat list, "see the result" leads to it. |
| 10 | All | Every navigation link, the tabs of Agents, Models and Settings, the command palette and the Back button agree with the address. |
| 11 | All | Language switched in the middle of a conversation: the page loads again, the conversation and the Chat link survive, every screen follows. |
| 12 | Expert | Read-only device (paired without the write right): the conversation is readable, there is no composer, and no write control (rename, pin, delete, edit, retry, new) is offered. |
| 13 | Expert | Read-only device on the other screens: one note says so up front on Agents, Projects, Models and Settings (the Chat says it where its composer would be, never both), and a change the server refuses reads as that reason in plain words. |

## Not covered yet

Goals and heartbeats, pairing a second machine from the Machines tab, running an update, and the first-use journey on a phone-sized
screen are not played end to end. On a read-only device the Settings, Agents, Projects and Models screens still show their write controls
(the page says up front that they will be refused, and says why when one is; it does not disable them one by one).
