"""Tools and tool calls: the tools a mode offers, the calls written as text by models without native tools, the
checking and repair of their arguments, and the run of one round of calls (grouped reads, bounded results)."""

from .. import actions
from .. import app_context as _context
from .. import archive
from .. import failures
from .. import loop_detection
from .. import observatory
from .. import mcp
from .. import produced_files
from .. import offline
from .. import modes
from .. import news
from .. import plan_step
from .. import tool_table
from .. import turn_secrets
from .. import turn_state
from .. import prompt_layout
from ..i18n import t as _t
import bisect
import json
import re
import time
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy


# The three ways a model writes a call in its answer. Each one is found in linear time: the openings and the closings
# are looked for on their own, and an opening is paired with the first closing after it (what a lazy `.*?` between
# the two did, but a lazy match that never finds its end restarts at every opening, which is quadratic on a text that
# repeats an opening tag without ever closing it).
_TAG_OPEN = re.compile(r"<tool_call>\s*\{")
_TAG_CLOSE = re.compile(r"\}\s*</tool_call>")
_XML_OPEN = re.compile(r"<function=([A-Za-z_]+)>")
_XML_CLOSE = "</function>"
_FENCE_OPEN = re.compile(r"```(?:json)?\s*\{")
_FENCE_CLOSE = re.compile(r"\}\s*```")
_BARE_JSON = re.compile(r"\s*(\{\s*\"name\")")
# The marks of other families: Mistral (`[TOOL_CALLS]name{...}`, `[TOOL_CALLS]name[ARGS]{...}`, `[TOOL_CALLS][{...}]`),
# Granite (`<|tool_call|>[{...}]`), Llama (`<|python_tag|>{...}`). A model whose template the engine reads badly, or a
# small one that saw several families, writes them in its answer.
_MARK = re.compile(r"\[TOOL_CALLS\]|<\|tool_call\|>|<\|python_tag\|>")
_MARK_NAME = re.compile(
    # A stray sign between the name and its arguments (`lister**{...}`) is what a hesitating model adds: read past it.
    r"\s*([A-Za-z_][A-Za-z0-9_]{0,80})[\s*:`]{0,8}(?:\[CALL_ID\][A-Za-z0-9_-]{0,40}\s*)?(?:\[ARGS\]\s*)?(?=\{)"
)
_MARK_START = re.compile(r"\s*(?=[\[{])")
# `strict=False`: a real line break inside a text, as in the content of a file, is read as one.
_DECODER = json.JSONDecoder(strict=False)
# Where the text of a call starts, whatever the family: from there on it is not for the eyes of the person.
_CALL_TEXT = re.compile(r"\[TOOL_CALLS\]|<\|tool_call\|>|<\|python_tag\|>|<tool_call>|<function=")
_CALL_STARTS = ("[TOOL_CALLS]", "<|tool_call|>", "<|python_tag|>", "<tool_call>", "<function=")
# The same, followed by what makes it a call and not a word about calls.
_RAW_CALL = re.compile(
    r"(?:\[TOOL_CALLS\]|<\|tool_call\|>|<\|python_tag\|>|<tool_call>)[\s*:`]{0,8}(?:[A-Za-z_][A-Za-z0-9_]{0,80})?"
    r"[\s*:`]{0,8}(?:\[(?:CALL_ID|ARGS)\]|[\[{])|<function=[A-Za-z_]+>"
)
_WHOLE_CALL = re.compile(r"\s*(?:```(?:json)?\s*)?\{\s*\"(?:name|function|arguments)\"")
# An answer that starts with a brace or a fence is held this long, the time to know whether it is a call.
_UNDECIDED = 40


def raw_call_at(content):
    """Where the raw text of a tool call starts in an answer, or None. One shown as an example, in a block of code or
    between backquotes, is a text like another."""
    content = str(content or "")
    for found in _RAW_CALL.finditer(content):
        before = content[: found.start()]
        line = before[before.rfind("\n") + 1 :]
        if before.count("```") % 2 == 0 and line.count("`") % 2 == 0:
            return found.start()
    return None


def without_raw_calls(content):
    """An answer without the raw text of the calls that were not run: what comes before the first one."""
    at = raw_call_at(content)
    return str(content or "") if at is None else content[:at].rstrip()


