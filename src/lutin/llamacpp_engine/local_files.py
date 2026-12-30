"""Files of this machine that llama.cpp uses where they are: models another tool downloaded, and LoRA adapters.

A path comes from the page, so it is not trusted. Nothing is opened unless it is the whole path of a `.gguf` file on this
machine (never `\\\\server\\share`: only asking for it would send the Windows session's credentials to that server), and
only its header is read. Nothing is written beside it: Lutin keeps the path in its own settings, and taking a file off the
list never touches the file. A copy, when the person asks for one, goes to the models folder of llama.cpp.
"""

import os
import re
import shutil
from pathlib import Path

from .. import gguf_model, gguf_parts, workspaces
from ..i18n import t as _t
from ..config import LONG_WAIT, replace_retrying
from .common import SERVER, EngineError
from .config_file import read_config, write_config

ADDED = "fichiers_ajoutes"  # config section of llama.cpp: {name: {"fichier", "projecteur"}}
ADAPTERS = "adaptateurs"  # {model: [{"fichier", "force"}]}

MAX_PATH = 1000
# A folder is searched this far: the models of a tool, never a whole disk.
MAX_DEPTH, MAX_SEEN, MAX_FOUND = 5, 5000, 60
MAX_ADAPTERS = 8
STRENGTH_LEAST, STRENGTH_MOST = 0.05, 2.0
COPY_BLOCK = 8 << 20
COPY_LEFT = 5_000_000_000  # what stays free on the disk after a copy

_DRIVE = re.compile(r"^[A-Za-z]:")
_LINKS = 8  # links followed at most, one leading to the next


def _to_network(path, depth=0):
    """Does one of the links on the way to `path` lead to another machine? Read without following any of them."""
    for part in (*reversed(path.parents), path):
        try:
            target = os.readlink(part)
        except (OSError, ValueError):
            continue  # not a link
        if target.startswith("\\\\?\\") and _DRIVE.match(target[4:]):
            target = target[4:]  # how Windows writes a link to a local folder
        if workspaces.is_network(target) or depth >= _LINKS:
            return True
        if _to_network(Path(os.path.normpath(part.parent / target)), depth + 1):
            return True
    return False


def asked_path(text):
    """The path typed by the person, once it is known to be a whole path of this machine. EngineError says what is wrong.
    Nothing is asked of the disk before the address of another machine is refused."""
    text = text.strip() if isinstance(text, str) else ""
    if len(text) > 1 and text[0] == text[-1] == '"':
        text = text[1:-1].strip()  # « Copy as path » of Windows
    if not text or len(text) > MAX_PATH or any(ord(char) < 32 for char in text):
        raise EngineError(_t("Donne le chemin complet d'un fichier .gguf, ou d'un dossier qui en contient."))
    if workspaces.is_network(text.replace("/", "\\")) or text.startswith("//"):
        raise EngineError(_t("Un chemin vers une autre machine n'est pas accepté : donne un fichier de ce PC."))
    path = Path(text).expanduser()
    if not path.is_absolute() or (os.name == "nt" and ":" in str(path)[2:]):
        raise EngineError(_t("Donne un chemin complet (par exemple D:/IA/modele.gguf)."))
    path = Path(os.path.normpath(path))
    if _to_network(path):
        raise EngineError(_t("Un chemin vers une autre machine n'est pas accepté : donne un fichier de ce PC."))
    return path


def gguf_path(text):
    """`asked_path` for one file, which must be there and end with .gguf."""
    path = asked_path(text)
    if path.suffix.lower() != ".gguf":
        raise EngineError(_t("Seuls les fichiers .gguf sont acceptés."))
    if not path.is_file():
        raise EngineError(_t("Ce fichier n'existe pas : {}").format(path))
    return path


def _first(path):
    """The file llama.cpp opens for the model `path` belongs to: the first of its set, checked like the one given."""
    first = path.with_name(gguf_parts.files_of(path.name)[0])
    return path if first == path else gguf_path(str(first))


