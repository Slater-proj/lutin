"""Engine watch: is there a new version of an engine of the catalog (llama.cpp, Ollama, vLLM, SGLang, LocalAI,
llama-swap...) since last time?

    python tools/engine_watch.py                # compares, updates tools/veille_moteurs.json, writes the report
    python tools/engine_watch.py --sans-ecrire  # compares only

The watched engines are those of tools/moteurs.source.json that have a "depot" field (owner/name on GitHub). The state
(last version seen) is tools/veille_moteurs.json. The weekly workflow (.github/workflows/veille.yml) opens a PULL
REQUEST with this change: a person reviews it, tests the engine if needed, updates the catalog (version_testee, notes),
signs it with their key, then merges. Nothing is ever published or signed by itself. A network error is not a new
version: the engine is simply skipped this time.

Exit code 0 (even when there is news: it is the pull request that announces it). The report is written to
veille-rapport.md (body of the pull request)."""

import argparse
import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "src"))

from lutin import engine_updates  # noqa: E402

SOURCE = RACINE / "tools" / "moteurs.source.json"
ETAT = RACINE / "tools" / "veille_moteurs.json"
RAPPORT = RACINE / "veille-rapport.md"


def http_json(url, delay=20):
    """GET `url` and decode its JSON body (GitHub API headers)."""
    req = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "lutin-veille"})
    with urllib.request.urlopen(req, timeout=delay) as r:
        return json.loads(r.read().decode("utf-8"))


PRE_PUBLICATION = re.compile(r"(rc|alpha|beta|dev|pre)[.\-_]?\d*$", re.I)


def derniere_version(depot, read=http_json, pattern=None):
    """(tag, URL of the publication) of the latest stable release of the repository, or None if there is none.

    We read the list of releases, not "latest": some repositories point "latest" to something other than their versions
    (llama.cpp numbers its versions bNNNN). `pattern`: a regex the tag must match. Drafts are ignored; without a
    pattern, pre-releases and rc are ignored too (llama.cpp marks all its versions "pre-release": its pattern is
    enough).
    """
    releases = read(f"https://api.github.com/repos/{depot}/releases?per_page=15")
    for r in releases if isinstance(releases, list) else []:
        tag = str(r.get("tag_name") or "")
        if (
            not tag
            or r.get("draft")
            or (pattern and not re.match(pattern, tag))
            or (not pattern and (r.get("prerelease") or PRE_PUBLICATION.search(tag)))
        ):
            continue
        return tag, str(r.get("html_url") or f"https://github.com/{depot}/releases")
    return None


def surveiller(engines, state, read=http_json):
    """(new state, changes): `engines` = [{id, nom, depot, version_testee?}], `state` = {id: {depot, vue}}.

    A change is {id, nom, depot, ancienne, nouvelle, adresse, testee}. The first pass for an engine (no version seen
    yet) records its version without announcing it. A network error keeps the old state.
    """
    new_state, changes = dict(state), []
    for m in engines:
        if not m.get("depot"):
            continue
        try:
            latest = derniere_version(m["depot"], read, m.get("etiquette"))
        except (urllib.error.URLError, OSError, ValueError):
            continue
        if latest is None:
            continue
        tag, url = latest
        previous = (state.get(m["id"]) or {}).get("vue", "")
        new_state[m["id"]] = {"depot": m["depot"], "vue": tag}
        if previous and tag != previous and engine_updates.latest(tag, previous):
            changes.append(
                {
                    "id": m["id"],
                    "nom": m["nom"],
                    "depot": m["depot"],
                    "ancienne": previous,
                    "nouvelle": tag,
                    "adresse": url,
                    "testee": m.get("version_testee", ""),
                }
            )
    return new_state, changes


def rapport(changes):
    """The text of the pull request."""
    if not changes:
        return "Aucune nouvelle version de moteur depuis la dernière veille.\n"
    lines = [
        "# Nouvelles versions de moteurs",
        "",
        "Cette demande de fusion a été ouverte automatiquement. **Rien n'a été testé, signé ni publié.** Pour chaque moteur : lire les notes de publication, essayer si besoin,",
        "puis mettre à jour `tools/moteurs.source.json` (`version_testee`, notes, version du catalogue), relancer `python tools/sign_engine_catalog.py` et fusionner.",
        "",
    ]
    for change in changes:
        tested = (
            " (version testée par Lutin : {})".format(change["testee"])
            if change["testee"]
            else " (aucune version testée enregistrée)"
        )
        lines.append(
            "- **{}** : {} → [{}]({}){}".format(
                change["nom"], change["ancienne"], change["nouvelle"], change["adresse"], tested
            )
        )
    return "\n".join(lines) + "\n"


def principal(argv=None):
    """Compare the engines with their last seen version, write the state and the report; returns the exit code."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sans-ecrire", action="store_true", help="comparer sans toucher à l'état ni au rapport")
    args = parser.parse_args(argv)
    engines = json.loads(SOURCE.read_text(encoding="utf-8"))["moteurs"]
    state = json.loads(ETAT.read_text(encoding="utf-8")) if ETAT.is_file() else {}
    new_state, changes = surveiller(engines, state)
    text = rapport(changes)
    print(text)
    if not args.sans_ecrire:
        ETAT.write_text(
            json.dumps(new_state, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
        )
        if changes:
            RAPPORT.write_text(text, encoding="utf-8", newline="\n")
        elif RAPPORT.exists():
            RAPPORT.unlink()
    return 0


if __name__ == "__main__":
    sys.exit(principal())