class CallVeil:
    """What the person sees of an answer while it is written: everything but the text of a tool call.

    `feed` gives back what can be shown now. From the first mark of a call on, nothing is shown: `held` keeps it, and the
    loop shows it only if it was a text after all (an explanation of what a call looks like)."""

    def __init__(self):
        self.held, self.closed, self.seen = "", False, ""

    def feed(self, piece):
        self.held += piece
        if self.closed:
            return ""
        if len(self.seen) < _UNDECIDED:
            start = (self.seen + self.held).lstrip()
            if _WHOLE_CALL.match(start):
                self.closed = True
                return ""
            if not self.seen.strip() and start[:1] in ("{", "`") and len(start) < _UNDECIDED:
                return ""
        found = _CALL_TEXT.search(self.held)
        if found:
            self.closed, at = True, found.start()
        else:
            at = len(self.held) - self._possible_start()
        shown, self.held = self.held[:at], self.held[at:]
        self.seen = (self.seen + shown)[:_UNDECIDED]
        return shown

    def _possible_start(self):
        """How many of the last characters could be the start of a mark."""
        for size in range(min(max(map(len, _CALL_STARTS)) - 1, len(self.held)), 0, -1):
            if any(mark.startswith(self.held[-size:]) for mark in _CALL_STARTS):
                return size
        return 0


def _json_loads(text):
    """`json.loads`, with JSON nested too deep for the reader reported as the ValueError callers already handle."""
    try:
        return json.loads(text)
    except RecursionError as error:
        raise ValueError("JSON nested too deep") from error


def _braced_blocks(content, opening, closing):
    """The (start, end, text) of each `{...}` that follows `opening` and ends with the first `closing` after it.

    `opening` matches up to and including the `{`; `closing` matches a `}` and what ends the block. The text is from
    the `{` to the `}`. Blocks do not overlap. Linear: the closings are listed once.
    """
    closers = [(m.start(), m.end()) for m in closing.finditer(content)]
    starts = [start for start, _ in closers]
    position = 0
    while True:
        opened = opening.search(content, position)
        if not opened:
            return
        brace = opened.end() - 1
        # The first closing whose `}` comes after the `{`; none for this opening means none for the next ones either.
        found = bisect.bisect_right(starts, brace)
        if found == len(closers):
            return
        start, end = closers[found]
        yield opened.start(), end, content[brace : start + 1]
        position = end


def _xml_blocks(content):
    """The (start, end, name, body) of each `<function=name>...</function>`."""
    position = 0
    while True:
        opened = _XML_OPEN.search(content, position)
        if not opened:
            return
        close = content.find(_XML_CLOSE, opened.end())
        if close < 0:
            return
        end = close + len(_XML_CLOSE)
        yield opened.start(), end, opened.group(1), content[opened.end() : close]
        position = end


def _marked_calls(content):
    """The (start, end, name, arguments) of each call written after the mark of another family (`_MARK`). Linear: each
    mark is read once, from where it stands, up to the next one."""
    marks = [(m.start(), m.end()) for m in _MARK.finditer(content)]
    for index, (start, after) in enumerate(marks):
        limit = marks[index + 1][0] if index + 1 < len(marks) else len(content)
        part = content[after:limit]
        named = _MARK_NAME.match(part)
        opened = named or _MARK_START.match(part)
        if not opened:
            continue
        try:
            data, end = _DECODER.raw_decode(part, opened.end())
        except (ValueError, RecursionError):
            continue
        if named:
            yield start, after + end, named.group(1), data
            continue
        for call in data if isinstance(data, list) else [data]:
            if isinstance(call, dict):
                yield start, after + end, call.get("name"), call.get("arguments", call.get("parameters", {}))


def _bare_json_block(content):
    """The whole answer when it is one JSON object starting with a "name" key: (start, end, text), else None."""
    opened = _BARE_JSON.match(content)
    closed = content.rstrip()
    if opened and closed.endswith("}") and len(closed) - 1 >= opened.end(1):
        return 0, len(content), content[opened.start(1) : len(closed)]
    return None


# Below this many billions of parameters a model is not given the form tool: measured on 2026-12-25 (six everyday requests,
# two quizzes), one of 7 billion opened a form instead of answering « what can you do for me? » and « write a short mail »,
# and neither it nor one of 1.7 called it for a quiz. The questions it writes in its answer become a form all the same.
FORM_BILLIONS = 8
WEB_TOOLS = {"web_chercher", "web_lire"}
# Tools whose result is only read by the model (never copied into the conversation).
INTERNAL_TOOLS = WEB_TOOLS


