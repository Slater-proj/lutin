"""`lutin run "task"` (V2 task L-5, API-001): one task sent to the running Lutin, with nobody to answer.

The turn runs as any other (same tools, same rules, same history: the conversation stays in the list). Nobody is there to
approve: an action that asks is refused at once and named, never waited for; only what a rule or the run's own options
(`--auto-writes`, `--auto-commands`) allow happens. With `--json`, the events go to stdout as NDJSON under their v1 names
(API_V1.md, rule 6), then one `result` line; the exit code says how it ended, so a script or the evaluation suite can
use it.
"""

import json

from .client import ClientError
from .i18n import t as _t

DONE, FAILED, UNAVAILABLE, REFUSED = 0, 1, 2, 3
MODES = ("general", "technical", "scenario", "research", "chat")


def _person_line(event):
    """What a person reads of an event in the terminal ('' for the ones they do not need)."""
    kind = event.get("type")
    if kind == "text":
        return event.get("text", "")
    if kind == "tool_call":
        return "\n⚙ {} {}\n".format(
            event.get("name", ""), json.dumps(event.get("arguments", ""), ensure_ascii=False)[:160]
        )
    if kind == "notice":
        return "ⓘ " + str(event.get("text", "")) + "\n"
    if kind == "error":
        return "\n✘ " + str((event.get("error") or {}).get("message", "")) + "\n"
    return ""


def run(c, task, *, out, err, json_output=False, mode=None, auto_writes=False, auto_commands=False):
    """Run `task` through the client `c`; `out` and `err` take printed text. Returns the exit code."""
    answer, refused, errors, conversation = [], [], [], ""

    def show(event):
        if json_output:
            out(json.dumps(event, ensure_ascii=False))
        else:
            line = _person_line(event)
            if line:
                out(line)

    try:
        conversation = c.send("/conversations", {})["id"]
        options = {"auto_approve_writes": bool(auto_writes), "auto_approve_commands": bool(auto_commands)}
        if mode:
            options["mode"] = mode
        c.send(f"/conversations/{conversation}/options", options, "PATCH")
        for event in c.stream(f"/conversations/{conversation}/turns", {"message": task}):
            kind = event.get("type")
            show(event)
            if kind == "text":
                answer.append(event.get("text", ""))
            elif kind == "approval_request":
                # nobody to ask: refused at once, and said
                refused.append(" — ".join(x for x in (event.get("title", ""), event.get("detail", "")) if x))
                c.send("/approvals/" + str(event.get("id", "")), {"approved": False})
            elif kind == "error":
                errors.append(str((event.get("error") or {}).get("message", "")))
    except ClientError as problem:
        code = UNAVAILABLE if not conversation else FAILED
        errors.append(str(problem))
    else:
        code = FAILED if errors else REFUSED if refused else DONE
    result = {
        "type": "result",
        "exit_code": code,
        "conversation_id": conversation,
        "answer": "".join(answer).strip(),
        "refused": refused,
        "errors": errors,
    }
    if json_output:
        out(json.dumps(result, ensure_ascii=False))
    else:
        out("\n")
        if refused:
            err(_t("Refusé faute de personne pour l'accorder : {}").format(" ; ".join(refused)))
        for message in errors:
            err("✘ " + message)
    return code
