"""Texts and templates sent to the model: the reminders added after a failed answer, the chat templates that refuse
tools (and the text form of the tools for them), and the system instructions of a conversation."""

from .. import answer_style
from .. import forms
from .. import mission
from .. import images
from .. import modes
from .. import tool_table
from .. import prompt_layout
from .. import claude_project  # noqa: F401  (tests patch it here)
from .. import memory_core, projects
from ..i18n import t as _t
from datetime import datetime
import json
import re
from .. import app_context as _context
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import agent  # names that tests replace on lutin.agent are read through it at call time


EMPTY_REMINDER = "Ta dernière réponse était vide. Réponds maintenant à la demande de l'utilisateur, en t'appuyant sur ce que tu viens de lire ou de faire, ou appelle l'outil nécessaire."
REPETITION_REMINDER = "Ta réflexion tournait en rond (les mêmes phrases revenaient). Ne réfléchis plus : réponds maintenant directement et brièvement à la demande de l'utilisateur."
CALL_REMINDER = "Ton dernier appel d'outil était mal formé et a été rejeté. Recommence en appelant l'outil avec des arguments simples ; pour un long contenu, fais plusieurs petits appels."


# The model's chat template (jinja, inside the model itself) refuses the tools or the "tool" role: Ollama answers 400
# "Unable to generate parser for this template" (some Mistral: "Only user, system and assistant roles are
# supported", or "roles must alternate"). It is neither a crash nor a badly written call: this model cannot be used
# with tools the usual way: they are described to it in words (`text_tools_block`).
RE_TEMPLATE = re.compile(
    r"Unable to generate parser|raise_exception|roles? (are|must)|only user, system and assistant|(chat|prompt|go) template|jinja"
    r"|unexpected role|tool call ids?|\btemplate:|template (error|invalid|parse|parsing|rendering|execut)",
    re.I,
)
# Models whose template refuses the tools (also kept in gabarits.json, so the test is not redone at every start).
# Up to 3.0.0rc3 the file was a plain list, and held models refused for the order of the messages alone (Mistral): it is
# not read any more, those models are tried again.
TEMPLATE_WITHOUT_TOOLS = set()
# Models whose template only wants the messages in another order (`message_order`): they keep their tools.
TEMPLATE_IN_ORDER = set()
RE_ORDER = re.compile(r"alternate|after role|unexpected role|must be at the beginning|non-empty|must start with", re.I)


def _templates_file():
    return _m.DATA / "gabarits.json"


def known_templates():
    """The models whose template refuses tools (read from gabarits.json and kept in memory)."""
    kept = _m.read_json(_templates_file(), {})
    for name, models in (("text_tools", TEMPLATE_WITHOUT_TOOLS), ("in_order", TEMPLATE_IN_ORDER)):
        listed = kept.get(name) if isinstance(kept, dict) else None
        models.update(str(x) for x in listed or () if isinstance(x, str))
    return TEMPLATE_WITHOUT_TOOLS


def needs_order(model):
    """Does the template of this model refuse messages that are not in turn? Learnt from its first refusal."""
    known_templates()
    return model in TEMPLATE_IN_ORDER


def record_template(model, order=False):
    """Remember that the model's template refuses tools (`order`: only the order of the messages), in memory and in
    gabarits.json."""
    known_templates()
    (TEMPLATE_IN_ORDER if order else TEMPLATE_WITHOUT_TOOLS).add(model)
    try:
        _m.write_atomic(
            _templates_file(),
            json.dumps({"text_tools": sorted(TEMPLATE_WITHOUT_TOOLS), "in_order": sorted(TEMPLATE_IN_ORDER)}),
        )
    except OSError:
        pass


TEXT_TOOLS_FORMAT = (
    "Pour appeler un outil, réponds UNIQUEMENT par une ligne de cette forme, sans autre texte :\n"
    '<tool_call>{"name": "NOM_DE_L_OUTIL", "arguments": {"parametre": "valeur"}}</tool_call>\n'
    "Si aucun outil n'est utile, réponds normalement en texte, sans <tool_call>. Le résultat de l'outil te revient dans le message suivant.\n"
    'Exemple : pour lire le fichier src/app.py, réponds : <tool_call>{"name": "lire", "arguments": {"chemin": "src/app.py"}}</tool_call>'
)