def mode_tools(r):
    """The tools sent to the model: those of the mode (see modes.py).

    Without web if the "Web" box is unchecked or in offline mode, without the image tool if it is not connected.
    """
    excluded = modes.excluded_tools(r.get("mode"), [t["function"]["name"] for t in _m.TOOLS])
    if not r.get("web", True) or offline.is_active():
        excluded |= WEB_TOOLS
    # Tools switched off by the user (Settings > Tools).
    excluded |= set(r.get("outils_desactives") or [])
    # Small window: the tools another one covers leave their room to the conversation; at 4,096 tokens, a core only
    # (ADR 0018).
    excluded |= tool_table.spare_tools(r.get("num_ctx"))
    if not _m.TOOL_URL:
        excluded |= modes.IMAGE_TOOLS
    if int(r.get("num_ctx") or 0) and int(r["num_ctx"]) <= tool_table.SMALL_WINDOW:
        # The suggestion of a connector comes after the conversation on a small window (about 130 tokens of its definition).
        excluded.add("suggerer_connecteur")
    if int(r.get("num_ctx") or 0) and int(r["num_ctx"]) <= tool_table.TINY_WINDOW:
        # 4,096 tokens: a core only (ADR 0018); the model asks its questions in its answer.
        excluded.add("demander")
    if 0 < news.model_billions(r.get("modele")) < FORM_BILLIONS:
        excluded.add("demander")
    if not r.get("_about_lutin") or r.get("_mission") or r.get("_sans_personne"):
        # Only in a conversation that asked about Lutin: elsewhere its definition would take room for nothing.
        excluded.add("aide_lutin")
    if not r.get("fiche_active"):
        # Short conversation: no progress sheet yet (fiche_active).
        excluded.add("suivi")
    elif r.get("fiche_scribe", True) and int(r.get("num_ctx") or 0) and int(r["num_ctx"]) <= tool_table.TINY_WINDOW:
        # 4,096 tokens: the scribe keeps the sheet, the tool (240 tokens, 6% of the window) gives up its room
        # (ADR 0019, ADR 0018 decision 9).
        excluded.add("suivi")
    if not r.get("_mission"):
        # These two tools only exist during a long mission.
        excluded |= {"mission_terminer", "mission_bloquee", "confier"}
    else:
        # Nobody is there to answer a form during a mission: it notes its questions in its sheet.
        excluded.add("demander")
        if not r.get("_equipe"):
            excluded.add("confier")  # an agent of a team only, and `outils_desactives` says which one (`team._tools`)
    if r.get("_sans_personne"):
        # Nor in a scheduled task, an automatic reply or a team seat (lutin.forms).
        excluded.add("demander")
    from .. import addons

    from .. import map_jobs

    project = r.get("_project") or ""
    if not map_jobs.offered(project):
        # The map of the project (ADR 0038): only when it is on (or paused) and holds a node; its sources are read
        # again, and asked about, under the same condition (ADR 0039), or when the project's files are indexed.
        excluded |= {"carte", "decisions"}
        if not map_jobs.files_indexed(project):
            excluded |= {"lire_source", "sous_question"}
    if not addons.actif("comfyui"):
        # The ComfyUI tools only exist if the add-on is enabled.
        excluded |= {"comfy_modeles", "comfy_generer"}
    if not addons.actif("voicestudio"):
        # Same for the voice tools.
        excluded |= {"voix_liste", "voix_parler", "voix_transcrire", "voix_cloner"}
    if not addons.actif("acestep"):
        # And for the music one.
        excluded.add("musique_generer")
    if not addons.actif("blender"):
        # And for the Blender ones (ADR 0045).
        excluded |= {"blender_scene", "blender_rendre", "blender_script"}
    tools = [t for t in _m.TOOLS if t["function"]["name"] not in excluded]
    if "commande_suivie" in excluded:
        # No followed job the model could not read back (V2 X-3): the command is waited for, as before.
        tools = [_without_follow(t) if t["function"]["name"] == "executer" else t for t in tools]
    if not r.get("_sans_mcp") and not modes.without_tools(r.get("mode")):
        try:
            # MCP connectors: only the tools allowed one by one (see mcp.py), within their share of the window.
            tools += mcp.exposed_tools(
                modes.read_only(r.get("mode")), budget=connector_budget(r), aside=r.get("_connectors_off") or ()
            )
        except Exception as error:  # noqa: BLE001  (a broken connector must not prevent answering)
            _m.log_event(f"Connecteurs MCP : liste impossible ({error!r}).")
    if any(t["function"]["name"] == "comfy_generer" for t in tools):
        try:
            from .. import addons_comfyui

            tools = [addons_comfyui.adapt_tool(t) if t["function"]["name"] == "comfy_generer" else t for t in tools]
        except Exception as error:  # noqa: BLE001  (the tool stays usable with its general description)
            _m.log_event(f"Outil d'images : description adaptée impossible ({error!r}).")
    return tools


