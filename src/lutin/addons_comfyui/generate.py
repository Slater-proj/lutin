"""Generating an image, a video or a sound: workflow filling, model choice and the generation tool."""

import json
import re
import secrets
import time
from contextlib import nullcontext
from pathlib import Path

from .. import addons, integration_trial
from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from . import from_image
from .common import DEFAULT_TIMEOUT, IDENT, RE_MARKER, RE_WHOLE_MARKER, TYPES
from .models import family_of, list_models
from .process import ensure_comfyui, stop_comfyui


POLL_S = 2  # seconds between two looks at a running job


# --------------------------------------------------------------------------- generate
def fill_workflow(wf, valeurs):
    """Replace the {name} markers of a workflow with their values.

    A marker that fills a whole value keeps its type (number).
    """
    if isinstance(wf, dict):
        return {k: fill_workflow(v, valeurs) for k, v in wf.items()}
    if isinstance(wf, list):
        return [fill_workflow(v, valeurs) for v in wf]
    if isinstance(wf, str):
        match = RE_WHOLE_MARKER.match(wf)
        if match and match.group(1) in valeurs:
            return valeurs[match.group(1)]
        return RE_MARKER.sub(
            lambda marker_match: (
                str(valeurs[marker_match.group(1)]) if marker_match.group(1) in valeurs else marker_match.group(0)
            ),
            wf,
        )
    return wf


def remaining_markers(wf):
    """Return the set of marker names still present in a workflow."""
    found = set()
    if isinstance(wf, dict):
        for v in wf.values():
            found |= remaining_markers(v)
    elif isinstance(wf, list):
        for v in wf:
            found |= remaining_markers(v)
    elif isinstance(wf, str):
        found |= set(RE_MARKER.findall(wf))
    return found


def _integer(value, name, minimum, maximum, default):
    if value in (None, ""):
        return default
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        raise _m.ToolError(_t("« {} » doit être un nombre.").format(name)) from None
    return max(minimum, min(maximum, number))


def _installed(kind):
    return list(list_models().get("modeles", {}).get(kind, []))


def _matches(names, wanted):
    """Return the installed file that matches what the model asks for: the same name, or the same up to case, or the only file that contains the words."""
    wanted = str(wanted).strip().lower()
    for name in names:
        if name.lower() == wanted or name.lower().rsplit("/", 1)[-1] == wanted:
            return name
    containing = [name for name in names if wanted and wanted in name.lower()]
    return containing[0] if len(containing) == 1 else ""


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


def _named(name, asked, message):
    """Tell whether the user named this model in their messages.

    By the name the language model proposes, by the file name, or by a distinctive word of the file ("sdxl", "flux"...).
    """
    msg = str(message or "").lower()
    if not msg:
        return False
    stem = str(name).rsplit("/", 1)[-1].lower().rsplit(".", 1)[0]
    words = {str(asked).lower().strip(), stem} | {
        word
        for word in re.split(r"[^a-z0-9]+", stem)
        if len(word) >= 4 and word not in TRIVIAL_WORDS and not word.isdigit()
    }
    return any(word and word in msg for word in words)


def choose_model(demande="", message="", detail=False):
    """Return (workflow key, file name): a checkpoint uses the "image" workflow; a diffusion model (Flux, Qwen-Image, Z-Image...) uses its family's.

    Without a request: the setting, then the first usable model. With `detail=True`, a third item gives the model name
    that was set aside.
    """
    setting = str(addons.settings(IDENT).get("modele") or "").strip()
    demande = str(demande or "").strip()
    checkpoints, diffusion = _installed("checkpoints"), _installed("diffusion_models")
    if not checkpoints and not diffusion:
        raise _m.ToolError(
            _t(
                "Je ne vois aucun modèle d'image dans ComfyUI (ni dans checkpoints ni dans diffusion_models) : l'utilisateur doit en installer un."
            )
        )
    dropped = ""
    if setting and demande:
        proposed = _matches(checkpoints, demande) or _matches(diffusion, demande) or demande
        if not _named(proposed, demande, message):
            # The language model proposes a model the user did not name: the user's setting wins.
            dropped, demande = demande, ""

    def with_detail(r):
        return r + ((dropped,) if detail else ())

    from_setting = bool(setting) and not demande
    demande = demande or setting
    if demande:
        found = _matches(checkpoints, demande)
        if found:
            return with_detail(("image", found))
        found = _matches(diffusion, demande)
        if found:
            key = family_of(found)
            if not key:
                raise _m.ToolError(
                    _t(
                        "Je ne connais pas la famille du modèle « {} » (Flux, Qwen-Image et Z-Image sont gérés) : l'utilisateur peut coller son propre workflow dans « Flux… »."
                    ).format(found)
                )
            return with_detail((key, found))
        raise _m.ToolError(
            _t("Le modèle « {} » n'est pas installé{}. Disponibles : {}").format(
                demande,
                _t(" (c'est le réglage de l'utilisateur)") if from_setting else "",
                ", ".join((checkpoints + diffusion)[:25]),
            )
        )
    if checkpoints:
        return with_detail(("image", checkpoints[0]))
    for name in diffusion:
        if family_of(name):
            return with_detail((family_of(name), name))
    raise _m.ToolError(
        _t(
            "Aucun de tes modèles de diffusion n'est d'une famille que je connais (Flux, Qwen-Image, Z-Image) : {}"
        ).format(", ".join(diffusion[:15]))
    )