def text_tools_block(tools):
    """The tools described in the instruction of a model whose /api/show does not announce tools.

    (Proposal 8 of CONTEXT_RESEARCH.md, "UnTooled".) One line per tool (name, arguments, first sentence) and the form
    of a call, read afterwards by `extract_text_calls`. Measured on the bench (tools/measure_tool_prompt.py, gemma3:4b
    on 4,096 tokens): every possible call passes (0 before, no tool sent), and the line takes 387 prompt tokens
    against 955 for the whole schemas, with equal success. The tag is only for these models: on a model whose
    template reads the calls itself (Qwen through Ollama), writing <tool_call> without `tools` in the request cuts
    the answer short ("EOF").
    """
    lines = []
    for t in tools:
        f = t.get("function") or {}
        parameters = f.get("parameters") or {}
        required = set(parameters.get("required") or [])
        arguments = ", ".join(name + ("" if name in required else "?") for name in (parameters.get("properties") or {}))
        first = (f.get("description") or "").split(". ")[0].split("\n")[0][:110]
        lines.append("- {}({}) : {}".format(f.get("name", ""), arguments, first))
    return "Tu as ces outils :\n" + "\n".join(lines) + "\n\n" + TEXT_TOOLS_FORMAT


def with_text_tools(messages, tools):
    """The same messages, with the tools described in the instruction (`text_tools_block`)."""
    block = text_tools_block(tools)
    if messages and messages[0].get("role") == "system":
        return [dict(messages[0], content=(messages[0].get("content") or "") + "\n\n" + block), *messages[1:]]
    return [{"role": "system", "content": block}, *messages]


def flatten_without_tools(body):
    """The same exchange without tools or "tool" role.

    A tool result becomes a user message, a tool call a sentence, and two messages of the same role in a row are
    merged (the strictest templates require user / assistant alternation). What the model read thus stays in front of
    it, as text. The images of a message (and the mark of the current request) follow it: before, a model without
    tools that sees never received them.
    """
    output = []
    for m in body.get("messages", []):
        role, text = m.get("role"), str(m.get("content") or "")
        if role == "tool":
            role, text = "user", "[" + _t("Résultat de l'outil") + " " + str(m.get("tool_name") or "") + "]\n" + text
        elif role == "assistant" and m.get("tool_calls"):
            calls = ", ".join(str((c.get("function") or {}).get("name") or "") for c in m["tool_calls"])
            text = (text + "\n" if text else "") + "[" + _t("Appel de l'outil") + " " + calls + "]"
        elif role not in ("system", "user", "assistant"):
            role = "user"
        kept = {k: m[k] for k in ("images", images.CURRENT) if m.get(k)}
        if output and output[-1]["role"] == role and role != "system":
            output[-1]["content"] += "\n\n" + text
            if kept.get("images"):
                output[-1]["images"] = list(output[-1].get("images") or []) + list(kept["images"])
            if kept.get(images.CURRENT):
                output[-1][images.CURRENT] = True
        else:
            output.append(dict({"role": role, "content": text}, **kept))
    return {k: v for k, v in dict(body, messages=output).items() if k != "tools"}


# Share of the window CONTEXTE.md may take (the maintainer's decision: bound it by the window).
CONTEXT_SHARE = 0.05
# Characters re-read at least, even on a very small window.
MIN_CONTEXT = 600


def context_limit(num_ctx):
    """The characters of CONTEXTE.md re-read with every request: 5% of the window, never less than MIN_CONTEXT nor
    more than CONTEXT_LIMIT.

    On 4,096 tokens, the shipped text (763 tokens) took 19% of the window; it is whole from 16,384 tokens. The file is
    not modified: only what the model re-reads changes, and the cut is announced (CUTS_TOLD).
    """
    if not num_ctx:
        return _m.CONTEXT_LIMIT
    return max(MIN_CONTEXT, min(_m.CONTEXT_LIMIT, int(num_ctx * CONTEXT_SHARE * prompt_layout.CHARS_PER_TOKEN)))


def _flagged(r, block, source):
    """A block of retrieved text (durable notes, the skill list) with a warning first when it holds an injection; the
    request then keeps no automatic approval (SECURITY-009, `agent/turn._ask_approval`)."""
    from .. import prompt_injection

    if not block:
        return block
    block, found = prompt_injection.flag_block(block, source)
    if found:
        r["_injection_lue"] = prompt_injection.source_name(source)
    return block


SKILL_TITLE_MAX = 100
SKILLS_MIN, SKILLS_MAX = 500, 9000


