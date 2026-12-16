"""The Blender add-on (ADR 0045, proposed): Lutin uses Blender, installed on this machine, without a window.

Three tools for the model: `blender_scene` (what a .blend file holds, read by a script of Lutin's), `blender_rendre`
(one frame rendered to a PNG) and `blender_script` (a Python script of the model's, run inside Blender). Each action
starts Blender in the background (`blender -b`) and waits for it, like a command: bounded output, a time limit, the stop
button and the process limits. No server, no socket, nothing leaves the machine.

Safety rules:
- every start ignores the person's Blender add-ons and startup file (`--factory-startup`) and never runs the scripts or
  drivers a .blend file holds (`--disable-autoexec`);
- a .blend file is read only inside a working folder, through the guard of the file tools, and never written in place:
  what Blender makes goes into a new folder of the conversation's;
- the scene and the render ask, and the automatic approval of commands covers them; a script of the model's is ALWAYS
  asked, the whole script on the card, never covered by an automatic approval (it can do what a command can).
"""

from __future__ import annotations

import glob
import json
import os
import re
import shutil
import time
from pathlib import Path

from . import addons
from .core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .i18n import t as _t

IDENT = "blender"
MIN_VERSION = (3, 6)
DEFAULT_TIMEOUT, MAX_TIMEOUT = 300, 1800
MAX_SCRIPT = 40_000
MAX_FRAME = 1_000_000
OUTPUT_TAIL = 4000
SCENE_MARK = "LUTIN_SCENE "
# Before the file: the person's Blender add-ons and startup file are ignored, the .blend file's own scripts never run.
SAFE_START = ("-b", "--factory-startup", "--disable-autoexec")
TOOLS = ("blender_scene", "blender_rendre", "blender_script")

# Run inside Blender by `blender_scene`: reads the open file and prints one JSON line; writes nothing.
SCENE_SCRIPT = r"""
import json
import bpy

scene = bpy.context.scene
objects = []
for obj in scene.objects[:200]:
    objects.append({
        "name": obj.name,
        "type": obj.type,
        "location": [round(v, 3) for v in obj.location],
        "dimensions": [round(v, 3) for v in obj.dimensions],
        "materials": [slot.material.name for slot in getattr(obj, "material_slots", []) if slot.material][:10],
        "parent": obj.parent.name if obj.parent else "",
    })
render = scene.render
print("LUTIN_SCENE " + json.dumps({
    "scene": scene.name,
    "objects": objects,
    "objects_total": len(scene.objects),
    "camera": scene.camera.name if scene.camera else "",
    "frames": [scene.frame_start, scene.frame_end],
    "engine": render.engine,
    "resolution": [render.resolution_x, render.resolution_y, render.resolution_percentage],
    "materials": [m.name for m in bpy.data.materials][:100],
    "collections": [c.name for c in bpy.data.collections][:100],
}))
"""


def start():
    """Nothing to start: Blender runs only for the length of an action."""


def stop():
    """Nothing to stop."""


# ------------------------------------------------------------------------------- the program
def _usual_places() -> list[str]:
    """Where Blender usually is when it is not on the search path, newest version first."""
    if os.name == "nt":
        found = []
        for base in {os.environ.get("PROGRAMFILES", r"C:\Program Files"), r"C:\Program Files"}:
            found += glob.glob(os.path.join(base, "Blender Foundation", "Blender *", "blender.exe"))
        return sorted(found, key=_version_in_path, reverse=True)
    return ["/Applications/Blender.app/Contents/MacOS/Blender"]


def _version_in_path(path: str) -> tuple:
    found = re.search(r"Blender (\d+)\.(\d+)", path)
    return (int(found.group(1)), int(found.group(2))) if found else (0, 0)


def program() -> str:
    """The Blender program to start: the one of the settings, else the search path, else its usual place. ToolError
    when there is none, or when the one named is not Blender."""
    named = str(addons.settings(IDENT).get("programme") or "").strip().strip('"')
    candidates = [named] if named else [p for p in [shutil.which("blender"), *_usual_places()] if p]
    for candidate in candidates:
        path = Path(candidate)
        if not path.name.lower().startswith("blender"):
            raise _m.ToolError(_t("Ce programme n'est pas Blender : {}").format(path.name))
        if path.is_file():
            return str(path)
    if named:
        raise _m.ToolError(_t("Blender est introuvable à cet endroit : {}").format(named))
    raise _m.ToolError(
        _t("Blender est introuvable : installe-le (blender.org) ou indique son programme dans les réglages de l'addon.")
    )


def _timeout() -> int:
    try:
        value = int(str(addons.settings(IDENT).get("delai") or DEFAULT_TIMEOUT).strip())
    except ValueError:
        value = DEFAULT_TIMEOUT
    return max(10, min(MAX_TIMEOUT, value))


