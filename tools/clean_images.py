"""Delete the old candidate ("rc") images from the ghcr.io registry: each branch publishes one, and they pile up.

    python tools/clean_images.py [--garder 5] [--jours 14] [--oui]        # without --oui: shows what would be deleted, deletes nothing

Rules: only the versions whose tags are ALL candidates (`rc-<branch>`, `0.2.0rc12-branch`, `1.0.0.dev12-branch`, with or
without `-slim`) are concerned. `latest`, `next`, `X.Y.Z`, published pre-releases (`1.0.0rc1`, `1.0.0a3-slim`) and
`slim` are never touched. The `--garder` most recent ones are kept, and everything younger than `--jours` days. Versions
without a tag are left alone (they are pieces of multi-platform images, or attestations). Uses GITHUB_TOKEN (package
scope: write); owner and package come from GITHUB_REPOSITORY.
"""

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

RE_RC = re.compile(
    r"^(rc-.+|\d+\.\d+\.\d+(rc\d+|\.dev\d+)-.+)$"
)  # a branch candidate: rc-<branch>, or its version (rcN, or .devN during a pre-release channel) followed by its branch
RE_PUBLISHED = re.compile(
    r"^\d+\.\d+\.\d+((a|b|rc)\d+)?(-slim|-rocm)?$"
)  # a version published from main (1.0.0rc1, 1.0.0rc1-slim): never touched


def est_candidate(tags):
    """True if the tags are all candidate tags and none of them is a published one."""
    return bool(tags) and all(RE_RC.match(e) and not RE_PUBLISHED.match(e) for e in tags)


def date(text):
    """The ISO 8601 timestamp of GitHub (UTC, may end with "Z") as a POSIX timestamp."""
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(timezone.utc).timestamp()


def selectionner(versions, garder=5, jours=14, maintenant=None):
    """The versions to delete: candidates only, except the `garder` most recent, and older than `jours` days."""
    maintenant = time.time() if maintenant is None else maintenant
    candidates = sorted(
        (v for v in versions if est_candidate(v.get("metadata", {}).get("container", {}).get("tags", []))),
        key=lambda v: date(v["updated_at"]),
        reverse=True,
    )
    return [v for v in candidates[garder:] if maintenant - date(v["updated_at"]) > jours * 86400]


def appel(url, token, method="GET"):
    """One GitHub API call. Returns (decoded body or None, URL of the next page or None)."""
    req = urllib.request.Request(
        url,
        method=method,
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "lutin-nettoyage",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        body = r.read()
        next_page = re.search(r'<([^>]+)>; rel="next"', r.headers.get("Link", ""))
        return (json.loads(body) if body else None), (next_page.group(1) if next_page else None)


def lister(base, token):
    """Every version of the package, following the pagination."""
    versions, url = [], base + "/versions?per_page=100"
    while url:
        page, url = appel(url, token)
        versions += page
    return versions


def principal(argv=None):
    """List the candidate images to delete, or delete them with `--oui`; returns the exit code."""
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--garder", type=int, default=5)
    parser.add_argument("--jours", type=int, default=14)
    parser.add_argument("--oui", action="store_true", help="supprimer pour de bon")
    args = parser.parse_args(argv)
    token, repo = os.environ.get("GITHUB_TOKEN", ""), os.environ.get("GITHUB_REPOSITORY", "")
    if not token or "/" not in repo:
        print("GITHUB_TOKEN et GITHUB_REPOSITORY sont nécessaires.", file=sys.stderr)
        return 2
    owner, package = repo.lower().split("/")
    versions = None
    for kind in ("users", "orgs"):
        base = f"https://api.github.com/{kind}/{owner}/packages/container/{package}"
        try:
            versions = lister(base, token)
            break
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
    if versions is None:
        print(f"Paquet introuvable : {owner}/{package}", file=sys.stderr)
        return 1
    to_delete = selectionner(versions, args.garder, args.jours)
    print(
        f"{len(versions)} versions au total, {len(to_delete)} candidates à supprimer (on garde les {args.garder} plus récentes et ce qui a moins de {args.jours} jours)."
    )
    for v in to_delete:
        tags = ", ".join(v["metadata"]["container"]["tags"])
        if args.oui:
            appel("{}/versions/{}".format(base, v["id"]), token, "DELETE")
            print("supprimée :", tags)
        else:
            print("serait supprimée :", tags)
    return 0


if __name__ == "__main__":
    sys.exit(principal())