def _skill_lines(skills, room):
    """The skill lines that fit `room` characters, and how many skills there are in all.

    The skills that say when to read them come first (the person wrote that sentence for the model), then the others, in
    the order of their names; what is chosen is shown in the order of the names, so the text stays the same from one
    request to the next while nothing changes (ADR 0013)."""
    lines = [
        (
            "- skills/{} : {}{}".format(
                name, title[:SKILL_TITLE_MAX], (_t(" — à lire quand ") + d) if (d := _m.skill_description(name)) else ""
            ),
            bool(d),
        )
        for name, title in skills
    ]
    order = sorted(range(len(lines)), key=lambda i: (not lines[i][1], i))
    kept, used = set(), 0
    for i in order:
        size = len(lines[i][0]) + 1
        if used + size > room:
            break
        kept.add(i)
        used += size
    return [lines[i][0] for i in sorted(kept)], len(lines)


def _skills_block(r):
    """The skill list of the system message: the titles only, within a share of the window."""
    aside = set(r.get("_skills_off") or ())  # by the project (projects.PRESET)
    skills = [skill for skill in _m.list_skills() if skill[0] not in aside]
    if not skills:
        return ""
    from .. import invisible_text

    room = prompt_layout.share_budget(r.get("num_ctx"), prompt_layout.SKILLS_SHARE, SKILLS_MIN, SKILLS_MAX)
    shown, total = _skill_lines(skills, room)
    # a title or a « read when » line is read by the model in every conversation: its hidden characters are shown (E-4)
    lines = invisible_text.reveal("\n".join(shown))[0]
    lines = _flagged(r, lines, "skill")
    if len(shown) < total:
        lines += "\n" + _t("[{} fiches en tout, {} ici : « rappeler » retrouve les autres.]").format(total, len(shown))
    return (
        _t(
            "\n\n# SKILLS (fiches du projet, à lire avec l'outil « lire » quand le sujet t'est demandé)\n"
            "Ces fiches décrivent le projet de l'utilisateur (univers, règles, outil). Lis-les au moment où tu en as besoin, pas avant.\n"
        )
        + lines
        + "\n"
    )


def system_instructions(r):
    """The system message: persona, mode, project context, durable notes, skills and the engine line."""
    context, notes = _m.read_memory("CONTEXTE.md"), _m.read_memory("MEMOIRE.md")
    mode = modes.instruction(r["mode"])
    skills_block = _skills_block(r)
    return (
        _t(
            "Tu es Lutin, l'assistant local de l'utilisateur. Tu réponds dans la langue de l'utilisateur, de façon directe et concise. Tu disposes d'outils pour lire et modifier le projet : utilise-les plutôt que de deviner. "
            "Chaque modification de fichier garde une sauvegarde de l'ancienne version et passe par l'accord de l'utilisateur, sauf s'il a activé l'accord automatique.\n\n"
        )
        + mode
        + _t("\n\n# CONTEXTE DU PROJET (memoire/CONTEXTE.md)\n")
        + _m.bound_context(context, context_limit(r.get("num_ctx") or 0))
        + _t("\n\n# NOTES DURABLES (memoire/MEMOIRE.md)\n")
        + (_flagged(r, memory_core.user_block(notes, r.get("num_ctx")), "memory") or _t("(aucune pour l'instant)"))
        + skills_block
        + (mission.instruction_system() if r.get("_mission") else "")
        + (
            ""
            if r.get("mode") in ("discussion", "recherche")
            else _t(
                "\n\n# CRÉER UN FICHIER\nQuand on te demande de créer ou d'écrire un fichier (docker-compose, script, configuration, document), crée-le vraiment, y compris après une recherche web. Deux façons, au choix, qui reviennent au même :\n- court : appelle l'outil « ecrire » avec le chemin et le contenu complet ;\n- long (plus d'une cinquantaine de lignes) : écris-le en clair dans ta réponse, dans un bloc ```langage fichier=chemin/du/fichier. Lutin l'enregistre à ta place : rien à échapper, et pas d'appel à « ecrire » en plus.\nUn contenu montré sans « fichier= » n'est pas enregistré."
            )
        )
        + questions_block(r)
        + (
            _t(
                "\n\n# ESSAI À BLANC\nTes écritures et tes commandes ne sont PAS exécutées : c'est une simulation, l'utilisateur voit ce que tu proposes. Propose ce que tu ferais (fichiers, contenu, commandes), sans insister ni réessayer. Ce que tu simules n'existe PAS ensuite : un fichier « créé » ici ne se relira pas, une commande « lancée » n'a rien produit. Ne dis jamais que c'est fait : conclus par « voici ce que je ferais ». Lire et chercher fonctionnent normalement.\n"
            )
            if r.get("essai_a_blanc")
            else ""
        )
        + (
            _t(
                "\n\n# DÉBUT DE LA CONVERSATION\nLes premiers échanges ne sont plus tous sous tes yeux (fiche de suivi ou résumé). Pour retrouver un détail précis (une décision, un nom, un chiffre, un texte), appelle « rappeler » avec quelques mots-clés et ici=true : ne le devine pas.\n"
            )
            if r.get("rappel_ici")
            else ""
        )
        + projects.instructions_block(r.get("_project", ""), _context.root(), r.get("num_ctx"))
        + _flagged(r, memory_core.project_block(r.get("_project", ""), r.get("num_ctx")), "memory")
        + _flagged(r, map_index_line(r), "memory")
        + projects.claude_block(_context.root(), r.get("num_ctx"))
        + plan_block(r)
        + answer_style.instruction_block(r)
        + _t("\n\nDate : ")
        + datetime.now().strftime("%Y-%m-%d")
        + _t(". Dossier du projet : ")
        + str(_context.root())
        + engine_line(r)
    )