def _run(argv, cwd, ctx, timeout=None):
    """Start Blender with `argv` (no shell) and wait: (exit code, output). A stop, a time limit or a process limit is a
    ToolError."""
    from . import command_safety, process_limits
    from .tools import process

    command = [program(), *argv]
    # a program the person configured, with arguments Lutin builds (ADR 0045): the decision for such a program
    decision = command_safety.configured(command)
    if decision.effect != command_safety.ALLOW:
        raise _m.ToolError(_t("Ce programme n'est pas Blender : {}").format(Path(command[0]).name))
    code, output, reason = process.start_process(
        command,
        False,
        str(cwd),
        (ctx or {}).get("stop"),
        timeout=timeout or _timeout(),
        limits=process_limits.Limits.from_settings(memory=(ctx or {}).get("limite_ram")),
    )
    if reason == "stop":
        raise _m.ToolError(_t("Blender arrêté à ta demande."))
    if reason == "delai":
        raise _m.ToolError(_t("Blender n'a pas fini dans le temps donné ({} s).").format(timeout or _timeout()))
    if reason == "limit":
        raise _m.ToolError(_t("Blender a dépassé une limite de mémoire ou de processus."))
    if isinstance(output, bytes):
        try:
            output = output.decode("utf-8")
        except UnicodeDecodeError:
            output = output.decode("cp850" if os.name == "nt" else "latin-1", "replace")
    return code, output or ""


def check():
    """The check of the add-on (when it is turned on, then each day): does Blender start, and is it recent enough?"""
    try:
        code, output = _run([*SAFE_START, "--version"], _work_folder(None), None, timeout=120)
    except _m.ToolError as error:
        return [{"appel": "version", "ok": False, "message": str(error)}]
    found = re.search(r"Blender (\d+)\.(\d+)(?:\.(\d+))?", output)
    if code != 0 or not found:
        return [{"appel": "version", "ok": False, "message": _t("Blender ne s'est pas lancé comme prévu.")}]
    version = (int(found.group(1)), int(found.group(2)))
    if version < MIN_VERSION:
        return [
            {
                "appel": "version",
                "ok": False,
                "message": _t("Blender {}.{} est trop ancien : il faut la version {}.{} ou plus récente.").format(
                    *version, *MIN_VERSION
                ),
            }
        ]
    return [{"appel": "version", "ok": True, "message": _t("Blender {} répond.").format(found.group(0)[8:])}]


# ------------------------------------------------------------------------------- files
def _work_folder(ctx) -> Path:
    """Lutin's own folder for the add-on (the scripts it writes for Blender)."""
    folder = addons.folder_data() / IDENT
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _output_folder(ctx, label) -> Path:
    """A new folder for what one action makes: in the conversation's folder when there is one, else in the add-on's."""
    conv = (ctx or {}).get("conv") or {}
    base = None
    if conv.get("id"):
        try:
            from . import produced_files

            base = produced_files.folder_of_conversation(conv["id"], conv.get("titre", ""), creer=True)
        except OSError:
            base = None
    if base is None:
        base = _work_folder(ctx) / "sorties"
    words = re.sub(r"[^\w]+", "-", str(label).lower()).strip("-")[:30] or "blender"
    folder = Path(base) / "blender-{}-{}-{}".format(time.strftime("%Y%m%d-%H%M%S"), words, os.urandom(2).hex())
    folder.mkdir(parents=True)
    return folder


def blend_file(fichier) -> Path:
    """The .blend file the model named, inside a working folder and through the guard of the file tools."""
    from .tools.paths import safe_path

    if not str(fichier or "").strip():
        raise _m.ToolError(_t("Indique le fichier .blend (son chemin dans le dossier de travail)."))
    path = safe_path(str(fichier))
    if path.suffix.lower() != ".blend":
        raise _m.ToolError(_t("Ce n'est pas un fichier .blend : {}").format(path.name))
    if not path.is_file():
        raise _m.ToolError(_t("Fichier introuvable : {}").format(fichier))
    return path


def _script_file(text) -> Path:
    folder = _work_folder(None) / "scripts"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "lutin-{}-{}.py".format(time.strftime("%Y%m%d-%H%M%S"), os.urandom(4).hex())
    path.write_text(text, encoding="utf-8")
    return path


def _tail(output) -> str:
    text = str(output or "").strip()
    return text if len(text) <= OUTPUT_TAIL else "…" + text[-OUTPUT_TAIL:]


def _made(folder: Path) -> list[Path]:
    return sorted(p for p in folder.rglob("*") if p.is_file())[:50]


def _show(ctx, files):
    """Files shown under the answer (images first, a model that sees can then check them)."""
    shown = ctx.setdefault("fichiers_joints", [])
    for path in files:
        shown.append(str(path))


def _refusal(ctx):
    from . import tools

    return tools.refusal(ctx, _t("Refusé par l'utilisateur."))


