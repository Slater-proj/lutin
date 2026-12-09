"""Compute the version of a release from the git history. Used by .github/workflows/release.yml.

    python tools/next_version.py --mode release   # merge into main: new stable version + tag vX.Y.Z
    python tools/next_version.py --mode rc --branche ma-branche --numero 42      # branch: candidate X.Y.ZrcN+ma.branche, WITHOUT a tag

Rules (conventional commits, subject of the form `type: description`):
  `feat!:` / `fix!:` or "BREAKING CHANGE" in the message  -> major version (while the major is 0: minor)
  `feat:`                                                  -> minor version
  everything else (`fix:`, `docs:`, `chore:`, free subject...) -> patch
Every merge into main makes a release (at least a patch). The first release is 0.1.0.
If HEAD already carries a tag, there is nothing to release.
Output: `key=value` lines (version, base, niveau, publier, etiquette, prerelease), ready for $GITHUB_OUTPUT.

Release channel (docs/adr/0004-release-cadence.md): the file `tools/release_channel.json` of the versioned
repository, if it exists, says what `main` releases.
  {"channel": "alpha", "target": "1.0.0"}   -> PRE-releases 1.0.0a1, 1.0.0a2... ("beta": b1...; "rc": rc1...),
                                               tag v1.0.0a1, `prerelease=true`: never "latest release" on GitHub,
                                               never the Docker image :latest, never offered by the update notice
  {"channel": "stable", "target": "1.0.0"}  -> the aimed stable version (1.0.0), then the usual computation
  no file                                   -> the usual computation (this is the case of the 0.x line)
On a branch, with a target, the candidate is called `1.0.0.devN+ma.branche` (always smaller than 1.0.0a1).
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

RE_ETIQUETTE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
RE_PRE = re.compile(r"^v(\d+\.\d+\.\d+)(a|b|rc)(\d+)$")
RE_CIBLE = re.compile(r"^\d+\.\d+\.\d+$")
PHASES = {"alpha": "a", "beta": "b", "rc": "rc"}
FICHIER_CANAL = Path("tools") / "release_channel.json"
RE_TITRE = re.compile(r"^(?P<type>[a-z]+)(\([^)]*\))?(?P<rupture>!)?:\s")


def derniere_etiquette(etiquettes):
    """The highest stable tag vX.Y.Z as a tuple, or None."""
    versions = [tuple(int(x) for x in m.groups()) for e in etiquettes if (m := RE_ETIQUETTE.match(e.strip()))]
    return max(versions) if versions else None


def niveau_de_changement(messages):
    """'majeur' | 'mineur' | 'correctif' from the commit messages (subject and body)."""
    level = "correctif"
    for message in messages:
        title = message.strip().splitlines()[0] if message.strip() else ""
        m = RE_TITRE.match(title)
        if "BREAKING CHANGE" in message or (m and m.group("rupture")):
            return "majeur"
        if m and m.group("type") == "feat":
            level = "mineur"
    return level


def suivante(base, niveau):
    """The next version (tuple); None -> first release 0.1.0.

    While the major is 0, a breaking change only makes a minor.
    """
    if base is None:
        return (0, 1, 0)
    major, minor, patch = base
    if niveau == "majeur" and major > 0:
        return (major + 1, 0, 0)
    if niveau in ("majeur", "mineur"):
        return (major, minor + 1, 0)
    return (major, minor, patch + 1)


def texte(v):
    """The version tuple as text, for example (1, 2, 0) -> '1.2.0'."""
    return "{}.{}.{}".format(*v)


def identifiant_local(branche):
    """The PEP 440 local part (letters, digits, dots) built from a branch name."""
    return re.sub(r"[^a-z0-9]+", ".", branche.lower()).strip(".") or "branche"


def lire_canal(path=FICHIER_CANAL):
    """The release channel of the repository: {"channel", "target"}. No file: stable channel without a target.

    An unreadable or inconsistent file is an error (ValueError), never a silent fall back to the stable channel:
    that would publish a "latest" version by accident.
    """
    path = Path(path)
    if not path.is_file():
        return {"channel": "stable", "target": ""}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ValueError(f"{path} illisible : {e}") from e
    channel, target = (data.get("channel"), data.get("target") or "") if isinstance(data, dict) else (None, "")
    if (
        channel not in ("stable", *tuple(PHASES))
        or not isinstance(target, str)
        or (target and not RE_CIBLE.match(target))
        or (channel in PHASES and not target)
    ):
        raise ValueError(
            f'{path} : il faut "channel" (stable, alpha, beta ou rc) et, sauf pour stable, "target" de la forme X.Y.Z'
        )
    return {"channel": channel, "target": target}


def numero_de_pre_version(etiquettes, cible, phase):
    """The number of the next pre-release of this target and this phase: 1, or the highest published + 1."""
    already = [
        int(m.group(3))
        for e in etiquettes
        if (m := RE_PRE.match(e.strip())) and m.group(1) == cible and m.group(2) == phase
    ]
    return max(already, default=0) + 1


def calcul(etiquettes, messages, mode, branche="", numero=0, etiquettes_de_head=(), canal=None):
    """The output lines (`key=value` in the CLI) for a mode, the known tags and the commit messages since the last tag."""
    canal = canal or {"channel": "stable", "target": ""}
    base = derniere_etiquette(etiquettes)
    level = niveau_de_changement(messages)
    following = suivante(base, level)
    target = tuple(int(x) for x in canal["target"].split(".")) if canal["target"] else None
    if target and (base is None or target > base):
        following = target  # the aimed version, until it is published
    elif target and canal["channel"] in PHASES:
        raise ValueError(
            "la cible {} est déjà publiée (dernière version stable : {}) : change tools/release_channel.json".format(
                canal["target"], texte(base)
            )
        )
    elif target and mode == "release" and level != "correctif":
        # A stable line already published (main after 2.0.0) takes fixes only: a new feature or a breaking change would
        # publish the next minor or major from this branch, beside the line prepared elsewhere (lutin/v2.1).
        raise ValueError(
            "la ligne {} est publiée : un changement « {} » ne sort pas en correctif. Pour publier la ligne suivante, "
            "mets sa version dans « target » de tools/release_channel.json".format(canal["target"], level)
        )
    output = {"base": texte(base) if base else "", "niveau": level if base else "premiere", "prerelease": "false"}
    if mode == "release":
        already = any(RE_ETIQUETTE.match(e.strip()) or RE_PRE.match(e.strip()) for e in etiquettes_de_head)
        version = texte(following)
        if canal["channel"] in PHASES:
            phase = PHASES[canal["channel"]]
            version = f"{version}{phase}{numero_de_pre_version(etiquettes, version, phase)}"
            output["prerelease"] = "true"
        output.update(version=version, etiquette="v" + version, publier="false" if already else "true")
    elif target and following == target:
        output.update(
            version=f"{texte(following)}.dev{int(numero)}+{identifiant_local(branche)}",
            etiquette="",
            publier="true",
        )
    else:
        output.update(
            version=f"{texte(following)}rc{int(numero)}+{identifiant_local(branche)}",
            etiquette="",
            publier="true",
        )
    return output


def git(*args):
    """Run a git command in the current folder and return its standard output."""
    return subprocess.run(
        ["git", "-c", "safe.directory=*", *list(args)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    ).stdout


def principal(argv=None):
    """Command-line entry point: print the release computation as `key=value` lines; returns the exit code."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mode", choices=("release", "rc"), required=True)
    parser.add_argument("--branche", default="")
    parser.add_argument("--numero", type=int, default=0, help="numéro de la candidate (numéro d'exécution de la CI)")
    parser.add_argument(
        "--canal",
        default=str(FICHIER_CANAL),
        help="fichier du canal de publication (par défaut tools/release_channel.json du dépôt courant)",
    )
    args = parser.parse_args(argv)
    try:
        canal = lire_canal(args.canal)
    except ValueError as e:
        print(f"canal de publication : {e}", file=sys.stderr)
        return 2
    etiquettes = git("tag", "--list", "v*").split()
    base = derniere_etiquette(etiquettes)
    span = f"v{texte(base)}..HEAD" if base else "HEAD"
    messages = [m for m in git("log", span, "--format=%B%x00").split("\x00") if m.strip()]
    try:
        output = calcul(
            etiquettes, messages, args.mode, args.branche, args.numero, git("tag", "--points-at", "HEAD").split(), canal
        )
    except ValueError as e:
        print(f"canal de publication : {e}", file=sys.stderr)
        return 2
    for key, value in output.items():
        print(f"{key}={value}")
    return 0


if __name__ == "__main__":
    sys.exit(principal())
