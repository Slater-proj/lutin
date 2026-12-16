"""Measure the project map before it is on by default (2.2 step 5, ADR 0041).

    python tools/map_measure.py --model qwen3:8b
    python tools/map_measure.py --engine openai --url http://127.0.0.1:8080/v1 --model my-model --window 4096

Plays the questions of tests/fixtures/map_measure.json twice over the same two fixture projects: with the map (every
node written by the model, `carte` and `lire_source` offered, the index line in the system prompt) and without it. For
each question and run it notes whether the evidence reached the model through a tool (found), whether the answer holds
it (answered), the tool calls and the tokens read; then the verdict: « keep » when the map finds more often and reads at
most 1.2 times the tokens.

Lutin runs in this process on a new temporary folder (data, memory, configuration, projects): the person's own data is
never read nor written, and the folder is removed at the end unless --keep is given. Only the engine named is reached;
every approval is refused, so nothing is written or run. The report is written to --out (map_measure.json and
map_measure.md).
"""

import argparse
import json
import math
import os
import shutil
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SET = ROOT / "tests" / "fixtures" / "map_measure.json"
KEEP_TOKEN_RATIO = 1.2  # « not dearer »: the map may read at most this many times the tokens (maintainer, 2026-12-16)
WITH, WITHOUT = "map", "plain"
TURN_TIMEOUT_S = 900  # one turn of a real model on a small machine
SCRIBE_WAIT_S = 300  # the sheet is written after the turn: its conversation is deleted only once it is done


# ------------------------------------------------------------------------------------------- what needs no Lutin
def load_set(path=SET) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def normalised(text) -> str:
    """Without case, accents or repeated spaces (a no-break space is a space)."""
    text = unicodedata.normalize("NFKD", str(text or ""))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return " ".join(text.lower().split())


def evidence_found(text, evidence, need=1) -> int:
    """How many pieces of evidence `text` holds; a piece is a phrase or a list of phrases that say the same."""
    text = normalised(text)
    count = 0
    for piece in evidence:
        phrases = piece if isinstance(piece, list) else [piece]
        if any(normalised(phrase) in text for phrase in phrases):
            count += 1
    return count


def is_found(text, question) -> bool:
    return evidence_found(text, question["evidence"]) >= int(question.get("need") or 1)


def estimate_tokens(chars: int) -> int:
    from lutin import prompt_layout

    return math.ceil(max(0, chars) / prompt_layout.CHARS_PER_TOKEN)


def read_turn(events: list, index_line: str = "") -> dict:
    """What a turn's v1 events say: the tools called, the text they returned, the answer and the tokens read."""
    tools = [str(e.get("name") or "") for e in events if e.get("type") == "tool_call"]
    returned = "\n".join(str(e.get("text") or "") for e in events if e.get("type") == "tool_result")
    answer = "".join(str(e.get("text") or "") for e in events if e.get("type") == "text")
    errors = [str(e.get("message") or "") for e in events if e.get("type") == "error"]
    return {
        "tools": tools,
        "tool_calls": len(tools),
        "returned": returned,
        "answer": answer,
        "errors": errors,
        "tokens": estimate_tokens(len(returned) + len(index_line or "")),
    }


def score(question: dict, turn: dict) -> dict:
    return {
        "found": is_found(turn["returned"], question),
        "answered": is_found(turn["answer"], question),
        "tool_calls": turn["tool_calls"],
        "tools": turn["tools"],
        "tokens": turn["tokens"],
        "errors": turn["errors"],
    }


def summary(rows: list, arm: str) -> dict:
    scored = [row[arm] for row in rows if arm in row]
    count = len(scored)
    if not count:
        return {"questions": 0, "found_rate": 0.0, "answered_rate": 0.0, "mean_calls": 0.0, "mean_tokens": 0.0}
    return {
        "questions": count,
        "found_rate": round(sum(r["found"] for r in scored) / count, 3),
        "answered_rate": round(sum(r["answered"] for r in scored) / count, 3),
        "mean_calls": round(sum(r["tool_calls"] for r in scored) / count, 2),
        "mean_tokens": round(sum(r["tokens"] for r in scored) / count, 1),
    }