# ------------------------------------------------------------------------------- the tools
def scene_tool(args, ctx):
    path = blend_file(args.get("fichier"))
    if not ctx["accord"](
        _t("Lire une scène avec Blender"),
        _t("Fichier : {}\nBlender s'ouvre sans fenêtre, lit la scène avec un script de Lutin et n'écrit rien.").format(
            path.name
        ),
        "",
        auto=bool(ctx.get("auto_commandes")),
    ):
        return _refusal(ctx)
    script = _script_file(SCENE_SCRIPT)
    try:
        code, output = _run(
            [*SAFE_START, str(path), "--python-exit-code", "1", "--python", str(script)], path.parent, ctx
        )
    finally:
        script.unlink(missing_ok=True)
    line = next((line for line in output.splitlines() if line.startswith(SCENE_MARK)), "")
    if code != 0 or not line:
        raise _m.ToolError(_t("Blender n'a pas pu lire la scène (code {}) :\n{}").format(code, _tail(output)))
    try:
        scene = json.loads(line[len(SCENE_MARK) :])
    except ValueError:
        raise _m.ToolError(_t("Blender a répondu dans une forme inattendue.")) from None
    return json.dumps(scene, ensure_ascii=False, indent=1)


def render_tool(args, ctx):
    path = blend_file(args.get("fichier"))
    try:
        frame = int(args.get("image") if args.get("image") is not None else 1)
    except (TypeError, ValueError):
        raise _m.ToolError(_t("L'image à rendre est un nombre entier.")) from None
    if not 0 <= frame <= MAX_FRAME:
        raise _m.ToolError(_t("L'image à rendre est un nombre entre 0 et {}.").format(MAX_FRAME))
    if not ctx["accord"](
        _t("Rendre une image avec Blender"),
        _t(
            "Fichier : {}\nImage : {}\nBlender s'ouvre sans fenêtre et écrit un PNG dans le dossier de la conversation."
        ).format(path.name, frame),
        "",
        auto=bool(ctx.get("auto_commandes")),
    ):
        return _refusal(ctx)
    folder = _output_folder(ctx, path.stem)
    code, output = _run(
        [*SAFE_START, str(path), "-o", str(folder / (path.stem + "-####")), "-F", "PNG", "-f", str(frame)],
        folder,
        ctx,
    )
    made = [p for p in _made(folder) if p.suffix.lower() == ".png"]
    if code != 0 or not made:
        raise _m.ToolError(_t("Blender n'a pas rendu d'image (code {}) :\n{}").format(code, _tail(output)))
    _show(ctx, made)
    return _t("Image rendue : {}. Elle s'affiche sous ta réponse.").format(made[0])


def script_tool(args, ctx):
    script = str(args.get("script") or "")
    if not script.strip():
        raise _m.ToolError(_t("Le script Python est vide."))
    if len(script) > MAX_SCRIPT:
        raise _m.ToolError(_t("Script trop long ({} caractères au plus).").format(MAX_SCRIPT))
    path = blend_file(args.get("fichier")) if str(args.get("fichier") or "").strip() else None
    folder = _output_folder(ctx, path.stem if path else "script")
    full = f"SORTIE = {str(folder)!r}  # Lutin: save what you make here\n\n{script}"
    previous = ctx.get("sujet_accord")
    ctx["sujet_accord"] = {
        "raison": _t(
            "Un script Python s'exécute dans Blender avec tes droits : il peut faire ce qu'une commande peut faire. Il est toujours demandé, même avec l'accord automatique."
        )
    }
    try:
        # never automatic: the code is the model's (ADR 0045)
        agreed = ctx["accord"](
            _t("Lancer un script Python dans Blender"),
            _t("Fichier : {}\nCe qu'il crée va dans : {}").format(path.name if path else _t("scène vide"), folder),
            full,
            auto=False,
        )
    finally:
        if previous is None:
            ctx.pop("sujet_accord", None)
        else:
            ctx["sujet_accord"] = previous
    if not agreed:
        shutil.rmtree(folder, ignore_errors=True)
        return _refusal(ctx)
    script_path = _script_file(full)
    try:
        argv = [*SAFE_START, *([str(path)] if path else []), "--python-exit-code", "1", "--python", str(script_path)]
        code, output = _run(argv, folder, ctx)
    finally:
        script_path.unlink(missing_ok=True)
    made = _made(folder)
    _show(ctx, made)
    names = ", ".join(p.relative_to(folder).as_posix() for p in made) or _t("aucun fichier")
    if code != 0:
        return _t("Le script a échoué (code {}). Fichiers créés : {}.\nSortie de Blender :\n{}").format(
            code, names, _tail(output)
        )
    return _t("Script terminé. Fichiers créés dans {} : {}.\nSortie de Blender :\n{}").format(
        folder, names, _tail(output)
    )


def blender_tool(name, args, ctx):
    """The dispatch of the three tools, when the add-on is on."""
    if not addons.actif(IDENT):
        raise _m.ToolError(_t("L'addon Blender n'est pas activé."))
    return {"blender_scene": scene_tool, "blender_rendre": render_tool, "blender_script": script_tool}[name](args, ctx)