def _in_folder(folder):
    """(the models found under `folder`, True when there are more of them or the folder is too large)."""
    found, seen = [], 0
    for root, folders, files in os.walk(folder):  # links to folders are not followed
        deep = len(Path(root).relative_to(folder).parts)
        folders[:] = [] if deep >= MAX_DEPTH else sorted(name for name in folders if not name.startswith("."))
        for name in sorted(files):
            seen += 1
            a_model = name.lower().endswith(".gguf") and gguf_parts.is_model_file(name)
            if a_model and gguf_parts.split_of(name)[0] == 1 and not _to_network(Path(root) / name):
                found.append(Path(root) / name)
            if len(found) > MAX_FOUND or seen > MAX_SEEN:
                return found[:MAX_FOUND], True
    return found, False


def _size(path):
    """The bytes of the model at `path`, all its files together; None when one of them is not there."""
    try:
        return sum(path.with_name(name).stat().st_size for name in gguf_parts.files_of(path.name))
    except OSError:
        return None


def _problem(path, facts):
    """Why this file cannot be used as a model, "" when it can."""
    if not facts:
        return _t("Ce n'est pas un fichier GGUF lisible : il est abîmé, incomplet ou d'un autre format.")
    if facts["kind"] == "adapter":
        return _t("C'est un adaptateur LoRA, pas un modèle : ajoute-le depuis la carte du modèle qu'il complète.")
    if facts["kind"] != "model" or not gguf_parts.is_model_file(path.name):
        return _t("C'est une pièce d'un modèle, pas un modèle complet : donne le fichier du modèle lui-même.")
    if facts["missing_parts"]:
        return _t("Il manque {} fichier(s) de ce modèle à côté de celui-ci.").format(facts["missing_parts"])
    if facts["missing_bytes"]:
        return _t("Ce fichier est coupé : son téléchargement ne s'est pas terminé.")
    return ""


def listed_name(path, taken):
    """The name of this model in the lists: the one of its file, in the characters a name may hold, unique in `taken`."""
    name = re.sub(r"[^A-Za-z0-9_.-]+", "-", gguf_parts.whole_name(path.name)[: -len(".gguf")])
    name = re.sub(r"-{2,}", "-", name).strip("-.")[:80]
    base = name or "modele"
    name, number = base, 2
    while name in taken:
        name, number = f"{base}-{number}", number + 1
    return name


