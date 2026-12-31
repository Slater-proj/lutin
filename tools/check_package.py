"""Check the content of the built files (wheel and source archive).

What must be in them is there, and what must not be is not.

python tools/check_package.py dist/
"""

import re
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
    "lutin/web/app/licences.txt",
    "lutin/web/logo.svg",
    "lutin/web/lib/mermaid.min.js",
    "lutin/web/diagram_frame.js",
    "lutin/web/creation_frame.js",
    "lutin/web/icones/icone-192.png",
    "lutin/web/icones/icone-512.png",
    "lutin/web/icones/icone-180.png",
    "lutin/web/lutin.ico",
    "lutin/standalone_pages.py",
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
    "lutin/data/requirements.txt",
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


def undeclared(metadata, lock):
    """The dependencies the wheel declares that its own lock does not install (extras left out)."""
    locked = {re.sub(r"[-_.]+", "-", n).lower() for n in re.findall(r"^([\w.-]+)==", lock.decode("utf-8"), re.M)}
    wanted = re.findall(r"^Requires-Dist: ([\w.-]+)(?!.*extra ==)", metadata, re.M)
    return sorted({re.sub(r"[-_.]+", "-", n).lower() for n in wanted} - locked)


def problemes(dossier):
    """The problems found in the wheel and the source archive of `dossier` (an empty list when all is well)."""
    dossier = Path(dossier)
    problems = []
    wheels, sources = sorted(dossier.glob("*.whl")), sorted(dossier.glob("*.tar.gz"))
    if len(wheels) != 1:
        return [f"il faut exactement une roue (.whl) dans {dossier} : {len(wheels)} trouvée(s)"]
    with zipfile.ZipFile(wheels[0]) as z:
        names = z.namelist()
        problems.extend(f"roue : « {expected} » manque" for expected in DANS_LA_ROUE if expected not in names)
        # the repository's assets/ folder is excluded; the one of the built interface (ADR 0002) is shipped
        problems.extend(
            f"roue : « {n} » ne devrait pas y être"
            for n in names
            if any(j in n for j in JAMAIS)
            and not n.startswith(("lutin/web/app/assets/", "lutin/tools/"))  # lutin/tools/ is the tools package
        )
        meta = next((n for n in names if n.endswith(".dist-info/METADATA")), None)
        if meta and "lutin/data/requirements.txt" in names:
            problems.extend(
                f"roue : « {name} » est déclarée mais absente du verrou (ADR 0053)"
                for name in undeclared(z.read(meta).decode("utf-8", "replace"), z.read("lutin/data/requirements.txt"))
            )
        if not any(n.endswith("entry_points.txt") and b"lutin = lutin.cli:main" in z.read(n) for n in names):
            problems.append("roue : la commande « lutin » n'est pas déclarée")
    for s in sources:
        with tarfile.open(s) as t:
            for name in t.getnames():
                rest = name.split("/", 1)[-1]
                if not rest.startswith(("src/lutin/web/app/assets/", "src/lutin/tools/")) and any(
                    rest.startswith(j) or ("/" + j) in "/" + rest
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
                    problems.append(f"source : « {name} » ne devrait pas y être")
    return problems


def principal(argv):
    """Check the built files given as argument; returns the exit code (1 if a problem is found)."""
    if not argv:
        print(__doc__)
        return 2
    problems = problemes(argv[0])
    for line in problems:
        print("✘ " + line)
    if not problems:
        print("✔ roue et archive source conformes")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(principal(sys.argv[1:]))