def connector_budget(r):
    """The characters the connectors' tools may take in the request: a share of the window (None when it is not known).

    Ten connector tools are about 3,000 tokens: a third of an 8,192-token window, and without this bound forty of them
    took more than a 4,096-token window had."""
    if not r.get("num_ctx"):
        return None
    return prompt_layout.share_budget(r["num_ctx"], prompt_layout.CONNECTOR_SHARE, 1500, 10**9)


def announce_connector_tools(r, emit, conversation):
    """Tell the person, once per conversation and per count, that some connector tools did not fit the window."""
    from .context import TOLD

    try:
        left = mcp.left_out_for_budget(
            modes.read_only(r.get("mode")), connector_budget(r), aside=r.get("_connectors_off") or ()
        )
    except Exception:  # noqa: BLE001  (a broken connector list must not prevent answering)
        return
    if not left or TOLD["connecteurs"].get(conversation) == left:
        return
    TOLD["connecteurs"][conversation] = left
    emit(
        {
            "type": "info",
            "texte": _t(
                "{} outil(s) de connecteur laissé(s) de côté pour tenir dans la fenêtre de contexte ({} jetons). Une fenêtre plus grande (Réglages › Général › Réponses) les rend tous disponibles."
            ).format(left, r["num_ctx"]),
        }
    )


def _without_follow(tool):
    """`executer` without its `suivre` parameter (a copy: the shared definitions stay whole)."""
    function = dict(tool["function"])
    parameters = dict(function["parameters"])
    parameters["properties"] = {k: v for k, v in parameters["properties"].items() if k != "suivre"}
    function["parameters"] = parameters
    return dict(tool, function=function)


def _compact(text):
    return re.sub(r"\s+", " ", str(text or ""))


def extract_text_calls(content, allowed=None, sources=""):
    """Find the tool calls a model wrote in its answer instead of using the intended mechanism, to run them.

    Some models write their tool call in the answer (<tool_call>{...}</tool_call>, <function=name><parameter=...>, the
    mark of another family, or a lone JSON block). Returns (calls, text without the calls).
    `sources`: what the model just read (tool results, attached documents). A call block found there word for word is
    a QUOTATION (a booby-trapped document containing a fake tool call): it is never executed.
    """
    names = set(allowed) if allowed is not None else {t["function"]["name"] for t in _m.TOOLS}
    calls, spans = [], []
    read = _compact(sources)

    def is_quoted(raw):
        return bool(read) and _compact(raw) in read

    def add(name, args, span):
        if isinstance(name, str) and name in names:
            calls.append({"function": {"name": name, "arguments": args}})
            spans.append(span)

    for start, end, block in _braced_blocks(content, _TAG_OPEN, _TAG_CLOSE):
        if is_quoted(content[start:end]) or is_quoted(block):
            continue
        try:
            data = _json_loads(block)
        except ValueError:
            continue
        if isinstance(data, dict):
            add(data.get("name"), data.get("arguments", data.get("parameters", {})), (start, end))
    for start, end, name, body in _xml_blocks(content):
        if is_quoted(content[start:end]):
            continue
        add(name, dict(re.findall(r"<parameter=([A-Za-z_]+)>\s*(.*?)\s*</parameter>", body, re.S)), (start, end))
    for start, end, name, args in _marked_calls(content):
        # Without the mark too: the document may hold the call alone, the model adding the mark.
        raw = _MARK.sub("", content[start:end], count=1)
        if not is_quoted(raw):
            add(name, args, (start, end))
    # A JSON block is a call only if it is (almost) the whole answer: an example quoted in an explanation must not run.
    if not calls:
        # The whole answer being a bare object is tried first: it starts at the very beginning, before any fence.
        bare = _bare_json_block(content)
        for start, end, raw in [bare] if bare else _braced_blocks(content, _FENCE_OPEN, _FENCE_CLOSE):
            if is_quoted(raw):
                continue
            try:
                data = _json_loads(raw)
            except ValueError:
                continue
            if (
                isinstance(data, dict)
                and ("arguments" in data or "parameters" in data)
                and len(content) - (end - start) < 60
            ):
                add(data.get("name"), data.get("arguments", data.get("parameters", {})), (start, end))
    clean = content
    for start, end in sorted(set(spans), reverse=True):
        clean = clean[:start] + clean[end:]
    return calls, re.sub(r"</?tool_call>", "", clean).strip()