def resources_for(cle, flux_actuel):
    """Return the files the workflow needs besides the model (text encoder, VAE), chosen among the installed ones.

    The choice follows the words of the stream ("ressources").
    """
    wanted = (flux_actuel.get("ressources") or {}).get(cle) or {}
    found_files = {}
    for name, (kind, words) in {
        "clip": ("text_encoders", wanted.get("clip")),
        "clip2": ("text_encoders", wanted.get("clip2")),
        "vae": ("vae", wanted.get("vae")),
    }.items():
        if not words:
            continue
        installed_names = _installed(kind)
        found = next((n for mot in words for n in installed_names if mot.lower() in n.lower().rsplit("/", 1)[-1]), "")
        if not found:
            raise _m.ToolError(
                _t(
                    "Il me manque un fichier pour ce modèle : {} (dossier {}, nom contenant {}). L'utilisateur doit l'installer."
                ).format(
                    {"clip": _t("encodeur de texte"), "clip2": _t("second encodeur de texte"), "vae": "VAE"}[name],
                    kind,
                    " / ".join(words),
                )
            )
        found_files[name] = found
    return found_files


def parameters(args, flux_actuel, type_):
    """Return the values put in the workflow: stream defaults, add-on setting, then what the model asked for (bounded)."""
    base = dict((flux_actuel.get("parametres") or {}).get(type_) or {})
    prompt = str(args.get("prompt") or "").strip()
    if not prompt:
        raise _m.ToolError(_t("Il faut une description (« prompt »)."))
    values = {
        "prompt": prompt[:2000],
        "negatif": str(args.get("negatif") if args.get("negatif") is not None else base.get("negatif", ""))[:1000],
        "largeur": _integer(args.get("largeur"), "largeur", 64, 4096, int(base.get("largeur", 1024))),
        "hauteur": _integer(args.get("hauteur"), "hauteur", 64, 4096, int(base.get("hauteur", 1024))),
        "pas": _integer(args.get("pas"), "pas", 1, 150, int(base.get("pas", 25))),
        "graine": _integer(args.get("graine"), "graine", 0, 2**53, secrets.randbelow(2**40)),
    }
    values["largeur"], values["hauteur"] = values["largeur"] // 8 * 8, values["hauteur"] // 8 * 8
    try:
        values["cfg"] = max(
            1.0, min(30.0, float(args.get("cfg") if args.get("cfg") not in (None, "") else base.get("cfg", 6.5)))
        )
    except (TypeError, ValueError):
        raise _m.ToolError(_t("« {} » doit être un nombre.").format("cfg")) from None
    values["guidance"] = float(base.get("guidance", 3.5))
    values["decalage"] = float(base.get("decalage", 3.0))
    values["modele"] = str(
        args.get("modele") or addons.settings(IDENT).get("modele") or base.get("modele") or ""
    ).strip()
    return values


def _image_to_change(args, ctx, type_, values):
    """The file of the image to start from, or None. Completes `values`: its strength, and the size of the image unless the
    request gives one. The name ComfyUI reads is only known once the job is accepted: until then the marker stays."""
    if args.get("image") in (None, "", False):
        return None
    found = from_image.source(args["image"], ctx)
    if not (args.get("largeur") and args.get("hauteur")):
        with open(found, "rb") as file:
            size = from_image.size_of(file.read(262_144))
        values["largeur"], values["hauteur"] = from_image.fitted(size, values["largeur"] * values["hauteur"])
    values.update(image="{image}", force=from_image.strength(args.get("changement")))
    return found


