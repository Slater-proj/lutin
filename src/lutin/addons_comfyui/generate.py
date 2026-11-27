"""Generating an image, a video or a sound: workflow filling, model choice and the generation tool."""

import json
import re
import secrets
import time
from pathlib import Path

from .. import addons
from .. import core as _m
from ..i18n import t as _t
from .common import DEFAULT_TIMEOUT, IDENT, RE_MARKER, RE_WHOLE_MARKER, TYPES
from .models import family_of, list_models
from .process import ensure_comfyui, stop_comfyui


# --------------------------------------------------------------------------- générer
def fill_workflow(wf, valeurs):
    """Remplace les marques {nom} d'un workflow par leurs valeurs. Une marque qui occupe toute la valeur garde son type (nombre)."""
    if isinstance(wf, dict):
        return {k: fill_workflow(v, valeurs) for k, v in wf.items()}
    if isinstance(wf, list):
        return [fill_workflow(v, valeurs) for v in wf]
    if isinstance(wf, str):
        m = RE_WHOLE_MARKER.match(wf)
        if m and m.group(1) in valeurs:
            return valeurs[m.group(1)]
        return RE_MARKER.sub(lambda mo: str(valeurs[mo.group(1)]) if mo.group(1) in valeurs else mo.group(0), wf)
    return wf


def remaining_markers(wf):
    trouvees = set()
    if isinstance(wf, dict):
        for v in wf.values():
            trouvees |= remaining_markers(v)
    elif isinstance(wf, list):
        for v in wf:
            trouvees |= remaining_markers(v)
    elif isinstance(wf, str):
        trouvees |= set(RE_MARKER.findall(wf))
    return trouvees


def _integer(valeur, nom, mini, maxi, defaut):
    if valeur in (None, ""):
        return defaut
    try:
        n = int(float(valeur))
    except (TypeError, ValueError):
        raise _m.ToolError(_t("« {} » doit être un nombre.").format(nom))
    return max(mini, min(maxi, n))


def _installed(genre):
    return list(list_models().get("modeles", {}).get(genre, []))


def _matches(liste, voulu):
    """Le fichier installé qui correspond à ce que demande le modèle : le même nom, ou à la casse près, ou un seul fichier qui contient ces mots."""
    voulu = str(voulu).strip().lower()
    for n in liste:
        if n.lower() == voulu or n.lower().rsplit("/", 1)[-1] == voulu:
            return n
    contenant = [n for n in liste if voulu and voulu in n.lower()]
    return contenant[0] if len(contenant) == 1 else ""


TRIVIAL_WORDS = {
    "safetensors",
    "ckpt",
    "base",
    "fp8",
    "fp16",
    "fp32",
    "bf16",
    "dev",
    "pruned",
    "emaonly",
    "ema",
    "final",
    "model",
    "models",
    "checkpoint",
    "diffusion",
    "scaled",
    "lora",
    "vae",
}


def _named(nom, demande, message):
    """L'utilisateur a-t-il nommé ce modèle dans ses messages ? Par le nom que propose le modèle de langage, par le nom du fichier, ou par un mot distinctif du fichier (« sdxl », « flux »…)."""
    msg = str(message or "").lower()
    if not msg:
        return False
    racine = str(nom).rsplit("/", 1)[-1].lower().rsplit(".", 1)[0]
    mots = {str(demande).lower().strip(), racine} | {
        m for m in re.split(r"[^a-z0-9]+", racine) if len(m) >= 4 and m not in TRIVIAL_WORDS and not m.isdigit()
    }
    return any(m and m in msg for m in mots)


