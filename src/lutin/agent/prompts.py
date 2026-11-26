"""Texts and templates sent to the model: the reminders added after a failed answer, the chat templates that refuse tools
(and the text form of the tools for them), and the system instructions of a conversation."""

from .. import mission as _mission
from .. import images as _images
from .. import modes as _modes
from .. import tool_table as _tool_table
from .. import prompt_layout as _disposition
from .. import claude_project as _pc
from ..i18n import t as _t
from datetime import datetime
import json
import re
from .. import core as _m
from .. import agent  # names that tests replace on lutin.agent are read through it at call time


EMPTY_REMINDER = "Ta dernière réponse était vide. Réponds maintenant à la demande de l'utilisateur, en t'appuyant sur ce que tu viens de lire ou de faire, ou appelle l'outil nécessaire."
REPETITION_REMINDER = "Ta réflexion tournait en rond (les mêmes phrases revenaient). Ne réfléchis plus : réponds maintenant directement et brièvement à la demande de l'utilisateur."
CALL_REMINDER = "Ton dernier appel d'outil était mal formé et a été rejeté. Recommence en appelant l'outil avec des arguments simples ; pour un long contenu, fais plusieurs petits appels."


# Le gabarit de conversation du modèle (jinja, dans le modèle lui-même) refuse les outils ou le rôle « tool » : Ollama répond 400 « Unable to generate parser for this template »
# (certains Mistral : « Only user, system and assistant roles are supported », ou « roles must alternate »). Ce n'est ni un plantage ni un appel mal écrit : ce modèle ne peut pas servir avec des outils.
RE_TEMPLATE = re.compile(
    r"Unable to generate parser|raise_exception|roles? (are|must)|chat template|jinja|template", re.I
)
TEMPLATE_WITHOUT_TOOLS = set()  # modèles dont le gabarit refuse les outils (gardé aussi dans gabarits.json, pour ne pas refaire l'essai à chaque démarrage)


def _templates_file():
    return _m.DATA / "gabarits.json"


def known_templates():
    TEMPLATE_WITHOUT_TOOLS.update(str(x) for x in (_m.read_json(_templates_file(), []) or []) if isinstance(x, str))
    return TEMPLATE_WITHOUT_TOOLS


def record_template(modele):
    TEMPLATE_WITHOUT_TOOLS.add(modele)
    try:
        _m.write_atomic(_templates_file(), json.dumps(sorted(TEMPLATE_WITHOUT_TOOLS)))
    except OSError:
        pass


TEXT_TOOLS_FORMAT = (
    "Pour appeler un outil, réponds UNIQUEMENT par une ligne de cette forme, sans autre texte :\n"
    '<tool_call>{"name": "NOM_DE_L_OUTIL", "arguments": {"parametre": "valeur"}}</tool_call>\n'
    "Si aucun outil n'est utile, réponds normalement en texte, sans <tool_call>. Le résultat de l'outil te revient dans le message suivant.\n"
    'Exemple : pour lire le fichier src/app.py, réponds : <tool_call>{"name": "lire", "arguments": {"chemin": "src/app.py"}}</tool_call>'
)


def text_tools_block(outils):
    """Les outils décrits dans la consigne d'un modèle dont /api/show n'annonce pas les outils (proposition 8 de CONTEXT_RESEARCH.md, « UnTooled ») : une
    ligne par outil (nom, arguments, première phrase) et la forme d'un appel, lu ensuite par `extract_text_calls`. Mesuré au banc le 22/11/2026
    (tools/measure_tool_prompt.py, gemma3:4b sur 4 096 jetons) : les appels possibles passent tous (0 avant, aucun outil envoyé), et la ligne prend
    387 jetons de prompt contre 955 pour les schémas entiers, à réussite égale. La balise ne sert qu'à ces modèles : sur un modèle dont le gabarit
    lit lui-même les appels (Qwen par Ollama), écrire <tool_call> sans `tools` dans la requête coupe la réponse (« EOF »)."""
    lignes = []
    for t in outils:
        f = t.get("function") or {}
        parametres = f.get("parameters") or {}
        requis = set(parametres.get("required") or [])
        arguments = ", ".join(nom + ("" if nom in requis else "?") for nom in (parametres.get("properties") or {}))
        premiere = (f.get("description") or "").split(". ")[0].split("\n")[0][:110]
        lignes.append("- {}({}) : {}".format(f.get("name", ""), arguments, premiere))
    return "Tu as ces outils :\n" + "\n".join(lignes) + "\n\n" + TEXT_TOOLS_FORMAT


def flatten_without_tools(corps):
    """Le même échange sans outils ni rôle « tool » : un résultat d'outil devient un message de l'utilisateur, un appel d'outil une phrase, et deux messages de même rôle à la suite sont fusionnés
    (les gabarits les plus stricts exigent l'alternance utilisateur / assistant). Ce que le modèle a lu reste donc sous ses yeux, en texte.
    Les images d'un message (et la marque de la demande en cours) le suivent : avant, un modèle sans outils qui voit ne les recevait jamais."""
    sortie = []
    for m in corps.get("messages", []):
        role, texte = m.get("role"), str(m.get("content") or "")
        if role == "tool":
            role, texte = "user", "[" + _t("Résultat de l'outil") + " " + str(m.get("tool_name") or "") + "]\n" + texte
        elif role == "assistant" and m.get("tool_calls"):
            appels = ", ".join(str((c.get("function") or {}).get("name") or "") for c in m["tool_calls"])
            texte = (texte + "\n" if texte else "") + "[" + _t("Appel de l'outil") + " " + appels + "]"
        elif role not in ("system", "user", "assistant"):
            role = "user"
        garde = {k: m[k] for k in ("images", _images.CURRENT) if m.get(k)}
        if sortie and sortie[-1]["role"] == role and role != "system":
            sortie[-1]["content"] += "\n\n" + texte
            if garde.get("images"):
                sortie[-1]["images"] = list(sortie[-1].get("images") or []) + list(garde["images"])
            if garde.get(_images.CURRENT):
                sortie[-1][_images.CURRENT] = True
        else:
            sortie.append(dict({"role": role, "content": texte}, **garde))
    return {k: v for k, v in dict(corps, messages=sortie).items() if k != "tools"}