def generate_tool(args, ctx):
    """The "comfy_generer" tool: image, video or sound.

    It asks for approval, frees the graphics card, sends the workflow and waits for the result.
    """
    type_ = str(args.get("type") or "image").lower()
    if type_ not in TYPES:
        raise _m.ToolError(_t("Type inconnu : « {} » (image, video ou son).").format(type_))
    if args.get("image") and type_ != "image":
        raise _m.ToolError(_t("Seule une image peut partir d'une autre image."))
    stream_config = addons.stream(IDENT)
    # What the user wrote: a model they name themselves is respected.
    written = " ".join(
        str(message.get("content") or "")
        for message in ((ctx.get("conv") or {}).get("messages") or [])[-40:]
        if message.get("role") == "user"
    )
    if ctx.get("mission"):
        from .. import mission as _mission

        brief = _mission.find(ctx["mission"]) or {}
        # In a mission, the request is the specification.
        written += " " + str(brief.get("cahier") or "") + " " + str(brief.get("note") or "")
    # Image: the chosen model decides the workflow (checkpoint, Flux, Qwen-Image, Z-Image).
    key, model, ignored = (
        choose_model(args.get("modele"), written, detail=True) if type_ == "image" else (type_, "", "")
    )
    wf = (stream_config.get("workflows") or {}).get(key)
    if not wf:
        raise _m.ToolError(
            _t(
                "Aucun workflow « {} » dans le flux de l'addon ComfyUI : l'utilisateur doit en coller un, ou revenir à la version livrée (Extensions > ComfyUI > Flux…)."
            ).format(key)
        )
    values = parameters(args, stream_config, key)
    if model:
        values["modele"] = model
        values.update(resources_for(key, stream_config))
    began_from = _image_to_change(args, ctx, type_, values)
    full = fill_workflow(wf, values)
    if began_from and "image" not in remaining_markers(wf):
        full = from_image.starting_from(full, values)
    remaining = remaining_markers(full) - ({"image"} if began_from else set())
    if remaining:
        raise _m.ToolError(
            _t("Le workflow contient des marques que Lutin ne sait pas remplir : {}.").format(
                ", ".join(sorted("{" + marker + "}" for marker in remaining))
            )
        )
    detail = _t("Description : {}\nTaille : {}×{} · modèle : {}").format(
        values["prompt"][:300], values["largeur"], values["hauteur"], values["modele"] or _t("(celui du workflow)")
    )
    if began_from:
        detail += "\n" + _t("À partir d'une image de la conversation, changée à {} %").format(
            round(values["force"] * 100)
        )
    # Generating starts ComfyUI and takes the graphics card: the "Automatic commands" box applies to it too.
    auto = bool(ctx.get("auto_commandes"))
    if not ctx["accord"](
        _t("Modifier une image avec ComfyUI")
        if began_from
        else _t("Générer {} avec ComfyUI").format(
            {"image": _t("une image"), "video": _t("une vidéo"), "son": _t("un son")}[type_]
        ),
        detail,
        "",
        auto=auto,
    ):
        from .. import tools

        return tools.refusal(ctx, _t("Refusé par l'utilisateur."))
    # ADR 0034 trial: the approval above and the lifecycle below are Lutin's on both paths; only the job's talk differs.
    path = integration_trial.chosen_path(IDENT)
    began, started, outcome = time.monotonic(), False, {"ok": False, "error": _t("arrêté"), "peak": None}
    try:
        started = ensure_comfyui(ctx.get("stop"))
        with from_image.lent(began_from) if began_from else nullcontext("") as name:
            full = fill_workflow(full, {"image": name}) if began_from else full
            ok, res, outcome["peak"] = _submit_and_wait(stream_config, values, full, type_, ctx, path)
        outcome.update(ok=ok, error="" if ok else res)
        if ignored:
            res += _t(
                "\nModèle utilisé : {} (réglage de l'utilisateur) ; le modèle « {} » que tu demandais n'a pas été retenu car l'utilisateur ne l'a pas nommé."
            ).format(model, ignored)
        return res
    except _m.ToolError as error:
        outcome["error"] = str(error)
        raise
    finally:
        integration_trial.record(
            IDENT, path, outcome["ok"], time.monotonic() - began, outcome["error"], outcome["peak"]
        )
        if started and addons.settings(IDENT).get("fermer_apres", "oui") != "non":
            # ComfyUI gives the memory back: the language model gets it again at the next question.
            stop_comfyui()


