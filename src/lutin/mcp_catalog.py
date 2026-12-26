"""The catalogue of MCP connectors: known servers, to connect in one click.

The catalogue (data/mcp_catalogue.json) ships with Lutin; it does not change by itself. Each entry says which program to
run, at which EXACT VERSION (npx and uvx never run "the latest" at random: a published version that gets corrupted is
not found again on your machine), and what must be entered (a folder, a file, an address, a token).

Rules that keep it solid:
- first check that the program that runs the server exists (Node.js for npx, uv for uvx), and otherwise say how to
  install it;
- every entered value is checked (a folder or a file that exists, an http address, never a value starting with "-": it
  would be taken for an option);
- the connector is TRIED at once: if it does not answer, it is removed and the reason is given, instead of leaving a
  broken connector behind;
- only the tools that the server declares as read-only are allowed from the start; the others stay to be ticked by the
  user, and the connector stays read-only until the user decides otherwise.
"""

import json
import re
import shutil
from pathlib import Path

from . import i18n
from . import mcp
from . import external_programs
from .i18n import t as _t

FILE = Path(__file__).parent / "data" / "mcp_catalogue.json"
# program that runs the server -> (tool to install, displayed name); see external_programs
PREREQUISITES = {
    "npx": ("node", "Node.js"),
    "uvx": ("uv", "uv"),
}
RE_ADDRESS = re.compile(r"^https?://[^\s]{3,500}$", re.I)
MAX_FOLDERS = 10


def load():
    """Return the entries of the catalogue (a list of dicts), or [] when the file cannot be read."""
    try:
        return json.loads(FILE.read_text(encoding="utf-8")).get("serveurs", [])
    except (OSError, ValueError):
        return []


def entry(ident):
    """Return the catalogue entry with this identifier. Raise ValueError when there is none."""
    for e in load():
        if e["id"] == ident:
            return e
    raise ValueError(_t("Connecteur du catalogue introuvable."))


def _text(value):
    """Return a {fr, en} text in the language being displayed."""
    if isinstance(value, dict):
        return value.get(i18n.language()) or value.get("fr") or ""
    return str(value or "")


def program(execution, lookup=shutil.which):
    """Return the full path of the program that runs the server (npx, or uv for "uv tool run"), or '' when it is
    missing.

    The program Lutin installed first is preferred, then the one of the machine. The full path avoids Windows failing to
    find "npx.cmd".
    """
    if execution == "npx":
        return external_programs.path_of("npx", chercher=lookup)
    if execution == "uvx":
        return external_programs.path_of("uv", chercher=lookup)
    return ""


def entries(lookup=shutil.which):
    """What the page shows: the catalogue in the current language, with what is missing (program absent) and what is
    connected."""
    installed = {s.get("catalogue") for s in mcp.read()["serveurs"].values() if s.get("catalogue")}
    out = []
    for e in load():
        missing = ""
        if e["execution"] in PREREQUISITES and not program(e["execution"], lookup):
            missing = _t("Lutin installera d'abord {} (un téléchargement d'environ 30 Mo, retirable ensuite).").format(
                PREREQUISITES[e["execution"]][1]
            )
        out.append(
            {
                "id": e["id"],
                "nom": _text(e["nom"]),
                "description": _text(e["description"]),
                "categorie": e.get("categorie", ""),
                "populaire": bool(e.get("populaire")),  # picked by hand: the connectors most people start with
                "en_ligne": bool(e.get("en_ligne")),  # it talks to a service on the internet to do its job
                "source": e.get("source", ""),  # where the server is published (shown as a link, never fetched)
                "execution": e["execution"],
                "version": e.get("version", ""),
                "installe": e["id"] in installed,
                "manque": missing,
                "outil": PREREQUISITES.get(e["execution"], ("", ""))[0] if missing else "",
                "champs": [
                    {
                        "cle": c["cle"],
                        "type": c["type"],
                        "obligatoire": bool(c.get("obligatoire")),
                        "multiple": bool(c.get("multiple")),
                        "libelle": _text(c["libelle"]),
                        "exemple": c.get("exemple", ""),
                    }
                    for c in e.get("champs", [])
                ],
            }
        )
    return out