def verdict(with_map: dict, without: dict) -> dict:
    """« keep » when the map finds more often and reads at most KEEP_TOKEN_RATIO times the tokens."""
    better = with_map["found_rate"] > without["found_rate"]
    limit = KEEP_TOKEN_RATIO * without["mean_tokens"]
    cheap = with_map["mean_tokens"] <= limit
    why = []
    why.append(
        "found %.0f %% with the map, %.0f %% without: %s"
        % (100 * with_map["found_rate"], 100 * without["found_rate"], "better" if better else "not better")
    )
    why.append(
        "tokens read %.0f with the map, %.0f without (limit %.0f): %s"
        % (with_map["mean_tokens"], without["mean_tokens"], limit, "within" if cheap else "over")
    )
    return {"keep": better and cheap, "why": why}


def markdown(report: dict) -> str:
    meta, s = report.get("meta", {}), report["summary"]
    lines = [
        "# Measure of the project map",
        "",
        "Model `%s` on `%s` (%s), window %s, %s."
        % (
            meta.get("model", "?"),
            meta.get("engine", "?"),
            meta.get("url", "?"),
            meta.get("window", "?"),
            meta.get("date", "?"),
        ),
        "",
        "**Verdict: %s.**" % ("keep" if report["verdict"]["keep"] else "not yet"),
        "",
    ]
    lines += ["- " + reason for reason in report["verdict"]["why"]]
    lines += [
        "",
        "| Run | Questions | Found | Answered | Tool calls (mean) | Tokens read (mean) |",
        "|---|---|---|---|---|---|",
    ]
    for arm, label in ((WITH, "With the map"), (WITHOUT, "Without the map")):
        x = s[arm]
        lines.append(
            "| %s | %d | %.0f %% | %.0f %% | %.2f | %.1f |"
            % (
                label,
                x["questions"],
                100 * x["found_rate"],
                100 * x["answered_rate"],
                x["mean_calls"],
                x["mean_tokens"],
            )
        )
    lines += [
        "",
        "| Question | Kind | With the map | Without the map |",
        "|---|---|---|---|",
    ]

    def cell(row):
        if not row:
            return "—"
        mark = ("found" if row["found"] else "missed") + (", answered" if row["answered"] else "")
        return "%s; %d calls (%s); %d tokens%s" % (
            mark,
            row["tool_calls"],
            ", ".join(row["tools"]) or "none",
            row["tokens"],
            "; error" if row["errors"] else "",
        )

    for row in report["questions"]:
        lines.append("| %s | %s | %s | %s |" % (row["id"], row["kind"], cell(row.get(WITH)), cell(row.get(WITHOUT))))
    lines.append("")
    return "\n".join(lines)


