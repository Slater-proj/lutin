"""Tools that talk to the images add-on over HTTP: its state, its token, and asking it to install a module."""

import json
import re
import urllib.error
import urllib.request

from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from ..i18n import t as _t
from .approvals import refusal


def tool_token():
    """Read the token the images tool puts in its pages, to be able to ask it for actions (install a module...)."""
    if not _m.TOOL_URL:
        raise _m.ToolError(_t("Aucune extension d'outil d'images n'est configurée."))
    with urllib.request.urlopen(_m.TOOL_URL + "/studio", timeout=5) as response:
        page = response.read().decode("utf-8", "replace")
    match = re.search(r"TOKEN = '([0-9a-f]{16,64})'", page)
    if not match:
        raise _m.ToolError(_t("Impossible de lire le jeton de l'outil d'images."))
    return match.group(1)


def state_tool():
    """Describe the images tool: version, available operations, checkpoints and modules (installed or not)."""
    try:
        with urllib.request.urlopen(_m.TOOL_URL + "/api/config", timeout=5) as response:
            config = json.loads(response.read().decode("utf-8"))
        with urllib.request.urlopen(_m.TOOL_URL + "/api/modules", timeout=8) as response:
            modules_data = json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError):
        return _t("L'outil d'images ne répond pas sur {} (est-il lancé ?).").format(_m.TOOL_URL)
    modules = modules_data.get("modules", []) if isinstance(modules_data, dict) else modules_data
    lines = [_t("Outil d'images, version {}. ComfyUI prêt : {}.").format(config.get("version"), config.get("comfy"))]
    lines.append(
        _t("Opérations disponibles : ")
        + ", ".join(k for k, v in sorted((config.get("operations") or {}).items()) if v and k != "t")
    )
    lines.append("Checkpoints : " + (", ".join(config.get("checkpoints") or []) or "aucun"))
    lines.extend(
        "- {} [{}] : {}".format(
            module_info.get("id"),
            module_info.get("nom", "")[:70],
            "installé"
            if module_info.get("installe")
            else _t("non installé ({} Go)").format(module_info.get("taille_go")),
        )
        for module_info in modules
    )
    return "\n".join(lines)


def install_module_tool(module, ctx):
    """Ask the images tool to install a module, after the user's approval."""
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
        with urllib.request.urlopen(req, timeout=15) as response:
            return _t("Installation demandée : ") + response.read().decode("utf-8", "replace")[:500]
    except urllib.error.HTTPError as error:
        try:
            return _t("L'outil a refusé : ") + error.read().decode("utf-8", "replace")[:500]
        finally:
            error.close()
    except (urllib.error.URLError, OSError) as error:
        return _t("L'outil d'images ne répond pas : ") + str(error)
