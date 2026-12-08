"""A "Claude" project (the repository of a Claude Code user: CLAUDE.md, the .claude/ folder) as a source of context for
Lutin.

In the working folder, Lutin recognises: `CLAUDE.md` (and `CLAUDE.local.md`, `.claude/CLAUDE.md`),
`.claude/skills/<name>/SKILL.md`, `.claude/commands/**/*.md`, `.claude/agents/*.md` and `.claude/rules/**/*.md`. The
content of CLAUDE.md goes into the model's instructions (with its `@path` imports, one level deep). Skills, commands,
agents and rules are LISTED with their description and read on demand, like the `skills/` sheets of Lutin. One can work
in the repository itself (the same files serve Claude Code and Lutin: nothing is lost when going from one to the other)
or in a copy (the original is never touched).
"""

import re
import shutil
from pathlib import Path

from . import prompt_layout
from .i18n import t as _t

CONTEXT_FILES = ("CLAUDE.md", "CLAUDE.local.md", ".claude/CLAUDE.md")
MAX_PER_LIST = 80
CONTEXT_LIMIT = 7000
IMPORT_LIMIT = 3000
COPY_MAX_BYTES = 1_500_000_000
COPY_IGNORED = (
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    "dist",
    "build",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    "target",
    ".terraform",
)
RE_IMPORT = re.compile(r"^@(\S+)\s*$")


def frontmatter(text):
    """Return {key: value} of the `---` header of a Markdown file (one-line values, or a folded `>` / `|` block); {}
    when there is none."""
    lines = text.lstrip("\ufeff").splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    d, key = {}, None
    for line in lines[1:]:
        if line.strip() == "---":
            break
        m = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if m and not line.startswith((" ", "\t")):
            key, v = m.group(1), m.group(2).strip()
            d[key] = "" if v in (">", "|", ">-", "|-") else v.strip("\"'")
        elif key and line.startswith((" ", "\t")) and line.strip():
            d[key] = (d[key] + " " + line.strip()).strip()
    return d


def _description(path):
    """Return the description of a file: its `description:` header, otherwise its first line of text; 200 characters at
    most."""
    try:
        texte = path.read_text(encoding="utf-8-sig", errors="ignore")[:4000]
    except OSError:
        return ""
    d = frontmatter(texte).get("description")
    if not d:
        body = texte.split("---", 2)[-1] if texte.lstrip().startswith("---") else texte
        d = next((line.strip().lstrip("#").strip() for line in body.splitlines() if line.strip()), "")
    return d[:200]


def _md_files(folder):
    """Return the Markdown files under a folder, sorted; none when the folder cannot be read."""
    try:
        return sorted(p for p in folder.rglob("*.md") if p.is_file())
    except OSError:
        return []


def _quarantined(folder) -> bool:
    from . import skill_quarantine

    return not skill_quarantine.usable(folder)


def detect(root):
    """Return what the folder holds on the Claude side: {contexte, regles, skills, commandes, agents}.

    Paths are relative, with "/"; skills, commands and agents come with a description.
    """
    root = Path(root)
    c = root / ".claude"
    contexte = [f for f in CONTEXT_FILES if (root / f).is_file()]
    skills = []
    try:
        for d in sorted(p for p in (c / "skills").iterdir() if p.is_dir()):
            f = d / "SKILL.md"
            if f.is_file():
                skills.append(
                    {
                        "nom": frontmatter(f.read_text(encoding="utf-8-sig", errors="ignore")[:4000]).get("name")
                        or d.name,
                        "description": _description(f),
                        "chemin": f.relative_to(root).as_posix(),
                        # a third-party skill waiting for the person's validation (SECURITY-010)
                        "quarantaine": _quarantined(d),
                    }
                )
    except OSError:
        pass
    commandes = [
        {
            "nom": f.relative_to(c / "commands").with_suffix("").as_posix().replace("/", ":"),
            "description": _description(f),
            "chemin": f.relative_to(root).as_posix(),
        }
        for f in _md_files(c / "commands")
    ]
    agents = [
        {"nom": f.stem, "description": _description(f), "chemin": f.relative_to(root).as_posix()}
        for f in _md_files(c / "agents")
    ]
    regles = [f.relative_to(root).as_posix() for f in _md_files(c / "rules")]
    return {
        "contexte": contexte,
        "regles": regles[:MAX_PER_LIST],
        "skills": skills[:MAX_PER_LIST],
        "commandes": commandes[:MAX_PER_LIST],
        "agents": agents[:MAX_PER_LIST],
    }


