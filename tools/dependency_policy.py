"""The dependency policy of ADR 0053, checked by a program instead of by memory.

    python tools/dependency_policy.py check            the repository alone: admitted, locked, hashed, licensed (no network)
    python tools/dependency_policy.py online           asks PyPI and npm: every locked version is 14 days old, none withdrawn
    python tools/dependency_policy.py wheels FOLDER    the downloaded wheels: no start-up hook, an allowed licence
    python tools/dependency_policy.py wheelhouse FOLDER  downloads the wheels of the lock for the Windows installer
    python tools/dependency_policy.py sbom FILE        writes the CycloneDX list of everything Lutin ships
    python tools/dependency_policy.py lock             writes the two Python locks again (needs `uv`, a development tool)

Standard library only: this tool judges the dependencies, so it must not need one. Exit code 1 when a rule is broken.
"""

import concurrent.futures
import datetime
import email.parser
import hashlib
import json
import re
import subprocess
import sys
import tomllib
import urllib.parse
import urllib.request
import uuid
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNTIME_LOCK = "src/lutin/data/requirements.txt"  # shipped in the wheel: every installer installs from it
DEV_SOURCE, DEV_LOCK = "requirements/dev.in", "requirements/dev.txt"
POLICY = "requirements/policy.json"
NPM_LOCK = "frontend/package-lock.json"
COOLDOWN_DAYS = 14
WINDOWS_PYTHONS = ("3.12", "3.13", "3.14")  # the installer uses the Python already there when it is one of these

# ADR 0053 rule 4. 0BSD, CC0-1.0, BlueOak-1.0.0 and Python-2.0 ask for no more than MIT; they cover parts bundled inside
# admitted packages (numpy, the TypeScript helpers).
LICENCES = {
    "MIT",
    "MIT-0",
    "BSD-2-Clause",
    "BSD-3-Clause",
    "Apache-2.0",
    "ISC",
    "PSF-2.0",
    "MPL-2.0",
    "Zlib",
    "OFL-1.1",
    "0BSD",
    "CC0-1.0",
    "BlueOak-1.0.0",
    "Python-2.0",
}
CLASSIFIERS = {
    "MIT License": "MIT",
    "BSD License": "BSD-3-Clause",
    "Apache Software License": "Apache-2.0",
    "ISC License (ISCL)": "ISC",
    "Python Software Foundation License": "PSF-2.0",
    "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
}
# Python runs these by itself at start-up: a wheel that brings one runs code without being imported.
START_UP_HOOKS = re.compile(r"(^|/)(sitecustomize|usercustomize)(\.py|\.pyc|/)|(^|/)[^/]+\.pth$", re.I)


def normal(name):
    """The name of a Python package as PyPI compares it (PEP 503)."""
    return re.sub(r"[-_.]+", "-", name).lower()


def licence_allowed(expression):
    """Whether an SPDX expression is allowed: one side of an OR is enough, every side of an AND is needed."""
    text = (expression or "").strip()
    while text.startswith("(") and text.endswith(")") and _closes_at_the_end(text):
        text = text[1:-1].strip()
    if not text:
        return False
    for operator, rule in ((" OR ", any), (" AND ", all)):
        parts = _split_outside_brackets(text, operator)
        if len(parts) > 1:
            return rule(licence_allowed(part) for part in parts)
    return text.split(" WITH ")[0] in LICENCES


def _closes_at_the_end(text):
    depth = 0
    for position, character in enumerate(text):
        depth += (character == "(") - (character == ")")
        if depth == 0:
            return position == len(text) - 1
    return False


def _split_outside_brackets(text, operator):
    parts, depth, start, i = [], 0, 0, 0
    while i < len(text):
        depth += (text[i] == "(") - (text[i] == ")")
        if depth == 0 and text.startswith(operator, i):
            parts.append(text[start:i])
            i += len(operator)
            start = i
            continue
        i += 1
    return [*parts, text[start:]]