# At most four reads at once: the disk, not the processor, is the limit.
READS_TOGETHER = 4


def grouped_reads(calls, prepare, execute, allowed):
    """Start together the calls of one step that only READ (tool_table.batchable) and follow each other.

    Returns {position: Future}. Everything else stays sequential, and the loop keeps the order of the calls for the
    events and for the conversation. A lone read is not started ahead: there is nothing to gain. A read started ahead
    that the loop finally does not want (repeated call, stop) is simply ignored: it changed nothing.
    """
    from concurrent.futures import ThreadPoolExecutor

    readable = tool_table.batchable()
    groups, current = [], []
    for position, call in enumerate(calls):
        name = (call.get("function") or {}).get("name", "")
        if name in readable and name in allowed:
            current.append((position, name, (call.get("function") or {}).get("arguments")))
        else:
            if len(current) > 1:
                groups.append(current)
            current = []
    if len(current) > 1:
        groups.append(current)
    if not groups:
        return {}
    ahead = {}
    pool = ThreadPoolExecutor(max_workers=READS_TOGETHER, thread_name_prefix="lecture")
    try:
        for group in groups:
            for position, name, raw in group:
                # The pool's threads are not the turn's: they get its work folder (F-3a).
                ahead[position] = pool.submit(_context.carry(lambda n=name, b=raw: execute(n, prepare(n, b))))
    finally:
        # The reads started finish; the loop waits for each in turn.
        pool.shutdown(wait=False)
    return ahead


# Tools whose main argument is a string: a model sometimes sends it "bare", without an object around it.
SINGLE_PARAMETER = {
    "executer": "commande",
    "commande_suivie": "id",
    "memoriser": "note",
}


NEIGHBOUR_NAMES = {
    "command": "commande",
    "cmd": "commande",
    "path": "chemin",
    "file": "chemin",
    "filepath": "chemin",
    "filename": "chemin",
    "folder": "dossier",
    "directory": "dossier",
    "dir": "dossier",
    "content": "contenu",
    "text": "contenu",
    "pattern": "motif",
    "query": "requete",
    "old": "ancien",
    "new": "nouveau",
}


def _neighbour_names(args, properties):
    """A model sometimes writes "command" or "path" instead of "commande" or "chemin": we attach the parameter it
    meant, only if the tool declares it and the arguments lack it."""
    if not properties:
        return args
    fixed = dict(args)
    for wrong, right in NEIGHBOUR_NAMES.items():
        if wrong in fixed and wrong not in properties and right in properties and right not in fixed:
            fixed[right] = fixed.pop(wrong)
    return fixed


def check_arguments(name, args, parameters=None):
    """Check a call's arguments against the tool's schema (CONTEXT_RESEARCH.md, proposal 8).

    A missing or empty required field, an unreadable integer, and the tool is not run; the model gets an error that
    says what to fix, with the expected shape. Before, "lire" without a path read "." and answered "file not found",
    without saying the path was missing. Raises ToolError; nothing if all is well.
    """
    parameters = parameters if isinstance(parameters, dict) else {}
    properties = parameters.get("properties") or {}
    missing = [
        k
        for k in (parameters.get("required") or [])
        if args.get(k) is None or (isinstance(args.get(k), str) and not args[k].strip())
    ]
    unreadable = [
        k
        for k, v in args.items()
        if (properties.get(k) or {}).get("type") == "integer"
        and v not in (None, "")
        and not isinstance(v, bool)
        and not (isinstance(v, int) or (isinstance(v, str) and v.strip().lstrip("-").isdigit()))
    ]
    if not missing and not unreadable:
        return
    shape = (
        "{"
        + ", ".join(
            '"{}": {}'.format(k, "…" if (properties.get(k) or {}).get("type") != "integer" else "1")
            for k in (parameters.get("required") or [])
        )
        + "}"
    )
    parts = []
    if missing:
        parts.append(_t("argument obligatoire manquant : {}").format(", ".join(f"« {k} »" for k in missing)))
    if unreadable:
        parts.append(_t("nombre entier attendu pour {}").format(", ".join(f"« {k} »" for k in unreadable)))
    raise _m.ToolError(
        _t("Appel de « {} » non lancé : {}. Rappelle l'outil avec ses arguments, par exemple {}.").format(
            name, " ; ".join(parts), shape
        ),
        category=failures.VALIDATION,
    )


