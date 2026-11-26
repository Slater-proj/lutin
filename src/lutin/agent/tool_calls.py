"""Tools and tool calls: the tools a mode offers, the calls written as text by models without native tools, the checking and
repair of their arguments, and the run of one round of calls (grouped reads, bounded results)."""

from .. import archive as _archive
from .. import loop_detection as _boucles
from .. import observatory as _observatoire
from .. import mcp as _mcp
from .. import produced_files as _fichiers
from .. import offline as _hl
from .. import modes as _modes
from .. import tool_table as _tool_table
from .. import turn_state as _etat_tour
from .. import prompt_layout as _disposition
from ..i18n import t as _t
import json
import re
import time
from .. import core as _m


RE_TAG_CALL = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.S)


RE_XML_CALL = re.compile(r"<function=([A-Za-z_]+)>(.*?)</function>", re.S)


RE_JSON_CALL = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```|^\s*(\{\s*\"name\".*\})\s*$", re.S)


WEB_TOOLS = {"web_chercher", "web_lire"}
INTERNAL_TOOLS = WEB_TOOLS  # outils dont le résultat n'est lu que par le modèle (jamais recopié dans la conversation)


def mode_tools(r):
    """Les outils envoyés au modèle : ceux du mode (voir modes.py), sans web si la case « Web » est décochée ou en mode hors ligne, sans l'outil d'images s'il n'est pas branché."""
    exclus = _modes.excluded_tools(r.get("mode"), [t["function"]["name"] for t in _m.TOOLS])
    if not r.get("web", True) or _hl.is_active():
        exclus |= WEB_TOOLS
    exclus |= set(r.get("outils_desactives") or [])  # outils coupés par l'utilisateur (Réglages > Outils)
    exclus |= _tool_table.spare_tools(
        r.get("num_ctx")
    )  # petite fenêtre : les outils qu'un autre couvre laissent leur place à la conversation ; à 4 096 jetons, un noyau seulement (ADR 0018)
    if not _m.TOOL_URL:
        exclus |= _modes.IMAGE_TOOLS
    if not r.get("fiche_active"):
        exclus.add("suivi")  # conversation courte : pas encore de fiche de suivi (fiche_active)
    elif r.get("fiche_scribe", True) and int(r.get("num_ctx") or 0) and int(r["num_ctx"]) <= _tool_table.TINY_WINDOW:
        exclus.add(
            "suivi"
        )  # 4 096 jetons : le scribe tient la fiche, l'outil (240 jetons, 6 % de la fenêtre) laisse sa place (ADR 0019, ADR 0018 décision 9)
    if not r.get("_mission"):
        exclus |= {"mission_terminer", "mission_bloquee"}  # ces deux outils n'existent que pendant une mission longue
    from .. import addons

    if not addons.actif("comfyui"):
        exclus |= {"comfy_modeles", "comfy_generer"}  # les outils de ComfyUI n'existent que si l'addon est activé
    if not addons.actif("voicestudio"):
        exclus |= {"voix_liste", "voix_parler", "voix_transcrire", "voix_cloner"}  # idem pour les outils de voix
    if not addons.actif("acestep"):
        exclus.add("musique_generer")  # et pour celui de la musique
    outils = [t for t in _m.TOOLS if t["function"]["name"] not in exclus]
    if not _modes.without_tools(r.get("mode")):
        try:
            outils += _mcp.exposed_tools(
                _modes.read_only(r.get("mode"))
            )  # connecteurs MCP : seulement les outils autorisés un par un (voir mcp.py)
        except Exception as erreur:  # noqa: BLE001  (un connecteur en panne ne doit pas empêcher de répondre)
            _m.log_event(f"Connecteurs MCP : liste impossible ({erreur!r}).")
    if any(t["function"]["name"] == "comfy_generer" for t in outils):
        try:
            from .. import addons_comfyui

            outils = [addons_comfyui.adapt_tool(t) if t["function"]["name"] == "comfy_generer" else t for t in outils]
        except Exception as erreur:  # noqa: BLE001  (l'outil reste utilisable avec sa description générale)
            _m.log_event(f"Outil d'images : description adaptée impossible ({erreur!r}).")
    return outils


def _compact(texte):
    return re.sub(r"\s+", " ", str(texte or ""))


def extract_text_calls(contenu, autorises=None, sources=""):
    """Certains modèles écrivent leur appel d'outil dans la réponse (<tool_call>{...}</tool_call>, <function=nom><parameter=...>, ou un bloc JSON seul)
    au lieu d'utiliser le mécanisme prévu : on le retrouve pour l'exécuter. Renvoie (appels, texte sans les appels).
    `sources` : ce que le modèle vient de lire (résultats d'outils, documents joints). Un bloc d'appel qui s'y trouve mot pour mot est une CITATION (un document piégé qui contient un faux appel d'outil) : il n'est jamais exécuté."""
    noms = set(autorises) if autorises is not None else {t["function"]["name"] for t in _m.TOOLS}
    appels, morceaux = [], []
    lu = _compact(sources)

    def cite(brut):
        return bool(lu) and _compact(brut) in lu

    def ajouter(nom, args, span):
        if nom in noms:
            appels.append({"function": {"name": nom, "arguments": args}})
            morceaux.append(span)

    for m in RE_TAG_CALL.finditer(contenu):
        if cite(m.group(0)) or cite(m.group(1)):
            continue
        try:
            d = json.loads(m.group(1))
        except ValueError:
            continue
        if isinstance(d, dict):
            ajouter(d.get("name"), d.get("arguments", d.get("parameters", {})), m.span())
    for m in RE_XML_CALL.finditer(contenu):
        if cite(m.group(0)):
            continue
        ajouter(
            m.group(1), dict(re.findall(r"<parameter=([A-Za-z_]+)>\s*(.*?)\s*</parameter>", m.group(2), re.S)), m.span()
        )
    if not appels:  # un bloc JSON n'est un appel que s'il est (presque) toute la réponse : un exemple cité dans une explication ne doit pas s'exécuter
        for m in RE_JSON_CALL.finditer(contenu):
            brut = m.group(1) or m.group(2)
            if cite(brut):
                continue
            try:
                d = json.loads(brut)
            except ValueError:
                continue
            if (
                isinstance(d, dict)
                and ("arguments" in d or "parameters" in d)
                and len(contenu) - (m.end() - m.start()) < 60
            ):
                ajouter(d.get("name"), d.get("arguments", d.get("parameters", {})), m.span())
    net = contenu
    for debut, fin in sorted(morceaux, reverse=True):
        net = net[:debut] + net[fin:]
    return appels, re.sub(r"</?tool_call>", "", net).strip()


READS_TOGETHER = 4  # au plus quatre lectures à la fois : le disque, pas le processeur, est la limite


def grouped_reads(appels, preparer, executer, autorises):
    """Les appels d'une même étape qui ne font que LIRE (tool_table.batchable) et se suivent sont lancés ensemble : {position: Future}. Tout le reste reste séquentiel,
    et la boucle garde l'ordre des appels pour les évènements et pour la conversation. Une lecture seule n'est pas lancée d'avance : il n'y a rien à gagner.
    Une lecture lancée d'avance dont la boucle ne veut finalement pas (appel répété, arrêt) est simplement ignorée : elle n'a rien changé."""
    from concurrent.futures import ThreadPoolExecutor
    from .. import tool_table

    lisibles = tool_table.batchable()
    groupes, courant = [], []
    for position, appel in enumerate(appels):
        nom = (appel.get("function") or {}).get("name", "")
        if nom in lisibles and nom in autorises:
            courant.append((position, nom, (appel.get("function") or {}).get("arguments")))
        else:
            if len(courant) > 1:
                groupes.append(courant)
            courant = []
    if len(courant) > 1:
        groupes.append(courant)
    if not groupes:
        return {}
    avance = {}
    bassin = ThreadPoolExecutor(max_workers=READS_TOGETHER, thread_name_prefix="lecture")
    try:
        for groupe in groupes:
            for position, nom, brut in groupe:
                avance[position] = bassin.submit(lambda n=nom, b=brut: executer(n, preparer(n, b)))
    finally:
        bassin.shutdown(wait=False)  # les lectures lancées se terminent ; la boucle attend chacune à son tour
    return avance


SINGLE_PARAMETER = {
    "executer": "commande",
    "memoriser": "note",
}  # outils dont l'argument principal est une chaîne : un modèle l'envoie parfois « nue », sans objet autour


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


def _neighbour_names(args, proprietes):
    """Un modèle écrit parfois « command » ou « path » au lieu de « commande » ou « chemin » : on rattache le paramètre qu'il voulait dire, seulement s'il est déclaré par l'outil et absent des arguments."""
    if not proprietes:
        return args
    corrige = dict(args)
    for faux, vrai in NEIGHBOUR_NAMES.items():
        if faux in corrige and faux not in proprietes and vrai in proprietes and vrai not in corrige:
            corrige[vrai] = corrige.pop(faux)
    return corrige


def check_arguments(nom, args, parametres=None):
    """Les arguments d'un appel contrôlés contre le schéma de l'outil (CONTEXT_RESEARCH.md, proposition 8) : un champ obligatoire absent ou vide, un
    entier illisible, et l'outil n'est pas lancé ; le modèle reçoit une erreur qui dit quoi corriger, avec la forme attendue. Avant, « lire » sans
    chemin lisait « . » et répondait « fichier introuvable », sans dire que le chemin manquait. ErreurOutil ; rien si tout va bien."""
    parametres = parametres if isinstance(parametres, dict) else {}
    proprietes = parametres.get("properties") or {}
    manquants = [
        k
        for k in (parametres.get("required") or [])
        if args.get(k) is None or (isinstance(args.get(k), str) and not args[k].strip())
    ]
    illisibles = [
        k
        for k, v in args.items()
        if (proprietes.get(k) or {}).get("type") == "integer"
        and v not in (None, "")
        and not isinstance(v, bool)
        and not (isinstance(v, int) or (isinstance(v, str) and v.strip().lstrip("-").isdigit()))
    ]
    if not manquants and not illisibles:
        return
    forme = (
        "{"
        + ", ".join(
            '"{}": {}'.format(k, "…" if (proprietes.get(k) or {}).get("type") != "integer" else "1")
            for k in (parametres.get("required") or [])
        )
        + "}"
    )
    parties = []
    if manquants:
        parties.append(_t("argument obligatoire manquant : {}").format(", ".join(f"« {k} »" for k in manquants)))
    if illisibles:
        parties.append(_t("nombre entier attendu pour {}").format(", ".join(f"« {k} »" for k in illisibles)))
    raise _m.ToolError(
        _t("Appel de « {} » non lancé : {}. Rappelle l'outil avec ses arguments, par exemple {}.").format(
            nom, " ; ".join(parties), forme
        )
    )


def normalize_arguments(nom, args, parametres=None):
    """Les arguments d'un appel d'outil sous forme de dictionnaire, quoi que le modèle ait envoyé (objet, texte JSON, chaîne nue, « clé=valeur », liste, rien).
    `parametres` : le schéma de l'outil (propriétés et champs obligatoires), pour savoir à quel paramètre rattacher une chaîne nue.
    Règle : « clé=valeur » n'est lu comme tel que si CHAQUE clé est un paramètre de l'outil ; sinon c'est du texte à rattacher à l'argument principal
    (« echo a=b » est une commande, pas {"echo a": "b"})."""
    parametres = parametres if isinstance(parametres, dict) else {}
    proprietes = set(parametres.get("properties") or {})
    requis = list(parametres.get("required") or [])
    principal = (
        requis[0]
        if len(requis) == 1
        else (next(iter(proprietes)) if len(proprietes) == 1 else SINGLE_PARAMETER.get(nom))
    )
    if isinstance(args, dict):
        return _neighbour_names(args, proprietes)
    if args is None:
        return {}
    if isinstance(args, str):
        texte = args.strip()
        try:
            lu = json.loads(texte)
        except ValueError:
            lu = None
            decode = False
        else:
            decode = True
        if decode:
            if isinstance(lu, dict):
                return _neighbour_names(lu, proprietes)
            return {principal: lu if isinstance(lu, str) else texte} if principal and lu is not None else {}
        morceaux = [p for p in texte.split("&")]
        paires = [p.split("=", 1) for p in morceaux if "=" in p]
        if proprietes and paires and len(paires) == len(morceaux) and all(k.strip() in proprietes for k, _ in paires):
            return {k.strip(): v for k, v in paires}  # « commande=dir&shell=cmd »
        return {principal: texte} if principal and texte else {}
    if isinstance(args, (int, float)) and not isinstance(args, bool):
        return {principal: str(args)} if principal else {}
    return {}


def arguments_summary(nom, args):
    """Les arguments d'un appel en quelques mots, pour la ligne qui remplace son résultat : le chemin, la commande, la requête."""
    for cle in ("chemin", "commande", "motif", "requete", "url", "dossier"):
        if isinstance(args.get(cle), str) and args[cle].strip():
            valeur = " ".join(args[cle].split())
            return "{}={}".format(cle, valeur[:80] + ("…" if len(valeur) > 80 else ""))
    return ""


def removed_result_line(nom, args, taille):
    """La ligne qui remplace un résultat d'outil d'une demande finie (ADR 0019) : l'outil, ses arguments, sa taille, et comment le retrouver."""
    arguments = arguments_summary(nom, args)
    return _t(
        "[Résultat de « {} »{} : {} caractères, retiré du contexte une fois la demande finie. S'il te sert encore, relis-le (« lire ») ou retrouve-le (« rappeler » avec ici=true).]"
    ).format(nom, " (" + arguments + ")" if arguments else "", taille)


def bound_result(conv, ctx, nom, resultat):
    """Le résultat d'un outil tel qu'il entre dans la conversation : au plus la part de la fenêtre que lui laisse le tour (ADR 0019, décision 5), coupé au
    milieu avec un en-tête qui dit comment avoir le reste. Le texte complet d'un résultat coupé va à l'archive, où « rappeler » (ici=true) le retrouve ;
    un fichier se relit avec « lire »."""
    plafond = ctx.get("plafond_resultat") or _m.READ_MAX + 2000
    if _disposition.json_length(resultat) <= plafond:
        return resultat
    if nom in ("lire", "lire_plusieurs"):
        comment = _t("relis la partie qui manque avec « lire » (debut et fin)")
    elif (
        "rappeler" in ctx.get("outils_autorises", ())
        and conv.get("id")
        and _archive.add_result(conv["id"], nom, resultat)
    ):
        comment = _t(
            "le texte complet est gardé : appelle « rappeler » avec ici=true et des mots de la partie qui manque"
        )
    else:
        comment = _t("relance l'outil avec une demande plus précise")
    return _disposition.cut_middle(
        resultat,
        plafond,
        lambda retires: (
            _t("[Résultat coupé au milieu pour tenir dans la fenêtre : {} caractères sur {} retirés ; {}.]").format(
                retires, len(resultat), comment
            )
            + "\n"
        ),
    )[0]


def _run_calls(conv, r, emit, ctx, stop, appels, outils, garde):
    """Les outils demandés par le modèle, dans l'ordre des appels : garde contre les boucles, exécution (l'accord se demande dans l'outil), résultat rendu au modèle et montré à la page,
    conversation enregistrée après chaque outil."""

    def schema(nom):
        return next((t["function"].get("parameters") for t in outils if t["function"]["name"] == nom), None)

    def lancer(nom, args):
        check_arguments(
            nom, args, schema(nom)
        )  # un appel mal formé n'est pas lancé : le modèle reçoit ce qu'il doit corriger
        return _m.call_tool(nom, args, ctx)

    avance = grouped_reads(
        appels, lambda nom, brut: normalize_arguments(nom, brut, schema(nom)), lancer, ctx["outils_autorises"]
    )
    for position, a in enumerate(appels):
        if (
            stop.is_set()
        ):  # arrêt demandé : les appels restants reçoivent une réponse, pour garder une conversation cohérente
            for b in appels[position:]:
                conv["messages"].append(
                    {
                        "role": "tool",
                        "tool_name": (b.get("function") or {}).get("name", ""),
                        "content": "Interrompu par l'utilisateur.",
                    }
                )
            raise _m.TurnStopped()
        f = a.get("function") or {}
        nom = f.get("name", "")
        args = normalize_arguments(nom, f.get("arguments"), schema(nom))
        repetitions = garde.compter(nom, args)
        debut_outil = time.monotonic()
        _m.refresh_approvals(ctx)  # une case cochée ou décochée pendant la réponse compte dès cet outil
        _etat_tour.phase(conv["id"], _etat_tour.TOOL, nom)
        emit(
            {
                "type": "outil",
                "nom": nom,
                "args": {
                    k: (v if not isinstance(v, str) or len(v) < 300 else v[:300] + "...") for k, v in args.items()
                },
            }
        )
        try:
            if (
                repetitions >= _boucles.CALL_THRESHOLD
            ):  # le même appel pour la énième fois : on n'exécute plus, on dit de passer à autre chose
                emit(
                    {
                        "type": "info",
                        "texte": _t(
                            "↻ Le modèle refait le même appel ({} fois) : je lui dis de passer à autre chose."
                        ).format(repetitions),
                    }
                )
                resultat = _boucles.Guard.message(repetitions)
            elif nom not in ctx["outils_autorises"]:
                raise _m.ToolError(
                    "L'outil « {} » n'est pas disponible ici (mode ou option désactivés). Outils disponibles : {}.".format(
                        nom, ", ".join(sorted(ctx["outils_autorises"]))
                    )
                )
            elif position in avance:
                resultat = avance[
                    position
                ].result()  # lu en même temps que les lectures voisines ; l'ordre des évènements reste celui des appels
            else:
                resultat = lancer(nom, args)
        except _m.TurnStopped:
            for b in appels[position:]:
                conv["messages"].append(
                    {
                        "role": "tool",
                        "tool_name": (b.get("function") or {}).get("name", ""),
                        "content": "Interrompu par l'utilisateur.",
                    }
                )
            raise
        except _m.ToolError as erreur:
            resultat = "Erreur : " + str(erreur)
        except Exception as erreur:  # noqa: BLE001
            _m.log_event(f"Outil « {nom} » : erreur inattendue {erreur!r}")
            resultat = "Erreur inattendue : " + str(erreur)[:300]
        if repetitions >= _boucles.CALL_THRESHOLD:
            garde.refuser(nom, args)
        else:
            garde.noter_resultat(nom, args, resultat)  # un résultat qui change n'est pas une boucle
            resultat = garde.noter_erreur(
                nom, resultat
            )  # the same tool failing again and again, whatever its arguments: told to change its approach
        _observatoire.record(
            "outil",
            conv["id"],
            outil=nom,
            duree_ms=int((time.monotonic() - debut_outil) * 1000),
            ok=not str(resultat).startswith(("Erreur", "Interrompu")),
            modele=r["modele"],
            detail=str(resultat)[:100] if str(resultat).startswith("Erreur") else "",
        )
        medias, fichiers = (
            ctx.pop("medias", []),
            ctx.pop("medias_fichiers", {}),
        )  # images produites par l'outil (et où elles sont), affichées dans la conversation
        extra = {"medias": medias, "medias_fichiers": fichiers} if medias else {}
        joints = [_fichiers.entry(c) for c in ctx.pop("fichiers_joints", [])][
            :8
        ]  # documents et médias créés : une carte (ouvrir, télécharger, supprimer) sous le message
        if joints:
            extra["fichiers_joints"] = joints
        try:
            _fichiers.save(
                [dict(e, genre="fichier") for e in joints]
                + [_fichiers.image_entry(i, fichiers.get(i)) for i in medias if fichiers.get(i)],
                conv["id"],
            )
        except Exception as erreur:  # noqa: BLE001  (le registre aide au ménage, il ne doit jamais gêner une réponse)
            _m.log_event(f"Registre des fichiers créés : {erreur!r}")
        affiche = (
            _t("(résultat transmis à l'assistant, non affiché)")
            if (nom in INTERNAL_TOOLS or _mcp.is_tool(nom))
            and ("CONTENU WEB NON FIABLE" in resultat[:60] or _mcp.MARKER in resultat[:60])
            else resultat[:1500]
        )  # la recherche web sert à l'assistant, pas à remplir la conversation : c'est à lui d'en tirer la réponse
        emit(dict({"type": "resultat", "nom": nom, "texte": affiche}, **extra))
        conv["messages"].append(
            dict({"role": "tool", "tool_name": nom, "content": bound_result(conv, ctx, nom, resultat)}, **extra)
        )
        _m.conv_write(
            conv
        )  # enregistré à chaque étape : un plantage du PC en pleine demande ne perd que l'étape en cours