def read_lock(path):
    """The requirements of a pip lock: a list of {name, version, marker, hashes}. ValueError on a line pip could use to
    install something else than a named, pinned and hashed version."""
    found = []
    text = re.sub(r"\\\r?\n", " ", Path(path).read_text(encoding="utf-8"))
    for raw in text.splitlines():
        line = re.sub(r"(^|\s)#.*$", "", raw).strip()
        if not line:
            continue
        m = re.match(r"([A-Za-z0-9][\w.-]*)==([\w.!+-]+)\s*(?:;\s*(.*?))?\s*((?:--hash=\S+\s*)*)$", line)
        if not m:
            raise ValueError(f"{Path(path).name}: not a pinned version: {line[:80]}")
        hashes = re.findall(r"--hash=(\S+)", m.group(4))
        if not hashes or not all(re.fullmatch(r"sha256:[0-9a-f]{64}", h) for h in hashes):
            raise ValueError(f"{Path(path).name}: {m.group(1)} has no SHA-256 hash")
        found.append({"name": normal(m.group(1)), "version": m.group(2), "marker": m.group(3) or "", "hashes": hashes})
    return found


def npm_packages(root=ROOT):
    """The packages of package-lock.json: a list of {name, version, dev, path, …} as npm wrote them."""
    lock = json.loads((root / NPM_LOCK).read_text(encoding="utf-8"))
    return [
        {**entry, "name": entry.get("name") or path.split("node_modules/")[-1], "path": path}
        for path, entry in lock["packages"].items()
        if path
    ]


def read_policy(root=ROOT):
    """The admitted dependencies (requirements/policy.json)."""
    return json.loads((root / POLICY).read_text(encoding="utf-8"))


def direct_python(root=ROOT):
    """The names of the direct dependencies of pyproject.toml, extras included."""
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    lines = [
        *project.get("dependencies", []),
        *(x for e in project.get("optional-dependencies", {}).values() for x in e),
    ]
    return {normal(re.match(r"[\w.-]+", line).group(0)) for line in lines}


def check(root=ROOT):
    """The rules the repository can prove alone. Returns the list of problems."""
    problems, policy = [], read_policy(root)
    for path in (RUNTIME_LOCK, DEV_LOCK):
        try:
            locked = {p["name"] for p in read_lock(root / path)}
        except (OSError, ValueError) as error:
            problems.append(str(error))
            continue
        if path == RUNTIME_LOCK:
            core = {normal(n) for n in tomllib.loads((root / "pyproject.toml").read_text("utf-8"))["project"]["dependencies"]
                    for n in [re.match(r"[\w.-]+", n).group(0)]}  # fmt: skip
            problems += [f"pyproject.toml: {n} is not in {RUNTIME_LOCK} (run `lock`)" for n in sorted(core - locked)]
            if locked and not core:
                problems.append(f"{RUNTIME_LOCK}: packages are locked but pyproject.toml declares none")
    manifest = json.loads((root / "frontend/package.json").read_text(encoding="utf-8"))
    for ecosystem, direct in (("python", direct_python(root)), ("npm", set(manifest.get("dependencies", {})))):
        admitted = policy[ecosystem]
        problems += [f"{ecosystem}: {n} is not admitted in {POLICY}" for n in sorted(direct - set(admitted))]
        problems += [f"{ecosystem}: {n} is admitted but no longer used" for n in sorted(set(admitted) - direct)]
        for name, entry in admitted.items():
            missing = [k for k in ("need", "backing", "licence", "adr", "admitted") if not entry.get(k)]
            if missing:
                problems.append(f"{ecosystem}: {name} says nothing about {', '.join(missing)}")
            elif not licence_allowed(entry["licence"]):
                problems.append(f"{ecosystem}: {name}: licence {entry['licence']} is not allowed")
    for kind in ("dependencies", "devDependencies"):
        problems += [
            f"package.json: {n} is not pinned to one version ({v})"
            for n, v in manifest.get(kind, {}).items()
            if not re.fullmatch(r"\d+\.\d+\.\d+(-[\w.]+)?", v)
        ]
    for p in npm_packages(root):
        label = f"npm: {p['name']} {p.get('version')}"
        if not str(p.get("resolved", "")).startswith("https://registry.npmjs.org/"):
            problems.append(f"{label} does not come from the npm registry")
        if not str(p.get("integrity", "")).startswith("sha512-"):
            problems.append(f"{label} has no SHA-512 hash")
        if not licence_allowed(p.get("license") or policy["licences_read_by_hand"].get(p["name"])):
            problems.append(f"{label}: licence {p.get('license')} is not allowed")
        if p.get("hasInstallScript") and p["name"] not in policy["install_scripts_never_run"]:
            problems.append(f"{label} has an install script")
    for path, entry in policy["vendored"].items():
        file = root / path
        if not file.is_file():
            problems.append(f"vendored: {path} is missing")
        elif hashlib.sha256(file.read_bytes()).hexdigest() != entry["sha256"]:
            problems.append(f"vendored: {path} is not the file that was admitted")
        if not licence_allowed(entry["licence"]):
            problems.append(f"vendored: {path}: licence {entry['licence']} is not allowed")
    return problems