def map_index_line(r):
    """One line that tells the model the project has a map (ADR 0039): its topics' titles, never a summary. None
    without tools, or when the person switched `carte` off."""
    from .. import map_jobs

    if modes.without_tools(r.get("mode")) or "carte" in (r.get("outils_desactives") or ()):
        return ""
    return map_jobs.index_line(r.get("_project") or "", r.get("num_ctx"))


def questions_block(r):
    """How to put questions to the person (lutin.forms, 2.1): with the form tool when it is sent, otherwise written the way
    the page reads them as a form. Without it, models wrote their questions as plain text (a level test, a quiz). None
    in a mission nor in a turn nobody watches (scheduled task, automatic reply): nobody is there to answer."""
    if r.get("_mission") or r.get("_sans_personne"):
        return ""
    from .tool_calls import mode_tools

    if any(tool["function"]["name"] == forms.TOOL for tool in mode_tools(dict(r, _sans_mcp=True))):
        return _t(
            "\n\n# QUESTIONS À L'UTILISATEUR\nQuand tu as des questions à poser à l'utilisateur (préciser sa demande, choisir, valider, tester son niveau ou ses connaissances, quiz), appelle « demander » au lieu de les écrire : il y répond dans un formulaire (choix, cases à cocher, texte, oui/non). Pour un quiz, une question par entrée avec ses options, sans « defaut »."
        )
    # Short and without a sample of the form: a small model copied « ? a) b) c) » under answers that needed no question.
    return _t(
        "\n\n# QUESTIONS À L'UTILISATEUR\nQuand il te manque une information, demande-la à la fin de ta réponse, une question par ligne, numérotée."
    )


def engine_line(r):
    """The engine and model that answer, told to the model.

    Without it, when asked, the model deduced it from what it saw (Lutin's code, a process list where TabbyAPI is
    called python.exe) and claimed to run on Ollama while ExLlamaV3 was answering.
    """
    try:
        name = agent.local_engine(r).name
    except Exception:  # noqa: BLE001  (one more sentence must never prevent answering)
        return ""
    elsewhere = _t(", par une autre machine appairée") if r.get("machine") else ""
    return _t(
        "\nTu tournes sur le moteur {}{}, modèle {}. Si on te le demande, c'est la réponse : ne le déduis pas du code ni des processus de la machine."
    ).format(_t(name), elsewhere, r.get("modele") or "?")


def plan_block(r):
    """The project plan in the prompt (a quarter of the window at most, 6,500 characters at most).

    The model knows where to look without ten searches.
    """
    # Tiny window: "lister" is not sent (ADR 0018).
    without_listing = "lister" in tool_table.spare_tools(r.get("num_ctx"))
    # The map is taken once per turn (`r` is the turn's own copy of the settings): a background rebuild that lands
    # between two steps must not change the system message, or the engine reads the whole conversation again (ADR 0013).
    # The background thread replaces the sections, it never edits them in place, so holding them is enough.
    sections = r.get("_plan_sections")
    if sections is None:
        # Kept per conversation while the files stay the same: an edit must not move the start of the request.
        sections = r["_plan_sections"] = _m.conversation_sections(r.get("_conversation"))
    plan = _m.plan_text(
        min(_m.PLAN_MAX, int(r["num_ctx"] * 0.25)),
        "  ... (suite : « executer » avec dir ou ls)" if without_listing else None,
        sections,
    )
    if not plan:
        return ""
    return (
        _t(
            "\n\n# PLAN DU PROJET (dossiers, fichiers, taille en lignes et fonctions principales ; il peut être en retard de quelques minutes : vérifie avec « lire » avant de modifier)\n"
        )
        + plan
        + "\n"
    )


# The state this module keeps, declared for a new context and its conformance test (ADR 0014, stage 3).
_context.register(__name__, TEMPLATE_WITHOUT_TOOLS, TEMPLATE_IN_ORDER)