# ------------------------------------------------------------------------------------------- talking to Lutin
class Client:
    """The /api/v1 of a Lutin server, with its page token. Every approval is refused."""

    def __init__(self, base: str, token: str):
        self.base, self.token = base.rstrip("/"), token

    def _request(self, method, path, body=None, timeout=60):
        request = urllib.request.Request(
            self.base + path,
            method=method,
            data=None if body is None else json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Token": self.token},
        )
        return urllib.request.urlopen(request, timeout=timeout)

    def call(self, method, path, body=None):
        try:
            with self._request(method, path, body) as response:
                return response.status, json.loads(response.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as refused:
            return refused.code, json.loads(refused.read().decode("utf-8") or "{}")

    def new_conversation(self) -> str:
        status, created = self.call("POST", "/api/v1/conversations", {})
        if status != 201:
            raise RuntimeError("conversation not created: %s %s" % (status, created))
        return created["id"]

    def turn(self, conversation: str, message: str) -> list:
        events = []
        path = "/api/v1/conversations/%s/turns" % conversation
        with self._request("POST", path, {"message": message}, TURN_TIMEOUT_S) as response:
            for raw in response:
                if not raw.strip():
                    continue  # the heartbeat of the stream
                event = json.loads(raw.decode("utf-8"))
                events.append(event)
                if event.get("type") == "approval_request":
                    self.call("POST", "/api/v1/approvals/" + event["id"], {"approved": False})
        return events


class Bench:
    """The two runs over the fixture projects, in a Lutin already imported and serving (`client`).

    `root` is the folder that receives the projects' files; `chat_for(project)` is the model that writes the map
    (the one Lutin uses at rest by default)."""

    def __init__(self, client: Client, the_set: dict, root: Path, num_ctx=None, chat_for=None, log=print):
        self.client, self.set, self.root = client, the_set, Path(root)
        self.num_ctx, self.log = num_ctx, log
        self.chat_for = chat_for

    def workspaces(self) -> dict:
        """The `emplacements` of the configuration that make each fixture project a project of Lutin."""
        return {
            "travaux": [
                {"id": p["id"], "nom": p["name"], "chemin": str(self.root / p["id"])} for p in self.set["projects"]
            ]
        }

    def install(self) -> None:
        """The files, the projects, their conversations and the index of their files."""
        from lutin import core, project_index, projects, store

        for project in self.set["projects"]:
            folder = self.root / project["id"]
            for rel, text in project["files"].items():
                path = folder / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(text.encode("utf-8"))
        projects.sync(core.read_config())
        for project in self.set["projects"]:
            for conversation in project["conversations"]:
                store.write(
                    {
                        "id": conversation["id"],
                        "titre": conversation["title"],
                        "maj": conversation["date"],
                        "travail": project["id"],
                        "messages": conversation["messages"],
                    }
                )
            project_index.refresh(project["id"], self.root / project["id"])

    def write_map(self, project: str) -> int:
        from lutin import map_jobs

        map_jobs.set_state(project, map_jobs.ON)
        chat = self.chat_for(project) if self.chat_for else map_jobs._PersonChat(project)
        written = 0
        while map_jobs.run_one(project, chat) is not None:
            written += 1
        return written

    def ask(self, question: dict, arm: str) -> dict:
        from lutin import core, map_jobs, store
        from lutin.agent.scribe import SCRIBE_LOCK

        conversation = self.client.new_conversation()
        try:
            stored = core.conv_read(conversation)
            stored["travail"] = question["project"]
            store.write(stored)
            line = map_jobs.index_line(question["project"], self.num_ctx)  # "" when the map is off
            start = time.monotonic()
            events = self.client.turn(conversation, question["text"])
            row = score(question, read_turn(events, line))
            row["seconds"] = round(time.monotonic() - start, 1)
            row["answer"] = read_turn(events)["answer"][:600]
            return row
        finally:
            deadline = time.monotonic() + SCRIBE_WAIT_S
            while SCRIBE_LOCK.locked() and time.monotonic() < deadline:
                time.sleep(0.2)
            store.delete(conversation)  # an answer must not become a source of the next question

    def run(self) -> dict:
        from lutin import map_jobs

        self.install()
        rows = {q["id"]: {"id": q["id"], "kind": q["kind"], "lang": q["lang"]} for q in self.set["questions"]}
        nodes = {}
        for project in self.set["projects"]:
            nodes[project["id"]] = self.write_map(project["id"])
            self.log("map of %s: %d nodes written" % (project["id"], nodes[project["id"]]))
        for arm in (WITH, WITHOUT):
            for project in self.set["projects"]:
                map_jobs.set_state(project["id"], map_jobs.ON if arm == WITH else map_jobs.OFF)
            for question in self.set["questions"]:
                rows[question["id"]][arm] = self.ask(question, arm)
                self.log(
                    "%s %s: %s" % (arm, question["id"], "found" if rows[question["id"]][arm]["found"] else "missed")
                )
        ordered = [rows[q["id"]] for q in self.set["questions"]]
        s = {WITH: summary(ordered, WITH), WITHOUT: summary(ordered, WITHOUT)}
        return {"nodes": nodes, "questions": ordered, "summary": s, "verdict": verdict(s[WITH], s[WITHOUT])}


# ------------------------------------------------------------------------------------------- the command
def prepare(home: Path, args) -> Path:
    """The temporary folders and files of a Lutin that knows only the fixture projects; the folder of the projects."""
    for name in ("config", "donnees", "memoire", "projets"):
        (home / name).mkdir(parents=True, exist_ok=True)
    for name in ("LUTIN_DATA", "LUTIN_MEMORY", "LUTIN_RACINE", "LUTIN_PROPOSITIONS", "LUTIN_BENCH", "LUTIN_DEMO"):
        os.environ.pop(name, None)
    os.environ.update(
        {
            "LUTIN_HOME": str(home),
            "LUTIN_DONNEES": str(home / "donnees"),
            "LUTIN_MEMOIRE": str(home / "memoire"),
            "LUTIN_CONFIG": str(home / "config" / "config.json"),
            "LUTIN_SANS_DEMARRAGE": "1",  # the engine is the person's: Lutin does not start one
        }
    )
    shutil.copyfile(ROOT / "src" / "lutin" / "data" / "CONTEXTE.md", home / "memoire" / "CONTEXTE.md")
    projects = home / "projets"
    places = Bench(None, load_set(args.set), projects).workspaces()
    (home / "config" / "config.json").write_text(json.dumps({"emplacements": places}), encoding="utf-8")
    settings = {"modele": args.model, "moteur": args.engine, "index_fichiers_projet": True}
    if args.window:
        settings["num_ctx"] = args.window
    (home / "donnees" / "reglages.json").write_text(json.dumps(settings), encoding="utf-8")
    if args.engine == "ollama":
        os.environ["OLLAMA_URL"] = args.url or "http://127.0.0.1:11434"
    else:
        engines = {"openai": {"url": args.url or "http://127.0.0.1:8080/v1"}}
        (home / "donnees" / "moteurs.json").write_text(json.dumps(engines), encoding="utf-8")
    return projects


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Measure the project map with and without it (ADR 0041).")
    parser.add_argument("--model", required=True, help="the model to measure, as the engine names it")
    parser.add_argument("--engine", choices=("ollama", "openai"), default="ollama")
    parser.add_argument("--url", default="", help="the engine's address (Ollama: http://127.0.0.1:11434)")
    parser.add_argument(
        "--window", type=int, default=0, help="the context window in tokens (Lutin's default otherwise)"
    )
    parser.add_argument("--out", default=".", help="where to write map_measure.json and map_measure.md")
    parser.add_argument("--set", default=str(SET), help=argparse.SUPPRESS)
    parser.add_argument("--keep", action="store_true", help="keep the temporary folder of Lutin")
    args = parser.parse_args(argv)

    home = Path(tempfile.mkdtemp(prefix="lutin-map-measure-"))
    server = None
    try:
        projects = prepare(home, args)
        sys.path.insert(0, str(ROOT / "src"))
        from lutin import core  # noqa: E402 — only once the folders are set

        server = core.LutinServer(("127.0.0.1", 0), core.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        client = Client("http://127.0.0.1:%d" % server.server_address[1], core.TOKEN)
        window = args.window or core.settings().get("num_ctx")
        report = Bench(client, load_set(args.set), projects, num_ctx=window).run()
        report["meta"] = {
            "model": args.model,
            "engine": args.engine,
            "url": args.url or ("http://127.0.0.1:11434" if args.engine == "ollama" else "http://127.0.0.1:8080/v1"),
            "window": window,
            "date": time.strftime("%Y-%m-%d %H:%M"),
            "set": Path(args.set).name,
        }
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "map_measure.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        (out / "map_measure.md").write_text(markdown(report), encoding="utf-8")
        print("Verdict: %s" % ("keep" if report["verdict"]["keep"] else "not yet"))
        for reason in report["verdict"]["why"]:
            print("- " + reason)
        print("Report: %s" % (out / "map_measure.md"))
        return 0
    finally:
        if server is not None:
            server.shutdown()
            server.server_close()
            close_lutin()  # Windows removes no file that is still open (the database, the logs)
        if args.keep:
            print("Lutin's temporary folder kept: %s" % home)
        else:
            shutil.rmtree(home, ignore_errors=True)
            if home.exists():
                print("Lutin's temporary folder could not be removed: %s" % home)


def close_lutin() -> None:
    """Stop Lutin's threads and close its database and its log files."""
    import logging

    from lutin import app_context, store

    app_context.close_parts()
    store.close()
    logging.shutdown()


if __name__ == "__main__":
    sys.exit(main())
