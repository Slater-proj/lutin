"""Vérifie le contenu des fichiers construits (roue et archive source) : ce qui doit y être y est, ce qui ne doit pas y être n'y est pas.

python tools/verifier_paquet.py dist/
"""

import sys
import tarfile
import zipfile
from pathlib import Path

DANS_LA_ROUE = (
    "lutin/__init__.py",
    "lutin/cli/__init__.py",
    "lutin/core.py",
    "lutin/web/app/index.html",
    "lutin/web/app/build.json",
    "lutin/web/logo.svg",
    "lutin/web/lib/mermaid.min.js",
    "lutin/web/diagram_frame.js",
    "lutin/web/icones/icone-192.png",
    "lutin/web/icones/icone-512.png",
    "lutin/web/icones/icone-180.png",
    "lutin/web/lutin.ico",
    "lutin/tray.py",
    "lutin/no_console.py",
    "lutin/model_discovery.py",
    "lutin/model_fit.py",
    "lutin/progress_sheet.py",
    "lutin/archive.py",
    "lutin/embeddings.py",
    "lutin/loop_detection.py",
    "lutin/addons.py",
    "lutin/page_preview.py",
    "lutin/documents.py",
    "lutin/produced_files.py",
    "lutin/mission.py",
    "lutin/background_jobs.py",
    "lutin/addons_telegram.py",
    "lutin/addons_comfyui/__init__.py",
    "lutin/addons_mail.py",
    "lutin/addons_x.py",
    "lutin/addons_livres/x/addon.json",
    "lutin/addons_livres/x/flux.json",
    "lutin/message_rules.py",
    "lutin/auto_reply.py",
    "lutin/addons_livres/mail/addon.json",
    "lutin/addons_livres/mail/flux.json",
    "lutin/addons_livres/comfyui/addon.json",
    "lutin/addons_livres/comfyui/flux.json",
    "lutin/addons_livres/telegram/addon.json",
    "lutin/addons_livres/telegram/flux.json",
    "lutin/external_programs.py",
    "lutin/exllamav3_catalog.py",
    "lutin/lmstudio_catalog.py",
    "lutin/thinking.py",
    "lutin/github.py",
    "lutin/third_party_skills.py",
    "lutin/mcp_catalog.py",
    "lutin/data/mcp_catalogue.json",
    "lutin/locations.py",
    "lutin/workspace_manager.py",
    "lutin/workspaces.py",
    "lutin/migrate.py",
    "lutin/modes.py",
    "lutin/attachments.py",
    "lutin/images.py",
    "lutin/scheduled_tasks.py",
    "lutin/text_extraction.py",
    "lutin/qr.py",
    "lutin/data/modeles.json",
    "lutin/data/CONTEXTE.md",
    "lutin/data/MEMOIRE.md",
    "lutin/data/en/CONTEXTE.md",
    "lutin/data/en/MEMOIRE.md",
    "lutin/i18n.py",
    "lutin/langues/messages.en.json",
)
JAMAIS = (
    "tests/",
    "docs/",
    "tools/",
    "assets/",
    "installateur/",
    ".github/",
    "docker/",
    "frontend/",
    "node_modules",
    "Dockerfile",
    ".git/",
    "__pycache__",
    ".pyc",
    "console.json",
    "config.json",
    ".log",
)


def problemes(dossier):
    dossier = Path(dossier)
    p = []
    roues, sources = sorted(dossier.glob("*.whl")), sorted(dossier.glob("*.tar.gz"))
    if len(roues) != 1:
        return [f"il faut exactement une roue (.whl) dans {dossier} : {len(roues)} trouvée(s)"]
    with zipfile.ZipFile(roues[0]) as z:
        noms = z.namelist()
        for attendu in DANS_LA_ROUE:
            if attendu not in noms:
                p.append(f"roue : « {attendu} » manque")
        for n in noms:
            if any(j in n for j in JAMAIS) and not n.startswith(
                "lutin/web/app/assets/"
            ):  # le dossier assets/ du dépôt est exclu ; celui de l'interface construite (ADR 0002) est livré
                p.append(f"roue : « {n} » ne devrait pas y être")
        meta = next((n for n in noms if n.endswith(".dist-info/METADATA")), None)
        if meta and "Requires-Dist" in z.read(meta).decode("utf-8", "replace"):
            p.append("roue : une dépendance est déclarée (Lutin n'en a aucune)")
        if not any(n.endswith("entry_points.txt") and b"lutin = lutin.cli:main" in z.read(n) for n in noms):
            p.append("roue : la commande « lutin » n'est pas déclarée")
    for s in sources:
        with tarfile.open(s) as t:
            for nom in t.getnames():
                reste = nom.split("/", 1)[-1]
                if not reste.startswith("src/lutin/web/app/assets/") and any(
                    reste.startswith(j) or ("/" + j) in "/" + reste
                    for j in (
                        "tests/",
                        "docs/",
                        "tools/",
                        "assets/",
                        "installateur/",
                        ".github/",
                        "docker/",
                        "frontend/",
                    )
                ):
                    p.append(f"source : « {nom} » ne devrait pas y être")
    return p


def principal(argv):
    if not argv:
        print(__doc__)
        return 2
    pb = problemes(argv[0])
    for ligne in pb:
        print("✘ " + ligne)
    if not pb:
        print("✔ roue et archive source conformes")
    return 1 if pb else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(principal(sys.argv[1:]))