def is_empty(d):
    """True when a detected result holds nothing at all."""
    return not any(d.get(k) for k in ("contexte", "regles", "skills", "commandes", "agents"))


def summary(d):
    """Return one sentence saying what was found."""
    parts = []
    if d["contexte"]:
        parts.append(", ".join(d["contexte"]))
    for key, model in (
        ("skills", _t("{} skill(s)")),
        ("commandes", _t("{} commande(s)")),
        ("agents", _t("{} agent(s)")),
        ("regles", _t("{} règle(s)")),
    ):
        if d[key]:
            parts.append(model.format(len(d[key])))
    return ", ".join(parts)


def context_text(root, limit=CONTEXT_LIMIT):
    """Return the content of the folder's CLAUDE.md files, with their `@path` imports (one level, inside the folder
    only).

    The result is cut to `limit` characters.
    """
    root = Path(root).resolve()
    out = []
    for name in CONTEXT_FILES:
        f = root / name
        if not f.is_file():
            continue
        try:
            texte = f.read_text(encoding="utf-8-sig", errors="ignore")
        except OSError:
            continue
        lines = []
        for line in texte.splitlines():
            m = RE_IMPORT.match(line.strip())
            if m:
                target = (f.parent / m.group(1)).resolve()
                if (target == root or root in target.parents) and target.is_file() and target.name != f.name:
                    try:
                        lines.append(
                            "[{}]\n{}".format(
                                target.relative_to(root).as_posix(),
                                target.read_text(encoding="utf-8-sig", errors="ignore")[:IMPORT_LIMIT],
                            )
                        )
                        continue
                    except OSError:
                        pass
            lines.append(line)
        out.append("## {}\n{}".format(name, "\n".join(lines).strip()))
    return "\n\n".join(out)[:limit]


def _list(title, elements, room=None):
    """Return a Markdown list of the elements (path, name, description) under a title; '' when there are none.

    `room`: the characters the lines may take (None: all of them). The first ones are kept, and a last line says how many
    are not shown. Returns the text; `_list_size` counts what a list took."""
    if not elements:
        return ""
    lines = [
        "- {}{}".format(
            e["chemin"], (" (" + e["nom"] + ") : " + e["description"]) if e["description"] else (" (" + e["nom"] + ")")
        )
        for e in elements
    ]
    if room is not None:
        kept, used = [], 0
        for line in lines:
            if used + len(line) + 1 > room:
                break
            kept.append(line)
            used += len(line) + 1
        if len(kept) < len(lines):
            kept.append(_t("[{} en tout, {} ici.]").format(len(lines), len(kept)))
        lines = kept
    return "\n\n## " + title + "\n" + "\n".join(lines)


LISTS_MIN, LISTS_MAX = 500, 12000


def prompt_block(root, limit=CONTEXT_LIMIT, with_context=True, num_ctx=None):
    """Return the part of the model's instructions that comes from the Claude project of the working folder; "" when
    there is none.

    num_ctx: the window, when known: the text and the lists then keep to their share of it (None: as they are)."""
    d = detect(root)
    if is_empty(d):
        return ""
    texte = _t(
        "\n\n# PROJET CLAUDE (CLAUDE.md et dossier .claude/ du dossier de travail)\n"
        "Ces fichiers viennent d'un projet utilisé avec Claude Code : suis-les comme les consignes du projet. Le contenu des skills, commandes et agents se lit avec l'outil « lire » quand le sujet se présente.\n"
    )
    if num_ctx:
        limit = min(limit, prompt_layout.share_budget(num_ctx, prompt_layout.INSTRUCTIONS_SHARE, 600, limit))
    ctx = context_text(root, limit) if with_context else ""  # without: AGENTS.md comes first (ADR 0029)
    if ctx:
        texte += "\n" + ctx
    # The four lists share a part of the window; each one is served in turn from what the one before left.
    left = (
        prompt_layout.share_budget(num_ctx, prompt_layout.CLAUDE_LISTS_SHARE, LISTS_MIN, LISTS_MAX) if num_ctx else None
    )
    rules = ["- " + r for r in d["regles"]]
    lists = (
        # a skill in quarantine is not offered to the model until the person validates it (SECURITY-010)
        (_t("Skills (.claude/skills)"), [s for s in d["skills"] if not s.get("quarantaine")]),
        (
            _t("Commandes (.claude/commands) : si l'utilisateur en nomme une, lis son fichier et applique-la"),
            d["commandes"],
        ),
        (_t("Agents (.claude/agents)"), d["agents"]),
    )
    for title, elements in lists:
        part = _list(title, elements, left)
        texte += part
        if left is not None:
            left = max(0, left - len(part))
    if rules:
        title = "\n\n## " + _t("Règles (.claude/rules)") + "\n"
        if left is not None:
            kept, used = [], 0
            for line in rules:
                if used + len(line) + 1 > left:
                    break
                kept.append(line)
                used += len(line) + 1
            if len(kept) < len(rules):
                kept.append(_t("[{} en tout, {} ici.]").format(len(rules), len(kept)))
            rules = kept
        texte += title + "\n".join(rules)
    return texte + "\n"


