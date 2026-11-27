"""A fake GitHub for the tests of third-party skills: repositories {owner/name: {path: content or (content, mode)}}, served like\nthe API (tree) and raw.githubusercontent.com (files)."""

import json
import urllib.request

SKILL = "---\nname: {nom}\ndescription: {desc}\nlicense: MIT\n---\n\n# {nom}\n\nFais ceci puis cela.\n"


class FauxGithub:
    """Repositories {owner/repo: {path: content or (content, mode)}}, served like the API (tree) and raw.githubusercontent.com (files)."""

    def __init__(self, depots):
        self.depots, self.appels, self.limite = depots, [], False
        self.entetes = []

    def __call__(self, url, entetes=None):
        self.appels.append(url)
        self.entetes.append(dict(entetes or {}))
        if self.limite:
            return 403, {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "1893456000"}, b""
        if url.startswith("https://api.github.com/repos/") and "/git/trees/" in url:
            depot = "/".join(url.split("/")[4:6])
            if depot not in self.depots:
                return 404, {}, b""
            return 200, {}, json.dumps(self.arbre(depot)).encode()
        if url.startswith("https://raw.githubusercontent.com/"):
            parts = url.split("/")
            depot, path = "/".join(parts[3:5]), "/".join(parts[6:])
            content = self.depots.get(depot, {}).get(urllib.request.unquote(path))
            if content is None:
                return 404, {}, b""
            content = content[0] if isinstance(content, tuple) else content
            return 200, {}, content if isinstance(content, bytes) else content.encode("utf-8")
        if url.startswith("https://api.github.com/search/repositories"):
            return (
                200,
                {},
                json.dumps(
                    {
                        "items": [
                            {
                                "full_name": "a/skills-1",
                                "stargazers_count": 12,
                                "description": "Des skills",
                                "pushed_at": "2026-11-01T00:00:00Z",
                            }
                        ]
                    }
                ).encode(),
            )
        return 404, {}, b""

    def arbre(self, depot):
        """The git tree of a repository, as the API returns it: one blob per file, one tree per folder."""
        files = self.depots[depot]
        entries, folders = [], {}
        for path, content in sorted(files.items()):
            raw = content[0] if isinstance(content, tuple) else content
            mode = content[1] if isinstance(content, tuple) else "100644"
            size = len(raw if isinstance(raw, bytes) else raw.encode("utf-8"))
            entries.append(
                {"path": path, "type": "blob", "mode": mode, "size": size, "sha": "b%06d" % (hash(path) % 10**6)}
            )
            parent = path
            while "/" in parent:
                parent = parent.rsplit("/", 1)[0]
                folders.setdefault(parent, []).append((path, size))
        for folder, contents in folders.items():
            entries.append(
                {"path": folder, "type": "tree", "mode": "040000", "sha": "t" + str(abs(hash(tuple(contents))) % 10**8)}
            )
        return {"sha": "racine" + str(abs(hash(tuple(sorted(files)))) % 10**6), "truncated": False, "tree": entries}


def depot_type(**plus):
    """A repository with a few skills, a copy under .gemini and a node_modules folder to skip; `plus` adds or replaces files."""
    d = {
        "skills/pdf/SKILL.md": SKILL.format(nom="pdf", desc="Travailler avec des fichiers PDF"),
        "skills/pdf/scripts/lire.py": "print('lit un pdf')\n",
        "skills/pdf/LICENSE.txt": "MIT",
        "skills/docx/SKILL.md": SKILL.format(nom="docx", desc="Créer des documents Word"),
        "skills/docx/references/guide.md": "# Guide\n",
        ".gemini/skills/pdf/SKILL.md": SKILL.format(nom="pdf", desc="copie"),
        "node_modules/x/SKILL.md": "---\nname: x\n---\n",
        "README.md": "# Dépôt",
    }
    d.update(plus)
    return d