class LlamaCppLocalFilesMixin:
    """What `LlamaCppEngine` knows of the files used where they are."""

    # -- models
    def added(self):
        """The models used where they are: {name: {"fichier", "projecteur", "taille"}}; `taille` is None for a file that is
        not there any more (a disk unplugged)."""
        entries = {} if self.is_external() else self.config().get(ADDED)
        found = {}
        for name, entry in (entries if isinstance(entries, dict) else {}).items():
            path = Path(str(entry.get("fichier") or ""))
            eyes = Path(entry["projecteur"]) if entry.get("projecteur") else None
            found[name] = {"fichier": path, "projecteur": eyes, "taille": _size(path)}
        return found

    def _added_file(self, model):
        """The entry of `added` that `model` names, None when a file of the models folder has this name."""
        entry = self.added().get(str(model))
        return None if entry is None or gguf_parts.first_file(self.models_folder(), model).is_file() else entry

    def inspect(self, text):
        """What there is at the path the person gave: {"folder", "more", "files": [facts of each]}. Reads headers only."""
        # Not at the top: it needs the gate, whose policy needs the engines, and importing the policy first failed.
        from .. import locations

        path = asked_path(text)
        folder = path.is_dir()
        found, more = _in_folder(path) if folder else ([_first(gguf_path(text))], False)
        listed = {_same(entry["fichier"]): name for name, entry in self.added().items()}
        return {
            "folder": folder,
            "more": more,
            # a letter of Windows that leads to another machine: accepted, the person set it up, but slower to load
            "network": os.name == "nt" and bool(path.drive) and locations._network_drive(path.drive),
            "files": [self._facts(file, listed) for file in found],
        }

    def _facts(self, path, listed):
        from .. import fit_assistant

        facts = fit_assistant.of_file(path)
        problem, size = _problem(path, facts), _size(path)
        inside = self._inside(path)
        eyes = gguf_parts.projector_near(path)
        fit = None
        if not problem and size:
            fit = fit_assistant.verdict(self, size, name=path.stem, download=False, facts=facts)
        types = sorted(facts.get("types", {}), key=lambda name: -facts["types"][name])
        return {
            "chemin": str(path),
            "nom": gguf_parts.whole_name(path.name)[: -len(".gguf")],
            "taille": size,
            "precision": gguf_parts.precision_of(path.name) or (types[0] if types else ""),
            "architecture": facts.get("architecture", ""),
            "fichiers": len(gguf_parts.files_of(path.name)),
            "projecteur": eyes.name if eyes and not problem else "",
            "adequation": fit,
            "probleme": problem,
            "deja": listed.get(_same(path), "")
            or (gguf_parts.whole_name(inside)[: -len(".gguf")] if inside and not problem else ""),
        }

    def _inside(self, path):
        """The path of this file under the models folder, "" when it is elsewhere."""
        try:
            return path.resolve().relative_to(self.models_folder().resolve()).as_posix()
        except (OSError, ValueError):
            return ""

    def _to_add(self, texts):
        """The first file of each model asked for, all of them checked before anything is kept."""
        if self.is_external():
            raise EngineError(_t("Un serveur externe gère ses modèles lui-même."))
        paths = []
        for text in texts:
            path = _first(gguf_path(text))
            facts = self._facts(path, {_same(entry["fichier"]): name for name, entry in self.added().items()})
            if facts["probleme"]:
                raise EngineError(_t("{} : {}").format(path.name, facts["probleme"]))
            if facts["deja"]:
                raise EngineError(_t("« {} » est déjà dans la liste.").format(facts["deja"]))
            if path not in paths:
                paths.append(path)
        return paths

    def add_files(self, texts):
        """Use these models where they are; returns their names in the list."""
        paths = self._to_add(texts)
        config = read_config()
        entries = config.setdefault(self.id, {}).setdefault(ADDED, {})
        taken, names = {*self.models()["installes"], *entries}, []
        for path in paths:
            eyes = gguf_parts.projector_near(path)
            names.append(listed_name(path, {*taken, *names}))
            entries[names[-1]] = {"fichier": str(path), "projecteur": str(eyes) if eyes else ""}
        write_config(config)
        self._list_changed()
        return names

    def check_copy(self, texts):
        """The models to copy, or EngineError when they cannot be: checked before the copy begins in the background."""
        paths = self._to_add(texts)
        folder = self.models_folder()
        for path in paths:
            if gguf_parts.first_file(folder, gguf_parts.whole_name(path.name)[: -len(".gguf")]).is_file():
                raise EngineError(_t("Le dossier des modèles contient déjà un fichier nommé « {} ».").format(path.name))
        from .common import free_space

        needed, free = sum(_size(path) or 0 for path in paths), free_space(folder)
        if free is not None and free * 1e9 < needed + COPY_LEFT:
            raise EngineError(
                _t("Pas assez de place : il faut {} Go, et 5 Go libres ensuite.").format(round(needed / 1e9, 1))
            )
        return paths

    def copy_files(self, paths, progress):
        """Copy these models to the models folder, the first file of a set last: a copy that was cut is never listed."""
        folder = self.models_folder()
        folder.mkdir(parents=True, exist_ok=True)
        files = []
        for path in paths:
            eyes = gguf_parts.projector_near(path)
            if eyes:
                files.append((eyes, folder / gguf_parts.projector_name(path.name)))
            files += [(path.with_name(name), folder / name) for name in reversed(gguf_parts.files_of(path.name))]
        total, done = sum(source.stat().st_size for source, _target in files), 0
        for source, target in files:
            partial = target.with_name(target.name + ".partiel")
            try:
                with open(source, "rb") as read, open(partial, "wb") as written:
                    while block := read.read(COPY_BLOCK):
                        written.write(block)
                        done += len(block)
                        progress(_t("Copie de {}").format(source.name), done, total)
                shutil.copystat(source, partial)
                replace_retrying(partial, target, LONG_WAIT)
            finally:
                partial.unlink(missing_ok=True)
        self._list_changed()

    def forget_added(self, name):
        """Take a model used where it is off the list; its file is left alone."""
        with SERVER["verrou"]:
            if SERVER["modele"] == name:
                self.stop()
        config = read_config()
        config.get(self.id, {}).get(ADDED, {}).pop(name, None)
        write_config(config)
        self._list_changed()

    def _list_changed(self):
        """The router reads its list of models when it starts: stopped, it reads the new one at the next message."""
        from .common import ROUTER

        with SERVER["verrou"]:
            if SERVER["modele"] == ROUTER and not SERVER["actifs"]:
                self.stop()

    # -- LoRA adapters
    def adapters(self, model=None):
        """The adapters of `model`, in order: [{"fichier", "force", "present"}]; without a name, those of every model."""
        entries = {} if self.is_external() else self.config().get(ADAPTERS)
        entries = entries if isinstance(entries, dict) else {}
        found = {
            name: [
                {
                    "fichier": Path(str(item.get("fichier") or "")),
                    "force": float(item.get("force", 1.0)),
                    "present": Path(str(item.get("fichier") or "")).is_file(),
                }
                for item in items
            ]
            for name, items in entries.items()
            if model is None or name == model
        }
        return found if model is None else found.get(model, [])

    def set_adapters(self, model, wanted):
        """Keep these adapters for `model`: [{"path", "strength"}], none to take them all away. Each is checked against the
        model, except one that was already there and whose file is away."""
        if self.is_external():
            raise EngineError(_t("Un serveur externe gère ses modèles lui-même."))
        base = self._model_file(model)
        if wanted and not self.option_available("--lora"):
            raise EngineError(
                _t("Cette version de llama.cpp ne prend pas d'adaptateur : mets-la à jour (Modèles › Moteurs).")
            )
        if len(wanted) > MAX_ADAPTERS:
            raise EngineError(_t("Au plus {} adaptateurs par modèle.").format(MAX_ADAPTERS))
        before = {_same(item["fichier"]): item["fichier"] for item in self.adapters(model)}
        kept = []
        for item in wanted:
            strength = item["strength"]
            if not STRENGTH_LEAST <= strength <= STRENGTH_MOST:
                raise EngineError(_t("La force d'un adaptateur va de 0,05 à 2 (1 : comme son auteur l'a prévu)."))
            path = asked_path(item["path"])
            if _same(path) in before and not path.is_file():
                kept.append({"fichier": str(path), "force": round(strength, 2)})
                continue
            path = gguf_path(item["path"])
            if "," in str(path) or '"' in str(path):
                raise EngineError(_t("Le chemin d'un adaptateur ne peut pas contenir de virgule : renomme-le."))
            if any(_same(path) == _same(Path(one["fichier"])) for one in kept):
                raise EngineError(_t("Cet adaptateur est déjà sur ce modèle."))
            why = gguf_model.why_not_adapter(path, base)
            if why:
                raise EngineError(_t("{} : {}").format(path.name, _refusal(why)))
            kept.append({"fichier": str(path), "force": round(strength, 2)})
        config = read_config()
        entries = config.setdefault(self.id, {}).setdefault(ADAPTERS, {})
        if kept:
            entries[model] = kept
        else:
            entries.pop(model, None)
        write_config(config)
        from .common import ROUTER

        if SERVER["modele"] in (model, ROUTER):
            self.stop()  # loaded with the adapters it had

    def forget_extras(self, model):
        """Drop what was kept for a model that leaves the list: its adapters."""
        config = read_config()
        if config.get(self.id, {}).get(ADAPTERS, {}).pop(model, None) is not None:
            write_config(config)


def _refusal(why):
    return {
        "unreadable": _t("ce fichier ne se lit pas comme un adaptateur."),
        "other_kind": _t("ce n'est pas un adaptateur LoRA."),
        "not_lora": _t("cet adaptateur n'est pas un LoRA : llama.cpp ne le prend pas ici."),
        "architecture": _t("cet adaptateur est fait pour une autre famille de modèles."),
        "shape": _t("cet adaptateur est fait pour un autre modèle de la même famille (une autre taille)."),
    }[why]


def _same(path):
    """A key equal for two ways to write the path of one file."""
    return os.path.normcase(os.path.normpath(str(path)))