def choose_model(demande="", message="", detail=False):
    """(clé du workflow, nom du fichier) : un checkpoint → le workflow « image » ; un modèle de diffusion (Flux, Qwen-Image, Z-Image…) → celui de sa famille. Sans demande : le réglage, puis le premier modèle utilisable."""
    reglage = str(addons.settings(IDENT).get("modele") or "").strip()
    demande = str(demande or "").strip()
    checkpoints, diffusion = _installed("checkpoints"), _installed("diffusion_models")
    if not checkpoints and not diffusion:
        raise _m.ToolError(
            _t(
                "Je ne vois aucun modèle d'image dans ComfyUI (ni dans checkpoints ni dans diffusion_models) : l'utilisateur doit en installer un."
            )
        )
    ecarte = ""
    if reglage and demande:
        proposee = _matches(checkpoints, demande) or _matches(diffusion, demande) or demande
        if not _named(proposee, demande, message):
            ecarte, demande = (
                demande,
                "",
            )  # le modèle de langage propose un modèle que l'utilisateur n'a pas nommé : le réglage de l'utilisateur l'emporte

    def fin(r):
        return r + ((ecarte,) if detail else ())

    source_reglage = bool(reglage) and not demande
    demande = demande or reglage
    if demande:
        trouve = _matches(checkpoints, demande)
        if trouve:
            return fin(("image", trouve))
        trouve = _matches(diffusion, demande)
        if trouve:
            cle = family_of(trouve)
            if not cle:
                raise _m.ToolError(
                    _t(
                        "Je ne connais pas la famille du modèle « {} » (Flux, Qwen-Image et Z-Image sont gérés) : l'utilisateur peut coller son propre workflow dans « Flux… »."
                    ).format(trouve)
                )
            return fin((cle, trouve))
        raise _m.ToolError(
            _t("Le modèle « {} » n'est pas installé{}. Disponibles : {}").format(
                demande,
                _t(" (c'est le réglage de l'utilisateur)") if source_reglage else "",
                ", ".join((checkpoints + diffusion)[:25]),
            )
        )
    if checkpoints:
        return fin(("image", checkpoints[0]))
    for n in diffusion:
        if family_of(n):
            return fin((family_of(n), n))
    raise _m.ToolError(
        _t(
            "Aucun de tes modèles de diffusion n'est d'une famille que je connais (Flux, Qwen-Image, Z-Image) : {}"
        ).format(", ".join(diffusion[:15]))
    )


def resources_for(cle, flux_actuel):
    """Les fichiers dont le workflow a besoin en plus du modèle (encodeur de texte, VAE) : choisis parmi ceux qui sont installés, d'après les mots du flux (« ressources »)."""
    voulues = (flux_actuel.get("ressources") or {}).get(cle) or {}
    trouvees = {}
    for nom, (genre, mots) in {
        "clip": ("text_encoders", voulues.get("clip")),
        "clip2": ("text_encoders", voulues.get("clip2")),
        "vae": ("vae", voulues.get("vae")),
    }.items():
        if not mots:
            continue
        installes = _installed(genre)
        found = next((n for mot in mots for n in installes if mot.lower() in n.lower().rsplit("/", 1)[-1]), "")
        if not found:
            raise _m.ToolError(
                _t(
                    "Il me manque un fichier pour ce modèle : {} (dossier {}, nom contenant {}). L'utilisateur doit l'installer."
                ).format(
                    {"clip": _t("encodeur de texte"), "clip2": _t("second encodeur de texte"), "vae": "VAE"}[nom],
                    genre,
                    " / ".join(mots),
                )
            )
        trouvees[nom] = found
    return trouvees


def parameters(args, flux_actuel, type_):
    """Les valeurs mises dans le workflow : défauts du flux, réglage de l'addon, puis ce que le modèle a demandé (borné)."""
    base = dict((flux_actuel.get("parametres") or {}).get(type_) or {})
    prompt = str(args.get("prompt") or "").strip()
    if not prompt:
        raise _m.ToolError(_t("Il faut une description (« prompt »)."))
    v = {
        "prompt": prompt[:2000],
        "negatif": str(args.get("negatif") if args.get("negatif") is not None else base.get("negatif", ""))[:1000],
        "largeur": _integer(args.get("largeur"), "largeur", 64, 4096, int(base.get("largeur", 1024))),
        "hauteur": _integer(args.get("hauteur"), "hauteur", 64, 4096, int(base.get("hauteur", 1024))),
        "pas": _integer(args.get("pas"), "pas", 1, 150, int(base.get("pas", 25))),
        "graine": _integer(args.get("graine"), "graine", 0, 2**53, secrets.randbelow(2**40)),
    }
    v["largeur"], v["hauteur"] = v["largeur"] // 8 * 8, v["hauteur"] // 8 * 8
    try:
        v["cfg"] = max(
            1.0, min(30.0, float(args.get("cfg") if args.get("cfg") not in (None, "") else base.get("cfg", 6.5)))
        )
    except (TypeError, ValueError):
        raise _m.ToolError(_t("« {} » doit être un nombre.").format("cfg"))
    v["guidance"] = float(base.get("guidance", 3.5))
    v["decalage"] = float(base.get("decalage", 3.0))
    v["modele"] = str(args.get("modele") or addons.settings(IDENT).get("modele") or base.get("modele") or "").strip()
    return v