def markdown_body(text):
    """Return the text of a Markdown file without its `---` header."""
    text = text.lstrip("\ufeff")
    if text.startswith("---"):
        parts = text.split("\n---", 1)
        if len(parts) == 2:
            return parts[1].split("\n", 1)[1] if "\n" in parts[1] else ""
    return text


def command(root, name, arguments=""):
    """Return the message to send for the project's command `.claude/commands/<name>.md`.

    The file is given without its header, with $ARGUMENTS (everything after the name) and $1, $2... (word by word)
    replaced. The shell lines ("!...") of a Claude Code command are NOT run: the model is told so, and it can run them
    with the "executer" tool, with the user's agreement. Raise ValueError when the command does not exist.
    """
    root = Path(root)
    found = next((c for c in detect(root)["commandes"] if c["nom"] == name), None)
    if not found:
        raise ValueError(_t("Commande du projet inconnue : {}").format(name))
    texte = markdown_body((root / found["chemin"]).read_text(encoding="utf-8-sig", errors="ignore")[:20000]).strip()
    words = arguments.split()
    texte = re.sub(
        r"\$(\d)", lambda m: words[int(m.group(1)) - 1] if 1 <= int(m.group(1)) <= len(words) else "", texte
    ).replace("$ARGUMENTS", arguments.strip())
    if re.search(r"^!|!`", texte, re.M):
        texte += "\n\n" + _t(
            "(Les lignes de commande « !… » de cette commande ne sont pas exécutées toutes seules : lance-les avec l'outil « executer » si besoin.)"
        )
    return texte


def size_to_copy(source):
    """Return the bytes to copy (without the heavy folders: node_modules, .venv...), or the limit as soon as it is
    passed."""
    total = 0
    for p in Path(source).rglob("*"):
        if any(part in COPY_IGNORED for part in p.relative_to(source).parts):
            continue
        try:
            if p.is_file() and not p.is_symlink():
                total += p.stat().st_size
        except OSError:
            continue
        if total > COPY_MAX_BYTES:
            break
    return total


def copy(source, target):
    """Copy the project into `target` (a new folder or an empty one), git history included (`.git`).

    One can then compare, merge or push with the usual git tools. The heavy folders (node_modules, .venv...) are not
    copied. Return the folder created.
    """
    source, target = Path(source).resolve(), Path(target).resolve()
    if not source.is_dir():
        raise ValueError(_t("Ce dossier n'existe pas : {}").format(source))
    if target == source or source in target.parents or target in source.parents:
        raise ValueError(_t("La copie ne peut pas être dans le projet (ni le contenir)."))
    if target.exists() and any(target.iterdir()):
        raise ValueError(_t("Le dossier de destination n'est pas vide : {}").format(target))
    if size_to_copy(source) > COPY_MAX_BYTES:
        raise ValueError(
            _t(
                "Ce projet est trop gros pour être copié (plus de 1,5 Go hors dossiers techniques) : travaille dedans plutôt."
            )
        )
    shutil.copytree(source, target, symlinks=True, ignore=shutil.ignore_patterns(*COPY_IGNORED), dirs_exist_ok=True)
    return target
