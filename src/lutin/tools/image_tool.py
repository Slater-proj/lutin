"""Tools that talk to the images add-on over HTTP: its state, its token, and asking it to install a module."""

import json
import re
import urllib.error
import urllib.request

from .. import core as _m
from ..i18n import t as _t
from .approvals import refusal


def tool_token():
    """L'outil d'images met son jeton dans ses pages : on le lit pour pouvoir lui demander des actions (installer un module...)."""
    if not _m.TOOL_URL:
        raise _m.ToolError("Aucune extension d'outil d'images n'est configurée.")
    with urllib.request.urlopen(_m.TOOL_URL + "/studio", timeout=5) as r:
        page = r.read().decode("utf-8", "replace")
    m = re.search(r"TOKEN = '([0-9a-f]{16,64})'", page)
    if not m:
        raise _m.ToolError("Impossible de lire le jeton de l'outil d'images.")
    return m.group(1)


def state_tool():
    try:
        with urllib.request.urlopen(_m.TOOL_URL + "/api/config", timeout=5) as r:
            c = json.loads(r.read().decode("utf-8"))
        with urllib.request.urlopen(_m.TOOL_URL + "/api/modules", timeout=8) as r:
            m = json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError):
        return _t("L'outil d'images ne répond pas sur {} (est-il lancé ?).").format(_m.TOOL_URL)
    modules = m.get("modules", []) if isinstance(m, dict) else m
    lignes = [_t("Outil d'images, version {}. ComfyUI prêt : {}.").format(c.get("version"), c.get("comfy"))]
    lignes.append(
        _t("Opérations disponibles : ")
        + ", ".join(k for k, v in sorted((c.get("operations") or {}).items()) if v and k != "t")
    )
    lignes.append("Checkpoints : " + (", ".join(c.get("checkpoints") or []) or "aucun"))
    for x in modules:
        lignes.append(
            "- {} [{}] : {}".format(
                x.get("id"),
                x.get("nom", "")[:70],
                "installé" if x.get("installe") else _t("non installé ({} Go)").format(x.get("taille_go")),
            )
        )
    return "\n".join(lignes)


def install_module_tool(module, ctx):
    if not re.match(r"^[a-z0-9_-]{1,40}$", str(module)):
        raise _m.ToolError(_t("Identifiant de module invalide."))
    if not ctx["accord"](
        _t("Installer le module « {} » dans l'outil d'images").format(module),
        _t("Téléchargement de plusieurs Go : la progression s'affiche dans l'outil d'images."),
        "",
    ):
        return refusal(ctx, _t("Refusé par l'utilisateur."))
    try:
        req = urllib.request.Request(
            _m.TOOL_URL + "/api/installer",
            data=json.dumps({"module": module}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Token": tool_token()},
        )
        with urllib.request.urlopen(req, timeout=15) as r:
            return _t("Installation demandée : ") + r.read().decode("utf-8", "replace")[:500]
    except urllib.error.HTTPError as e:
        return _t("L'outil a refusé : ") + e.read().decode("utf-8", "replace")[:500]
    except (urllib.error.URLError, OSError) as e:
        return _t("L'outil d'images ne répond pas : ") + str(e)