def generate_tool(args, ctx):
    """L'outil « comfy_generer » : image, vidéo ou son. Demande ton accord, libère la carte graphique, envoie le workflow et attend le résultat."""
    type_ = str(args.get("type") or "image").lower()
    if type_ not in TYPES:
        raise _m.ToolError(_t("Type inconnu : « {} » (image, video ou son).").format(type_))
    f = addons.stream(IDENT)
    ecrit = " ".join(
        str(m.get("content") or "")
        for m in ((ctx.get("conv") or {}).get("messages") or [])[-40:]
        if m.get("role") == "user"
    )  # ce que l'utilisateur a écrit : un modèle qu'il nomme lui-même est respecté
    if ctx.get("mission"):
        from .. import mission as _mission

        cahier = _mission.find(ctx["mission"]) or {}
        ecrit += (
            " " + str(cahier.get("cahier") or "") + " " + str(cahier.get("note") or "")
        )  # dans une mission, la demande est le cahier des charges
    cle, modele, ignore = (
        choose_model(args.get("modele"), ecrit, detail=True) if type_ == "image" else (type_, "", "")
    )  # image : le modèle choisi décide du workflow (checkpoint, Flux, Qwen-Image, Z-Image)
    wf = (f.get("workflows") or {}).get(cle)
    if not wf:
        raise _m.ToolError(
            _t(
                "Aucun workflow « {} » dans le flux de l'addon ComfyUI : l'utilisateur doit en coller un, ou revenir à la version livrée (Extensions > ComfyUI > Flux…)."
            ).format(cle)
        )
    v = parameters(args, f, cle)
    if modele:
        v["modele"] = modele
        v.update(resources_for(cle, f))
    complet = fill_workflow(wf, v)
    restantes = remaining_markers(complet)
    if restantes:
        raise _m.ToolError(
            _t("Le workflow contient des marques que Lutin ne sait pas remplir : {}.").format(
                ", ".join(sorted("{" + x + "}" for x in restantes))
            )
        )
    detail = _t("Description : {}\nTaille : {}×{} · modèle : {}").format(
        v["prompt"][:300], v["largeur"], v["hauteur"], v["modele"] or _t("(celui du workflow)")
    )
    auto = bool(
        ctx.get("auto_commandes")
    )  # générer lance ComfyUI et prend la carte graphique : la case « Commandes automatiques » vaut aussi pour cela
    if not ctx["accord"](
        _t("Générer {} avec ComfyUI").format(
            {"image": _t("une image"), "video": _t("une vidéo"), "son": _t("un son")}[type_]
        ),
        detail,
        "",
        auto=auto,
    ):
        from .. import tools

        return tools.refusal(ctx, _t("Refusé par l'utilisateur."))
    lance = ensure_comfyui(ctx.get("stop"))
    try:
        res = _submit_and_wait(f, v, complet, type_, ctx)
        if ignore:
            res += _t(
                "\nModèle utilisé : {} (réglage de l'utilisateur) ; le modèle « {} » que tu demandais n'a pas été retenu car l'utilisateur ne l'a pas nommé."
            ).format(modele, ignore)
        return res
    finally:
        if lance and addons.settings(IDENT).get("fermer_apres", "oui") != "non":
            stop_comfyui()  # ComfyUI rend la mémoire : le modèle de langage la retrouve à la prochaine question


def _join(fichiers, ctx):
    """Les fichiers qui ne sont pas des images (vidéo, son) : une carte sous le message pour les ouvrir, les télécharger ou les supprimer."""
    dossier = addons.settings(IDENT).get("dossier") or ""
    if not dossier:
        return
    sortie = (Path(dossier) / "output").resolve()
    for f_ in fichiers[:8]:
        try:
            p = (sortie / f_).resolve()
            if (
                sortie in p.parents
                and p.is_file()
                and p.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".gif")
            ):
                ctx.setdefault("fichiers_joints", []).append(str(p))
        except OSError:
            continue


def detail_error(corps):
    """Le diagnostic d'un refus de ComfyUI (HTTP 400) : le message général, puis pour chaque nœud fautif sa classe et ses erreurs (« Value not in list: ckpt_name… »). Le texte brut si ce n'est pas du JSON de ComfyUI."""
    try:
        d = json.loads(corps)
    except (TypeError, ValueError):
        return str(corps or "")[:600]
    if not isinstance(d, dict):
        return str(corps)[:600]
    lignes = []
    e = d.get("error")
    if isinstance(e, dict):
        lignes.append(" — ".join(str(x) for x in (e.get("type"), e.get("message"), e.get("details")) if x))
    elif e:
        lignes.append(str(e))
    for noeud, info in list((d.get("node_errors") or {}).items())[:8]:
        if not isinstance(info, dict):
            continue
        erreurs = "; ".join(
            " ".join(str(x) for x in (x_.get("message"), x_.get("details")) if x)
            for x_ in (info.get("errors") or [])[:3]
            if isinstance(x_, dict)
        )
        lignes.append(_t("Nœud {} ({}) : {}").format(noeud, info.get("class_type", "?"), erreurs or "?"))
    return "\n".join(lignes)[:1500] or str(corps)[:600]