def normalize_arguments(name, args, parameters=None):
    """A tool call's arguments as a dictionary, whatever the model sent.

    An object, JSON text, a bare string, "key=value", a list, nothing.
    `parameters`: the tool's schema (properties and required fields), to know which parameter a bare string belongs to.
    Rule: "key=value" is read as such only if EVERY key is a parameter of the tool; otherwise it is text to attach to
    the main argument ("echo a=b" is a command, not {"echo a": "b"}).
    """
    parameters = parameters if isinstance(parameters, dict) else {}
    properties = set(parameters.get("properties") or {})
    required = list(parameters.get("required") or [])
    main = (
        required[0]
        if len(required) == 1
        else (next(iter(properties)) if len(properties) == 1 else SINGLE_PARAMETER.get(name))
    )
    if isinstance(args, dict):
        return _neighbour_names(args, properties)
    if args is None:
        return {}
    if isinstance(args, str):
        text = args.strip()
        try:
            parsed = _json_loads(text)
        except ValueError:
            parsed = None
            decoded = False
        else:
            decoded = True
        if decoded:
            if isinstance(parsed, dict):
                return _neighbour_names(parsed, properties)
            return {main: parsed if isinstance(parsed, str) else text} if main and parsed is not None else {}
        pieces = list(text.split("&"))
        pairs = [p.split("=", 1) for p in pieces if "=" in p]
        if properties and pairs and len(pairs) == len(pieces) and all(k.strip() in properties for k, _ in pairs):
            # "commande=dir&shell=cmd"
            return {k.strip(): v for k, v in pairs}
        return {main: text} if main and text else {}
    if isinstance(args, (int, float)) and not isinstance(args, bool):
        return {main: str(args)} if main else {}
    return {}


def arguments_summary(name, args):
    """A call's arguments in a few words, for the line that replaces its result: the path, the command, the query."""
    for key in ("chemin", "commande", "motif", "requete", "url", "dossier"):
        if isinstance(args.get(key), str) and args[key].strip():
            value = " ".join(args[key].split())
            return "{}={}".format(key, value[:80] + ("…" if len(value) > 80 else ""))
    return ""


def removed_result_line(name, args, size):
    """The line that replaces a tool result of a finished request (ADR 0019).

    The tool, its arguments, its size, and how to find it again.
    """
    arguments = arguments_summary(name, args)
    return _t(
        "[Résultat de « {} »{} : {} caractères, retiré du contexte une fois la demande finie. S'il te sert encore, relis-le (« lire ») ou retrouve-le (« rappeler » avec ici=true).]"
    ).format(name, " (" + arguments + ")" if arguments else "", size)


def bound_result(conv, ctx, name, result):
    """A tool result as it enters the conversation.

    At most the share of the window the turn leaves it (ADR 0019, decision 5), cut in the middle with a header that
    says how to get the rest. The full text of a cut result goes to the archive, where "rappeler" (ici=true) finds it;
    a file is re-read with "lire".
    """
    ceiling = ctx.get("plafond_resultat") or _m.READ_MAX + 2000
    if name == "lire_source" and ctx.get("plafond_source"):
        ceiling = ctx["plafond_source"]  # its own share of the window, already kept by the reading (ADR 0039)
    if prompt_layout.json_length(result) <= ceiling:
        return result
    if name in ("lire", "lire_plusieurs"):
        how = _t("relis la partie qui manque avec « lire » (debut et fin)")
    elif name == "lire_source":
        how = _t("relis la partie qui manque avec « lire_source » (debut et fin)")
    elif (
        "rappeler" in ctx.get("outils_autorises", ())
        and conv.get("id")
        and archive.add_result(conv["id"], name, result)
    ):
        how = _t("le texte complet est gardé : appelle « rappeler » avec ici=true et des mots de la partie qui manque")
    else:
        how = _t("relance l'outil avec une demande plus précise")
    return prompt_layout.cut_middle(
        result,
        ceiling,
        lambda removed: (
            _t("[Résultat coupé au milieu pour tenir dans la fenêtre : {} caractères sur {} retirés ; {}.]").format(
                removed, len(result), how
            )
            + "\n"
        ),
    )[0]


