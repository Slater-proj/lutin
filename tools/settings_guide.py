"""Write `src/lutin/data/settings_guide.json`: what every setting is called, does and may hold, for the assistant of Lutin.

The page is where a setting is named and explained (`frontend/src/lib/settings.ts`, `messages.fr.ts`, `messages.en.ts`). The
server needs the same words to tell a person which setting to change, and to offer the change (`lutin.lutin_guide`): they
are copied from there, never written twice. `tests/test_lutin_guide.py` fails when the copy is out of date.

    python tools/settings_guide.py          says whether the file is up to date
    python tools/settings_guide.py --write  writes it
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIB = ROOT / "frontend" / "src" / "lib"
OUTPUT = ROOT / "src" / "lutin" / "data" / "settings_guide.json"
FIELD = re.compile(r"\{ name: \"(\w+)\", group: \"(\w+)\", kind: \"(\w+)\"([^\n]*)\},")
NUMBER = r"%s: (-?[\d.]+)"


def texts(language):
    """`{key: text}` of the settings in one language."""
    source = (LIB / f"messages.{language}.ts").read_text(encoding="utf-8")
    found = re.findall(r'^\s*"(settings\.[fho]\.[\w.]+)": ("(?:[^"\\]|\\.)*")', source, re.M)
    return {key: json.loads(text) for key, text in found}


def guide():
    source = (LIB / "settings.ts").read_text(encoding="utf-8")
    places = dict(re.findall(r"^\s{2}(\w+): \"(#/[\w/]+)\"", source.split("GROUP_PLACES")[1].split("}")[0], re.M))
    words = {language: texts(language) for language in ("fr", "en")}
    entries = {}
    for name, group, kind, rest in FIELD.findall(source):
        entry = {"place": places[group], "kind": kind}
        for bound in ("min", "max"):
            number = re.search(NUMBER % bound, rest)
            if number:
                entry[bound] = float(number.group(1)) if "." in number.group(1) else int(number.group(1))
        options = re.search(r"options: \[([^\]]*)\]", rest)
        if options:
            entry["options"] = re.findall(r'"([^"]+)"', options.group(1))
            entry["labels"] = {
                language: {option: known[f"settings.o.{name}.{option}"] for option in entry["options"]}
                for language, known in words.items()
            }
        if "nullable: true" in rest:
            entry["nullable"] = True
        for language, known in words.items():
            entry[language] = [known[f"settings.f.{name}"], known[f"settings.h.{name}"]]
        entries[name] = entry
    return entries


def text():
    return json.dumps(guide(), ensure_ascii=False, indent=1, sort_keys=True) + "\n"


def main():
    if "--write" in sys.argv[1:]:
        OUTPUT.write_text(text(), encoding="utf-8", newline="\n")
        print(f"{OUTPUT.name}: {len(guide())} settings")
        return 0
    current = OUTPUT.read_text(encoding="utf-8") if OUTPUT.is_file() else ""
    print("up to date" if current == text() else "out of date: run with --write")
    return 0 if current == text() else 1


if __name__ == "__main__":
    sys.exit(main())