def _validate(field, raw):
    """Return the checked value of a field (a list of texts for a "multiple" field)."""
    values = raw if isinstance(raw, list) else str(raw or "").splitlines()
    values = [str(v).strip() for v in values if str(v).strip()]
    if not values:
        if field.get("obligatoire"):
            raise ValueError(_t("« {} » est obligatoire.").format(_text(field["libelle"])))
        return []
    if not field.get("multiple") and len(values) > 1:
        raise ValueError(_t("« {} » n'accepte qu'une seule valeur.").format(_text(field["libelle"])))
    if len(values) > MAX_FOLDERS:
        raise ValueError(_t("{} valeurs au plus.").format(MAX_FOLDERS))
    for v in values:
        if "\0" in v or "\r" in v or len(v) > 2000:
            raise ValueError(_t("Valeur invalide pour « {} ».").format(_text(field["libelle"])))
        kind = field["type"]
        if kind in ("dossier", "fichier"):
            if v.startswith("-"):
                raise ValueError(_t("Un chemin ne peut pas commencer par « - »."))
            path = Path(v).expanduser()
            if kind == "dossier" and not path.is_dir():
                raise ValueError(_t("Ce dossier n'existe pas : {}").format(v[:200]))
            if kind == "fichier" and not path.is_file():
                raise ValueError(_t("Ce fichier n'existe pas : {}").format(v[:200]))
        elif kind == "url" and not RE_ADDRESS.match(v):
            raise ValueError(_t("L'adresse doit commencer par http:// ou https://."))
    return [str(Path(v).expanduser()) if field["type"] in ("dossier", "fichier") else v for v in values]


def build(e, entered, lookup=shutil.which):
    """Return (command, url, headers) of the connector for an entry and the entered values. Raise ValueError with the
    reason."""
    values = {}
    for c in e.get("champs", []):
        values[c["cle"]] = _validate(c, (entered or {}).get(c["cle"]))
    if e["execution"] == "http":
        # the address is typed (a field), or fixed by the entry when the service has one address for everybody
        address = values.get("adresse", [""])[0] if values.get("adresse") else ""
        if not address and not e.get("url", "{adresse}").startswith("{"):
            address = e["url"]
        headers = {}
        for name, template in (e.get("entetes") or {}).items():
            token = (values.get("jeton") or [""])[0]
            if token:
                headers[name] = template.replace("{jeton}", token)
        return [], address, headers
    path = program(e["execution"], lookup)
    if not path:
        raise ValueError(_t("Il faut d'abord installer {}.").format(PREREQUISITES[e["execution"]][1]))
    # npx: package@version; uv: "uv tool run package@version" (the exact version in both cases)
    command = (
        [path] + (["-y"] if e["execution"] == "npx" else ["tool", "run"]) + ["{}@{}".format(e["paquet"], e["version"])]
    )
    for a in e.get("arguments", []):
        m = re.fullmatch(r"\{([a-z]+)\}", a)
        if m:
            command += values.get(m.group(1), [])
        else:
            command.append(a)
    return command, "", {}


def environment(e, entered):
    """The environment variables of the connector for an entry and the entered values: what the entry fixes, and what a
    field gives (`{field}` in the entry's `env`). A variable whose field was left empty is not set.

    Values are put in the environment of the program, never on its command line, where any process could read them.
    """
    values = {}
    for c in e.get("champs", []):
        values[c["cle"]] = _validate(c, (entered or {}).get(c["cle"]))
    env = {}
    for name, template in (e.get("env") or {}).items():
        m = re.fullmatch(r"\{([a-z]+)\}", template)
        if not m:
            env[name] = template
        elif values.get(m.group(1)):
            env[name] = values[m.group(1)][0]
    return env


def install(ident, entered, lookup=shutil.which, install_tool=None, follow=None):
    """Connect a catalogue connector, try it, and allow its read-only tools. Return {id, outils, autorises}.

    On failure nothing stays connected. The program that runs the server (uv, Node.js), when it is missing, is installed
    first by Lutin: one click for the user.
    """
    e = entry(ident)
    if any(s.get("catalogue") == ident for s in mcp.read()["serveurs"].values()):
        raise ValueError(_t("Ce connecteur est déjà branché."))
    # the values first: nothing is installed for a wrong entry
    for c in e.get("champs", []):
        _validate(c, (entered or {}).get(c["cle"]))
    if e["execution"] in PREREQUISITES and not program(e["execution"], lookup):
        name = PREREQUISITES[e["execution"]][0]
        if install_tool is not None:
            install_tool(name)
        else:
            external_programs.install(name, follow=follow)
    command, url, headers = build(e, entered, lookup)
    mcp_ident = mcp.add(_text(e["nom"]), command or None, url, environment(e, entered) or None, headers)
    cfg = mcp.read()
    cfg["serveurs"][mcp_ident]["catalogue"] = ident
    if command and e["execution"] == "npx":
        own = external_programs.folder("node")
        if Path(command[0]).is_relative_to(own):
            cfg["serveurs"][mcp_ident]["path_ajoute"] = external_programs.folders_for_path("node")
    mcp.write(cfg)
    try:
        total = mcp.refresh(mcp_ident)
    except ValueError as error:
        mcp.remove(mcp_ident)
        raise ValueError(
            _t("Le connecteur « {} » n'a pas répondu, il n'a pas été branché : {}").format(_text(e["nom"]), error)
        ) from error
    allowed = 0
    for name, o in mcp.read()["serveurs"][mcp_ident]["outils"].items():
        if o.get("lecture"):
            mcp.set_value(mcp_ident, outil=name, autorise=True)
            allowed += 1
    return {"id": mcp_ident, "outils": total, "autorises": allowed}