def _run_calls(conv, r, emit, ctx, stop, calls, tools, guard):
    """The tools the model asked for, in the order of the calls.

    Guard against loops, execution (the approval is asked inside the tool), result given back to the model and shown
    to the page, conversation saved after each tool.
    """

    def schema(name):
        return next((t["function"].get("parameters") for t in tools if t["function"]["name"] == name), None)

    def launch(name, args):
        # A badly formed call is not run: the model gets what it must fix.
        check_arguments(name, args, schema(name))
        return _m.call_tool(name, args, ctx)

    ahead = grouped_reads(
        calls, lambda name, raw: normalize_arguments(name, raw, schema(name)), launch, ctx["outils_autorises"]
    )
    for position, call in enumerate(calls):
        # Stop requested: the remaining calls get an answer, to keep a coherent conversation.
        if stop.is_set():
            for other in calls[position:]:
                conv["messages"].append(
                    {
                        "role": "tool",
                        "tool_name": (other.get("function") or {}).get("name", ""),
                        "content": "Interrompu par l'utilisateur.",
                    }
                )
            raise _m.TurnStopped()
        function = call.get("function") or {}
        name = function.get("name", "")
        args = normalize_arguments(name, function.get("arguments"), schema(name))
        repeats = guard.compter(name, args)
        tool_start = time.monotonic()
        # The failure category of this call (RUNTIME-011): from the error raised, or marked by a refusal in `ctx`.
        category = ""
        ctx.pop("failure_category", None)
        # A box checked or unchecked during the answer counts from this tool.
        _m.refresh_approvals(ctx)
        turn_state.phase(conv["id"], turn_state.TOOL, name)
        # a call that can change something is an action with its id, in its events and in the action log (EXECUTION-002)
        action_id = actions.new_id() if actions.changes(name) else ""
        repeated = ""
        emit(
            dict(
                {
                    "type": "outil",
                    "nom": name,
                    "args": {
                        k: (v if not isinstance(v, str) or len(v) < 300 else v[:300] + "...") for k, v in args.items()
                    },
                },
                **({"action": action_id} if action_id else {}),
            )
        )
        try:
            # The same call for the umpteenth time: we no longer execute, we say to move on.
            if repeats >= guard.seuils.call:
                emit(
                    {
                        "type": "info",
                        "texte": _t(
                            "↻ Le modèle refait le même appel ({} fois) : je lui dis de passer à autre chose."
                        ).format(repeats),
                        "quiet": "",
                    }
                )
                result = loop_detection.Guard.message(repeats)
            elif name not in ctx["outils_autorises"]:
                raise _m.ToolError(
                    "L'outil « {} » n'est pas disponible ici (mode ou option désactivés). Outils disponibles : {}.".format(
                        name, ", ".join(sorted(ctx["outils_autorises"]))
                    ),
                    category=failures.PERMISSION,
                )
            elif ctx.get("etape_plan") and not plan_step.allowed(name):
                raise _m.ToolError(plan_step.refusal(name), category=failures.PERMISSION)
            elif position in ahead:
                # Read at the same time as the neighbouring reads; the order of the events stays that of the calls.
                result = ahead[position].result()
            elif action_id and (earlier := actions.repeat_of(ctx, name, args)) is not None:
                # the same write again in this turn, the file still as it left it: not done twice
                repeated = earlier["id"]
                ctx["action_id"] = action_id
                _m.record_action(ctx, name, args, "déjà fait (" + repeated + ")")
                result = (
                    _t(
                        "Déjà fait dans ce tour (action {}) : le fichier contient déjà ce changement, rien n'a été refait. S'il reste une erreur, elle est ailleurs : relis les lignes concernées avant de changer autre chose. Résultat de la première fois :"
                    ).format(repeated)
                    + "\n"
                    + str(earlier["result"])
                )
            else:
                ctx["action_id"] = action_id
                result = launch(name, args)
        except _m.TurnStopped:
            ctx.pop("action_id", None)
            for other in calls[position:]:
                conv["messages"].append(
                    {
                        "role": "tool",
                        "tool_name": (other.get("function") or {}).get("name", ""),
                        "content": "Interrompu par l'utilisateur.",
                    }
                )
            raise
        except _m.ToolError as error:
            result = "Erreur : " + str(error)
            category = failures.classify(error)
        except Exception as error:  # noqa: BLE001
            _m.log_event(f"Outil « {name} » : erreur inattendue {error!r}")
            result = "Erreur inattendue : " + str(error)[:300]
            category = failures.classify(error)
        category = ctx.pop("failure_category", None) or category
        ctx.pop("action_id", None)
        if action_id and not repeated:
            actions.record(ctx, name, args, action_id, result, failed=bool(category) or bool(ctx.get("essai")))
        if repeats >= guard.seuils.call:
            guard.refuser(name, args)
        else:
            # A result that changes is not a loop.
            guard.noter_resultat(name, args, result)
            # The same tool failing again and again, whatever its arguments: told to change its approach; searches
            # one after another without reading or acting: told to read or answer (RUNTIME-008).
            result = guard.noter_erreur(name, guard.noter_recherche(name, result))
            # a file really changed: the next identical calls are new ones
            guard.noter_changement(name, result)
        # A secret in the result (a key in a file, a command that prints one): held for this turn, so the model can use
        # it now; reported to the person; masked wherever the conversation is written (ADR 0037).
        secret_line = turn_secrets.note(conv["id"], result, turn_secrets.source_of(name, args))
        observatory.record(
            "outil",
            conv["id"],
            outil=name,
            duree_ms=int((time.monotonic() - tool_start) * 1000),
            ok=not str(result).startswith(("Erreur", "Interrompu")),
            modele=r["modele"],
            detail=str(result)[:100] if str(result).startswith("Erreur") else "",
        )
        # Images produced by the tool (and where they are), shown in the conversation.
        media, media_files = (
            ctx.pop("medias", []),
            ctx.pop("medias_fichiers", {}),
        )
        extra = {"medias": media, "medias_fichiers": media_files} if media else {}
        # Documents and media created: a card (open, download, delete) under the message.
        attached = [produced_files.entry(c) for c in ctx.pop("fichiers_joints", [])][:8]
        if attached:
            extra["fichiers_joints"] = attached
        try:
            produced_files.save(
                [dict(e, genre="fichier") for e in attached]
                + [produced_files.image_entry(i, media_files.get(i)) for i in media if media_files.get(i)],
                conv["id"],
            )
        except Exception as error:  # noqa: BLE001  (housekeeping registry: never hinder an answer)
            _m.log_event(f"Registre des fichiers créés : {error!r}")
        # Web search is for the assistant, not to fill the conversation: it is up to it to draw the answer. Its marker
        # can come after the warning lines of hidden characters and of a possible injection (E-4, SECURITY-009).
        heads = [line[:60] for line in result.split("\n", 3)[:3]]
        shown = (
            _t("(résultat transmis à l'assistant, non affiché)")
            if (name in INTERNAL_TOOLS or mcp.is_tool(name))
            and any("CONTENU WEB NON FIABLE" in head or mcp.MARKER in head for head in heads)
            else result[:1500]
        )
        # The category travels to the event's envelope (events.Log), not to the page.
        emit(
            dict(
                {"type": "resultat", "nom": name, "texte": shown},
                **extra,
                **({"category": category} if category else {}),
                **({"action": action_id} if action_id else {}),
                **({"deja_fait": repeated} if repeated else {}),
            )
        )
        if secret_line:
            # under the result, outside its folded block; kept on the message for when the conversation is reopened
            emit({"type": "info", "texte": secret_line})
            extra[turn_secrets.FIELD] = secret_line
        conv["messages"].append(
            dict({"role": "tool", "tool_name": name, "content": bound_result(conv, ctx, name, result)}, **extra)
        )
        # Saved at every step: a PC crash in the middle of a request only loses the current step.
        _m.conv_write(conv)