CONTEXT_SHARE = 0.05  # part de la fenêtre que CONTEXTE.md peut prendre (décision du mainteneur, 2026-11-19 : le borner selon la fenêtre)
MIN_CONTEXT = 600  # caractères relus au moins, même sur une toute petite fenêtre


def context_limit(num_ctx):
    """Les caractères de CONTEXTE.md relus à chaque requête : 5 % de la fenêtre, jamais moins de CONTEXTE_MIN ni plus de LIMITE_CONTEXTE. Sur 4 096
    jetons, le texte livré (763 jetons) prenait 19 % de la fenêtre ; il est entier dès 16 384 jetons. Le fichier n'est pas modifié : seul ce que le
    modèle en relit change, et la coupure est dite (COUPURES)."""
    if not num_ctx:
        return _m.CONTEXT_LIMIT
    return max(MIN_CONTEXT, min(_m.CONTEXT_LIMIT, int(num_ctx * CONTEXT_SHARE * _disposition.CHARS_PER_TOKEN)))


def system_instructions(r):
    contexte, memoire = _m.read_memory("CONTEXTE.md"), _m.read_memory("MEMOIRE.md")
    mode = _modes.instruction(r["mode"])
    skills = _m.list_skills()
    bloc_skills = ""
    if skills:
        lignes = "\n".join(
            "- skills/{} : {}{}".format(
                nom, titre, (_t(" — à lire quand ") + d) if (d := _m.skill_description(nom)) else ""
            )
            for nom, titre in skills
        )
        bloc_skills = (
            _t(
                "\n\n# SKILLS (fiches du projet, à lire avec l'outil « lire » quand le sujet t'est demandé)\n"
                "Ces fiches décrivent le projet de l'utilisateur (univers, règles, outil). Lis-les au moment où tu en as besoin, pas avant.\n"
            )
            + lignes
            + "\n"
        )
    return (
        _t(
            "Tu es Lutin, l'assistant local de l'utilisateur. Tu réponds dans la langue de l'utilisateur, de façon directe et concise. Tu disposes d'outils pour lire et modifier le projet : utilise-les plutôt que de deviner. "
            "Chaque modification de fichier garde une sauvegarde de l'ancienne version et passe par l'accord de l'utilisateur, sauf s'il a activé l'accord automatique.\n\n"
        )
        + mode
        + _t("\n\n# CONTEXTE DU PROJET (memoire/CONTEXTE.md)\n")
        + _m.bound_context(contexte, context_limit(r.get("num_ctx") or 0))
        + _t("\n\n# NOTES DURABLES (memoire/MEMOIRE.md)\n")
        + (_m.memory_text(memoire) or _t("(aucune pour l'instant)"))
        + bloc_skills
        + (_mission.instruction_system() if r.get("_mission") else "")
        + (
            ""
            if r.get("mode") in ("discussion", "recherche")
            else _t(
                "\n\n# CRÉER UN FICHIER\nQuand on te demande de créer ou d'écrire un fichier (docker-compose, script, configuration, document), appelle l'outil « ecrire » avec le chemin et le contenu complet, y compris après une recherche web. Ne te contente pas de montrer le contenu dans ta réponse."
            )
        )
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
        + _pc.prompt_block(_m.ROOT)
        + plan_block(r)
        + _t("\n\nDate : ")
        + datetime.now().strftime("%Y-%m-%d")
        + _t(". Dossier du projet : ")
        + str(_m.ROOT)
        + engine_line(r)
    )


def engine_line(r):
    """Le moteur et le modèle qui répondent, dits au modèle : sans cela, interrogé, il le déduisait de ce qu'il voyait (le code de Lutin, une liste de
    processus où TabbyAPI s'appelle python.exe) et affirmait tourner sur Ollama alors qu'ExLlamaV3 répondait (mainteneur, 2026-11-21)."""
    try:
        nom = agent.local_engine(r).nom
    except Exception:  # noqa: BLE001  (une phrase de plus ne doit jamais empêcher de répondre)
        return ""
    ailleurs = _t(", par une autre machine appairée") if r.get("machine") else ""
    return _t(
        "\nTu tournes sur le moteur {}{}, modèle {}. Si on te le demande, c'est la réponse : ne le déduis pas du code ni des processus de la machine."
    ).format(_t(nom), ailleurs, r.get("modele") or "?")


def plan_block(r):
    """Le plan du projet dans le prompt (un quart de la fenêtre au plus, 6 500 caractères au plus) : le modèle sait où chercher sans dix recherches."""
    sans_lister = "lister" in _tool_table.spare_tools(
        r.get("num_ctx")
    )  # fenêtre minuscule : « lister » n'est pas envoyé (ADR 0018)
    plan = _m.plan_text(
        min(_m.PLAN_MAX, int(r["num_ctx"] * 0.25)),
        "  ... (suite : « executer » avec dir ou ls)" if sans_lister else None,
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
