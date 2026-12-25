# Using Lutin from a script

*[Français](SCRIPTING.fr.md)*

Four doors let a program use Lutin without its page. Pick the smallest one that does the job:

| Door | What it gives | Who may use it |
|---|---|---|
| [The OpenAI endpoint `/v1`](#1-the-openai-endpoint-v1) | the models of this machine, text and images; no tool, no file, no memory | a program holding a token you made for it |
| [The API `/api/v1`](#2-the-api-apiv1) | everything the page does (conversations, projects, background work, batches…) | a program on this machine that reads the console file |
| [The command line](#3-the-command-line) | `lutin run`, `lutin batch` and the other commands | you, in a terminal of this machine |
| [The batch mode](#4-the-batch-mode) | one instruction applied to many files, one answer file each | through the API or the command line |

Every example below is run by the tests of Lutin (`tests/test_scripting_page.py`), in this page and in its French
version, against a Lutin with a stand-in model. The shell examples are written for a POSIX shell (bash, zsh, Git Bash);
in PowerShell write `$env:LUTIN_TOKEN` instead of `$LUTIN_TOKEN`. The Python examples use the standard library only.

The examples read a few environment variables, so you can copy them as they are:

| Variable | What to put in it |
|---|---|
| `LUTIN_URL` | Lutin's address, `http://127.0.0.1:8777` by default (Machines › API shows it) |
| `LUTIN_TOKEN` | a token of the OpenAI endpoint (Machines › API › Tokens) |
| `LUTIN_CONSOLE` | the console file of Lutin's data folder: `%APPDATA%\Lutin\donnees\console.json` on Windows, `~/.local/share/lutin/console.json` on Linux, `$LUTIN_HOME/donnees/console.json` in portable mode |

## 1. The OpenAI endpoint `/v1`

A plain door to the models: editors, notebooks and OpenAI client libraries can point at it. It is **off by default**.
Turn it on in Machines › API (or `PATCH /api/v1/openai-endpoint {"enabled": true, "understood": true}`), then make a
token there: it is shown once, expires (30 days by default) and can be revoked at once. A token gives the models of
this machine and nothing else: no tool, no file, no memory, no conversation, never the rest of the API. Details:
[ADR 0035](adr/0035-an-openai-compatible-endpoint-off-by-default.md) and [ADR 0042](adr/0042-images-in-the-openai-endpoint.md).

The models installed:

```sh
curl -s "$LUTIN_URL/v1/models" -H "Authorization: Bearer $LUTIN_TOKEN"
```

A question:

```sh
curl -s "$LUTIN_URL/v1/chat/completions" -H "Authorization: Bearer $LUTIN_TOKEN" -H "Content-Type: application/json" -d '{"model": "qwen3:4b", "messages": [{"role": "user", "content": "Say hello in French."}]}'
```

The same in Python, with the answer streamed as it is written (`"stream": true` sends server-sent events):

```python
import json
import os
import urllib.request

request = urllib.request.Request(
    os.environ["LUTIN_URL"] + "/v1/chat/completions",
    data=json.dumps({
        "model": "qwen3:4b",
        "messages": [{"role": "user", "content": "Say hello in French."}],
        "stream": True,
    }).encode("utf-8"),
    headers={"Authorization": "Bearer " + os.environ["LUTIN_TOKEN"], "Content-Type": "application/json"},
)
with urllib.request.urlopen(request) as answer:
    for line in answer:
        line = line.decode("utf-8").strip()
        if line.startswith("data: ") and line != "data: [DONE]":
            chunk = json.loads(line[6:])
            if chunk["choices"]:
                print(chunk["choices"][0]["delta"].get("content", ""), end="", flush=True)
print()
```

An image goes in a `user` message as a `data:` URL (PNG, JPEG, GIF or WebP; 8 images and 20 MB per request at most).
A model that does not see images is refused with the list of the installed models that do (`model_not_vision`): it is
never swapped behind your back.

```python
import base64
import json
import os
import urllib.request

with open("photo.png", "rb") as file:
    picture = "data:image/png;base64," + base64.b64encode(file.read()).decode("ascii")
body = {
    "model": "qwen3:4b",
    "messages": [{"role": "user", "content": [
        {"type": "text", "text": "What is in this picture?"},
        {"type": "image_url", "image_url": {"url": picture}},
    ]}],
}
request = urllib.request.Request(
    os.environ["LUTIN_URL"] + "/v1/chat/completions",
    data=json.dumps(body).encode("utf-8"),
    headers={"Authorization": "Bearer " + os.environ["LUTIN_TOKEN"], "Content-Type": "application/json"},
)
with urllib.request.urlopen(request) as answer:
    print(json.load(answer)["choices"][0]["message"]["content"])
```

The errors have OpenAI's shape (`{"error": {"message", "type", "param", "code"}}`), so client libraries show them.

## 2. The API `/api/v1`

The API the page itself uses: conversations, projects, settings, background work, batches. Its routes are listed with
the right each one needs in [API_V1.md](modernization/API_V1.md). A program **on this machine** calls it with the console
token: Lutin writes its address and that token in `console.json` in its data folder when it starts, readable by your
user only. Send the token in the `X-Token` header. A new token is made at each start of Lutin: read the file each time.

```python
import json
import os
import urllib.request

with open(os.environ["LUTIN_CONSOLE"], encoding="utf-8") as file:
    console = json.load(file)


def api(method, path, body=None):
    request = urllib.request.Request(
        console["adresse"] + "/api/v1" + path,
        data=None if body is None else json.dumps(body).encode("utf-8"),
        headers={"X-Token": console["jeton"], "Content-Type": "application/json"},
        method=method,
    )
    with urllib.request.urlopen(request) as answer:
        return json.load(answer)


jobs = api("GET", "/background-jobs")["jobs"]
print(len(jobs), "background jobs")
for job in jobs:
    print(job["id"], job["kind"], job["state"], job["name"])
```

The console token is a key to everything Lutin does for you: never copy it to another machine. Another device uses the
page after pairing (`lutin pin`), never this token.

## 3. The command line

The commands of a terminal are listed in the [reference](REFERENCE.md#in-the-terminal); `lutin --help` explains each one.
Two of them are made for scripts:

- `lutin run "task"` runs one task with nobody to answer: what asks for an approval is refused and said. `--json`
  prints the events (one JSON object per line) then a `result` line; the exit code is 0 when done, 1 when it failed,
  2 when Lutin is not running, 3 when something was refused. `--auto-writes` and `--auto-commands` allow them.
- `lutin batch` and `lutin batch-status`, below.

## 4. The batch mode

One instruction applied to many files: describe 300 photos, summarise a folder of reports, pull fields out of invoices.
The inputs are files of your working folders (images included, for a model that sees); the output folder, inside a
working folder too, receives one answer file per input and a `results.jsonl` line per file
(`{"file", "status", "answer" | "error", "seconds"}`); an input is never written. One call at a time by default (up to
4), an optional bound per minute, and a batch gives way to a conversation. Launching it is the approval: no question per
file. The batch then runs in the background works of the Lutin that runs ([ADR 0043](adr/0043-a-batch-mode-for-scripts.md)).
A relative path is read from Lutin's current working folder (the API) or from the terminal's folder (the command line).

From the command line (`--wait` follows it until it ends; `--json` asks each answer as JSON):

```sh
lutin batch "Describe this document in one sentence." --folder notes --patterns "*.md" --output summaries
```

Through the API, with the `api` function of section 2:

```python
created = api("POST", "/batches", {
    "name": "Summaries",
    "instruction": "Describe this document in one sentence.",
    "folder": "notes",
    "patterns": "*.md",
    "output": "summaries-api",
})["job"]
print(created["id"], created["state"], created["files"])
print(api("GET", "/batches/" + created["id"])["job"]["output"])
```

`lutin batch-status <id>` and `GET /api/v1/batches/<id>` say where a batch is; the background works screen shows it
too, with pause, resume and delete.