def detail_execution(messages):
    """L'erreur d'exécution d'un travail raté (historique de ComfyUI) : nœud, type d'exception, message."""
    for m in reversed(messages or []):
        if isinstance(m, list) and len(m) == 2 and m[0] == "execution_error" and isinstance(m[1], dict):
            x = m[1]
            return _t("Nœud {} ({}) : {} — {}").format(
                x.get("node_id", "?"),
                x.get("node_type", "?"),
                x.get("exception_type", "?"),
                str(x.get("exception_message", "")).strip()[:600],
            )
    return ""


def _show(fichiers, ctx):
    """Copie les images produites (PNG, JPEG, WebP, GIF animé) dans les images de Lutin et les attache au résultat de l'outil : la page les affiche dans la conversation. Renvoie les identifiants."""
    from .. import images

    dossier = addons.settings(IDENT).get("dossier") or ""
    if not dossier:
        return []
    sortie = (Path(dossier) / "output").resolve()
    ids = []
    for f_ in fichiers[:4]:
        try:
            p = (sortie / f_).resolve()
            if sortie in p.parents and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif") and p.is_file():
                ident = images.save(p.read_bytes())
                ids.append(ident)
                ctx.setdefault("medias_fichiers", {})[ident] = str(p)
        except (OSError, ValueError):
            continue  # trop grosse, illisible : le chemin reste dans le résultat
    if ids:
        ctx.setdefault("medias", []).extend(ids)
    return ids


def _submit_and_wait(f, v, complet, type_, ctx):
    try:
        if _m.settings().get("liberer_si_comfy", True):
            _m.free_vram()  # le modèle de langage cède la carte graphique à ComfyUI
    except Exception as erreur:  # noqa: BLE001  (ne pas échouer pour ça)
        _m.log_event(f"ComfyUI : libération de la carte impossible ({erreur!r}).")
    r = addons.call(IDENT, "soumettre", {"workflow": complet}, delai=30)
    if not r["ok"]:
        return _t("ComfyUI a refusé le travail :\n{}").format(
            detail_error(r.get("corps")) if r.get("corps") else r["erreur"]
        )
    ident = (r["extrait"] or {}).get("id")
    if not ident:
        return _t("ComfyUI n'a pas donné d'identifiant de travail.")
    delai = int((f.get("parametres") or {}).get(type_, {}).get("delai", DEFAULT_TIMEOUT[type_]))
    fin = time.time() + delai
    stop = ctx.get("stop")
    while time.time() < fin:
        if stop is not None and stop.is_set():
            addons.call(IDENT, "interrompre", {}, delai=5)
            raise _m.TurnStopped()
        h = addons.call(IDENT, "historique", {"id": ident}, delai=15)
        entree = ((h["donnees"] or {}).get(ident) or {}) if h["ok"] else {}
        if entree:
            statut = (entree.get("status") or {}).get("status_str")
            if statut == "error":
                brut = (entree.get("status") or {}).get("messages", [])
                return _t("ComfyUI a échoué : {}").format(
                    detail_execution(brut) or json.dumps(brut[-2:], ensure_ascii=False)[:400]
                )
            fichiers = []
            for sortie in (entree.get("outputs") or {}).values():
                for genre in ("images", "gifs", "videos", "audio"):
                    for x in sortie.get(genre, []) or []:
                        if isinstance(x, dict) and x.get("filename") and x.get("type", "output") == "output":
                            fichiers.append("/".join(p for p in (x.get("subfolder"), x["filename"]) if p))
            if fichiers or statut == "success":
                dossier = addons.settings(IDENT).get("dossier") or ""
                chemins = [str(Path(dossier) / "output" / f_) if dossier else "output/" + f_ for f_ in fichiers]
                montrees = _show(fichiers, ctx)
                _join(fichiers, ctx)
                return _t("Terminé ({} fichier(s)) :\n{}\nGraine : {}.").format(
                    len(fichiers), "\n".join(chemins) or _t("(ComfyUI n'a rien enregistré)"), v["graine"]
                ) + (
                    _t(
                        "\nL'image est affichée à l'utilisateur dans la conversation : ne la montre pas toi-même et ne répète pas son chemin."
                    )
                    if montrees
                    else ""
                )
        time.sleep(2)
    return _t("ComfyUI n'a pas fini dans le délai ({} s) : le travail continue peut-être de son côté.").format(delai)