def _join(files, ctx):
    """Attach the files that are not images (video, sound): a card under the message to open, download or delete them."""
    folder = addons.settings(IDENT).get("dossier") or ""
    if not folder:
        return
    output_dir = (Path(folder) / "output").resolve()
    for file_name in files[:8]:
        try:
            path = (output_dir / file_name).resolve()
            if (
                output_dir in path.parents
                and path.is_file()
                and path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".gif")
            ):
                ctx.setdefault("fichiers_joints", []).append(str(path))
        except OSError:
            continue


def detail_error(body):
    """Return the diagnosis of a ComfyUI refusal (HTTP 400).

    The general message, then for each faulty node its class and its errors ("Value not in list: ckpt_name..."). The raw
    text if it is not ComfyUI JSON.
    """
    try:
        data = json.loads(body)
    except (TypeError, ValueError):
        return str(body or "")[:600]
    if not isinstance(data, dict):
        return str(body)[:600]
    lines = []
    error_info = data.get("error")
    if isinstance(error_info, dict):
        lines.append(
            " — ".join(
                str(part)
                for part in (error_info.get("type"), error_info.get("message"), error_info.get("details"))
                if part
            )
        )
    elif error_info:
        lines.append(str(error_info))
    for node, info in list((data.get("node_errors") or {}).items())[:8]:
        if not isinstance(info, dict):
            continue
        errors = "; ".join(
            " ".join(str(part) for part in (node_error.get("message"), node_error.get("details")) if part)
            for node_error in (info.get("errors") or [])[:3]
            if isinstance(node_error, dict)
        )
        lines.append(_t("Nœud {} ({}) : {}").format(node, info.get("class_type", "?"), errors or "?"))
    return "\n".join(lines)[:1500] or str(body)[:600]


def detail_execution(messages):
    """Return the execution error of a failed job (ComfyUI history): node, exception type, message."""
    for message in reversed(messages or []):
        if (
            isinstance(message, list)
            and len(message) == 2
            and message[0] == "execution_error"
            and isinstance(message[1], dict)
        ):
            failure = message[1]
            return _t("Nœud {} ({}) : {} — {}").format(
                failure.get("node_id", "?"),
                failure.get("node_type", "?"),
                failure.get("exception_type", "?"),
                str(failure.get("exception_message", "")).strip()[:600],
            )
    return ""


def _show(files, ctx):
    """Copy the produced images (PNG, JPEG, WebP, animated GIF) into Lutin's images and attach them to the tool result.

    The page shows them in the conversation. Returns the identifiers.
    """
    from .. import images

    folder = addons.settings(IDENT).get("dossier") or ""
    if not folder:
        return []
    output_dir = (Path(folder) / "output").resolve()
    ids = []
    for file_name in files[:4]:
        try:
            path = (output_dir / file_name).resolve()
            if (
                output_dir in path.parents
                and path.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp", ".gif")
                and path.is_file()
            ):
                image_id = images.save(path.read_bytes())
                ids.append(image_id)
                ctx.setdefault("medias_fichiers", {})[image_id] = str(path)
        except (OSError, ValueError):
            # Too big, unreadable: the path stays in the result.
            continue
    if ids:
        ctx.setdefault("medias", []).extend(ids)
    return ids