def _read_json(url):
    request = urllib.request.Request(url, headers={"User-Agent": "dependency-policy", "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=30) as answer:
        return json.load(answer)


def _released(ecosystem, name, version, read=_read_json):
    """(moment the version was published, reason it was withdrawn or '')."""
    if ecosystem == "npm":
        page = read("https://registry.npmjs.org/" + urllib.parse.quote(name, safe="@"))
        moment = page.get("time", {}).get(version)
        withdrawn = page.get("versions", {}).get(version, {}).get("deprecated") or ""
    else:
        page = read(f"https://pypi.org/pypi/{name}/{version}/json")
        moment = min((f["upload_time_iso_8601"] for f in page["urls"]), default=None)
        withdrawn = (page["info"].get("yanked_reason") or "yanked") if page["info"].get("yanked") else ""
    return (datetime.datetime.fromisoformat(moment) if moment else None), str(withdrawn)


def online(root=ROOT, now=None, read=_read_json):
    """The rules only the registries can prove: the cooldown, and no withdrawn version."""
    now = now or datetime.datetime.now(datetime.UTC)
    exceptions = read_policy(root)["cooldown_exceptions"]
    wanted = {("npm", p["name"], p["version"]) for p in npm_packages(root)}
    for path in (RUNTIME_LOCK, DEV_LOCK):
        wanted |= {("python", p["name"], p["version"]) for p in read_lock(root / path)}

    def judge(item):
        ecosystem, name, version = item
        label = f"{ecosystem}: {name} {version}"
        moment, withdrawn = _released(ecosystem, name, version, read)
        if moment is None:
            return f"{label} is unknown to its registry"
        if withdrawn:
            return f"{label} was withdrawn: {withdrawn[:120]}"
        age = (now - moment).days
        if age < COOLDOWN_DAYS and f"{name}=={version}" not in exceptions:
            return f"{label} is {age} days old: wait until {COOLDOWN_DAYS} days have passed"
        return None

    with concurrent.futures.ThreadPoolExecutor(12) as pool:
        return [problem for problem in pool.map(judge, sorted(wanted)) if problem]


def wheel_licence(metadata):
    """The licence a wheel declares, as an SPDX expression ('' when it says nothing usable)."""
    if metadata.get("License-Expression"):
        return metadata["License-Expression"]
    known = [
        CLASSIFIERS[c.split(" :: ")[-1]]
        for c in metadata.get_all("Classifier") or []
        if c.startswith("License :: ") and c.split(" :: ")[-1] in CLASSIFIERS
    ]
    return " OR ".join(known) or (metadata.get("License") or "").strip()


def wheels(folder, root=ROOT):
    """The rules only the files can prove: no code run at start-up, an allowed licence, no source archive."""
    problems, by_hand = [], read_policy(root)["licences_read_by_hand"]
    for file in sorted(Path(folder).iterdir()):
        if file.suffix != ".whl":
            problems.append(f"{file.name}: only wheels are installed, never a source archive")
            continue
        with zipfile.ZipFile(file) as z:
            names = z.namelist()
            problems += [f"{file.name}: brings a start-up hook ({n})" for n in names if START_UP_HOOKS.search(n)]
            described = next((n for n in names if re.fullmatch(r"[^/]+\.dist-info/METADATA", n)), None)
            if not described:
                problems.append(f"{file.name}: no METADATA")
                continue
            metadata = email.parser.Parser().parsestr(z.read(described).decode("utf-8", "replace"))
        licence = by_hand.get(normal(metadata["Name"])) or wheel_licence(metadata)
        if not licence_allowed(licence):
            problems.append(f"{file.name}: licence {licence[:60] or 'not said'} is not allowed")
    return problems


def wheelhouse(folder, root=ROOT, run=subprocess.run):
    """Download the wheels of the runtime lock for each Python of the Windows installer. Every file is checked against
    the hashes of the lock by pip. Returns the problems found in what was downloaded."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if not read_lock(root / RUNTIME_LOCK):
        return []
    for version in WINDOWS_PYTHONS:
        run(
            [sys.executable, "-m", "pip", "download", "--quiet", "--no-deps", "--require-hashes", "--only-binary", ":all:",
             "--platform", "win_amd64", "--python-version", version, "-r", str(root / RUNTIME_LOCK), "-d", str(folder)],
            check=True,
        )  # fmt: skip
    return wheels(folder, root)


def sbom(version="0.0.0", root=ROOT):
    """The CycloneDX 1.6 list of what Lutin ships: Python packages, libraries built into the page, vendored files."""
    policy = read_policy(root)

    def component(kind, name, number, licence, hashes):
        purl = {"python": f"pkg:pypi/{name}@{number}", "npm": f"pkg:npm/{name.replace('@', '%40')}@{number}"}[kind]
        entry = {"type": "library", "bom-ref": purl, "name": name, "version": number, "purl": purl}
        if licence:
            entry["licenses"] = [{"expression": licence}]
        if hashes:
            entry["hashes"] = hashes
        return entry

    parts = [
        # a lock lists one hash per wheel: an SBOM component describes one file, so they stay in the lock
        component("python", p["name"], p["version"], policy["python"].get(p["name"], {}).get("licence"), [])
        for p in read_lock(root / RUNTIME_LOCK)
    ]
    parts += [
        component("npm", p["name"], p["version"], p.get("license"), [])
        for p in npm_packages(root)
        if not p.get("dev") and not p.get("devOptional")
    ]
    parts += [
        component("npm", e["name"], e["version"], e["licence"], [{"alg": "SHA-256", "content": e["sha256"]}])
        for e in policy["vendored"].values()
    ]
    unique = {p["bom-ref"]: p for p in parts}
    root_ref = f"pkg:pypi/lutin@{version}"
    return {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "serialNumber": f"urn:uuid:{uuid.uuid5(uuid.NAMESPACE_URL, root_ref + json.dumps(sorted(unique)))}",
        "version": 1,
        "metadata": {
            "component": {
                "type": "application",
                "bom-ref": root_ref,
                "name": "lutin",
                "version": version,
                "licenses": [{"expression": "MIT"}],
            }
        },
        "components": [unique[k] for k in sorted(unique)],
        "dependencies": [{"ref": root_ref, "dependsOn": sorted(unique)}],
    }


def lock(root=ROOT, run=subprocess.run, now=None):
    """Write both locks for every system and Python at once, leaving out versions younger than the cooldown."""
    now = now or datetime.datetime.now(datetime.UTC)
    limit = (now - datetime.timedelta(days=COOLDOWN_DAYS)).strftime("%Y-%m-%dT00:00:00Z")
    for source, target in (("pyproject.toml", RUNTIME_LOCK), (DEV_SOURCE, DEV_LOCK)):
        run(
            ["uv", "pip", "compile", source, "--universal", "--python-version", "3.12", "--generate-hashes",
             "--only-binary", ":all:", "--exclude-newer", limit, "--upgrade", "--quiet", "--no-header",
             "--no-annotate", "-o", target],
            check=True, cwd=root,
        )  # fmt: skip
        file = root / target
        header = "# Written by `python tools/dependency_policy.py lock` (ADR 0053). Do not edit by hand.\n"
        file.write_text(header + file.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    return check(root)


def main(argv):
    """Run one command; returns the exit code."""
    commands = {"check": check, "online": online, "wheels": wheels, "wheelhouse": wheelhouse, "lock": lock}
    name, rest = (argv[0] if argv else ""), argv[1:]
    if name == "sbom" and rest:
        text = json.dumps(sbom(*rest[1:2]), indent=2) + "\n"
        Path(rest[0]).write_text(text, encoding="utf-8", newline="\n")
        print(f"{rest[0]}: {text.count('bom-ref') - 1} components")
        return 0
    if name not in commands or (name in ("wheels", "wheelhouse")) != bool(rest):
        print(__doc__)
        return 2
    problems = commands[name](*rest)
    for line in problems:
        print("✘ " + line)
    print(f"{name}: {len(problems)} problem(s)" if problems else f"{name}: OK")
    return 1 if problems else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main(sys.argv[1:]))