def _submit_and_wait(stream_config, values, full, kind, ctx, path="addon"):
    """Submit the workflow to ComfyUI and wait for the job: `(ok, text for the language model, peak memory of the
    trial's server or None)`."""
    try:
        if _m.settings().get("liberer_si_comfy", True):
            # The language model gives the graphics card up to ComfyUI.
            _m.free_vram()
    except Exception as error:  # noqa: BLE001  (do not fail for this)
        _m.log_event(f"ComfyUI : libération de la carte impossible ({error!r}).")
    timeout = int((stream_config.get("parametres") or {}).get(kind, {}).get("delai", DEFAULT_TIMEOUT[kind]))
    if path == "mcp":
        return _job_mcp(full, values, timeout, ctx)
    submitted = addons.call(IDENT, "soumettre", {"workflow": full}, timeout=30)
    if not submitted["ok"]:
        return (
            False,
            _t("ComfyUI a refusé le travail :\n{}").format(
                detail_error(submitted.get("corps")) if submitted.get("corps") else submitted["erreur"]
            ),
            None,
        )
    job_id = (submitted["extrait"] or {}).get("id")
    if not job_id:
        return False, _t("ComfyUI n'a pas donné d'identifiant de travail."), None
    deadline = time.time() + timeout
    stop = ctx.get("stop")
    while time.time() < deadline:
        if stop is not None and stop.is_set():
            addons.call(IDENT, "interrompre", {}, timeout=5)
            raise _m.TurnStopped()
        history = addons.call(IDENT, "historique", {"id": job_id}, timeout=15)
        entry = ((history["donnees"] or {}).get(job_id) or {}) if history["ok"] else {}
        if entry:
            status = (entry.get("status") or {}).get("status_str")
            if status == "error":
                return False, _failed((entry.get("status") or {}).get("messages", [])), None
            files = []
            for output in (entry.get("outputs") or {}).values():
                for media_kind in ("images", "gifs", "videos", "audio"):
                    files.extend(
                        "/".join(p for p in (item.get("subfolder"), item["filename"]) if p)
                        for item in output.get(media_kind, []) or []
                        if isinstance(item, dict) and item.get("filename") and item.get("type", "output") == "output"
                    )
            if files or status == "success":
                return True, _finished(files, values, ctx), None
        time.sleep(POLL_S)
    return False, _late(timeout), None


def _failed(raw):
    return _t("ComfyUI a échoué : {}").format(detail_execution(raw) or json.dumps(raw[-2:], ensure_ascii=False)[:400])


def _late(timeout):
    return _t("ComfyUI n'a pas fini dans le délai ({} s) : le travail continue peut-être de son côté.").format(timeout)


def _finished(files, values, ctx):
    """The text of a finished job; its images are shown in the conversation, its other files attached."""
    folder = addons.settings(IDENT).get("dossier") or ""
    paths = [str(Path(folder) / "output" / file_name) if folder else "output/" + file_name for file_name in files]
    shown = _show(files, ctx)
    _join(files, ctx)
    return _t("Terminé ({} fichier(s)) :\n{}\nGraine : {}.").format(
        len(files), "\n".join(paths) or _t("(ComfyUI n'a rien enregistré)"), values["graine"]
    ) + (
        _t(
            "\nL'image est affichée à l'utilisateur dans la conversation : ne la montre pas toi-même et ne répète pas son chemin."
        )
        if shown
        else ""
    )


def _job_mcp(full, values, timeout, ctx):
    """The MCP path (ADR 0034 trial): `mcp_servers/comfyui.py` submits the job and waits; Lutin says the outcome as the
    add-on path does. A stop of the turn interrupts the job in ComfyUI through the server."""
    env = {"COMFYUI_PORT": str(addons.settings(IDENT).get("port") or "8188"), "COMFYUI_POLL_S": str(POLL_S)}
    try:
        _ok, text, data, peak = integration_trial.call(
            IDENT, "run_workflow", {"workflow": full, "timeout": timeout}, env, timeout + 60, ctx.get("stop")
        )
    except _m.TurnStopped:
        try:
            integration_trial.call(IDENT, "interrupt", {}, env, 10)
        except _m.ToolError as error:
            _m.log_event(f"ComfyUI : interruption impossible ({error}).")
        raise
    status = data.get("status")
    if status == "done":
        return True, _finished([str(f) for f in data.get("files") or []], values, ctx), peak
    if status == "refused":
        body = data.get("body")
        said = detail_error(body if isinstance(body, str) else json.dumps(body)) if body else data.get("reason") or text
        return False, _t("ComfyUI a refusé le travail :\n{}").format(said), peak
    if status == "no_id":
        return False, _t("ComfyUI n'a pas donné d'identifiant de travail."), peak
    if status == "error":
        return False, _failed(data.get("messages") or []), peak
    if status == "interrupted":
        raise _m.TurnStopped()
    if status == "timeout":
        return False, _late(timeout), peak
    return False, _t("Serveur MCP de {} : {}").format(IDENT, text), peak
