"""Benchmark: measures WHAT a model does on THIS machine (speed, tool calls, code, French, instructions).

About twenty short questions with an answer checked automatically, each asked once, temperature 0: this is an
**indicator**, not a scientific ranking.
No code written by the model is run: the code questions ask for the result of a small program, checked by comparison.
Everything stays local (Ollama on this machine); the result is kept in the cache and can be exported to propose a
grade for the catalogue.
"""

import json
import re
import time
from pathlib import Path

from .config import replace_retrying
from .ollama_client import OllamaError
from .i18n import t as _t

QUESTIONS_CODE = [
    (
        "Que valent les valeurs affichées ? Réponds seulement par la valeur.\n```python\nx = [3, 1, 2]\nx.sort()\nprint(x[0] * 10 + x[-1])\n```",
        "13",
    ),
    (
        "Que valent les valeurs affichées ? Réponds seulement par la valeur.\n```python\nprint(sum(i * i for i in range(4)))\n```",
        "14",
    ),
    (
        'Que valent les valeurs affichées ? Réponds seulement par la valeur.\n```python\nprint("abc"[::-1].upper())\n```',
        "CBA",
    ),
    ("Combien de valeurs différentes prend i dans `for i in range(2, 10, 3)` ? Réponds seulement par le nombre.", "3"),
    (
        "Que valent les valeurs affichées ? Réponds seulement par la valeur.\n```python\nprint(len({1, 2, 2, 3}))\n```",
        "3",
    ),
    (
        'Que valent les valeurs affichées ? Réponds seulement par la valeur.\n```python\nprint("a-b-c".split("-")[1])\n```',
        "b",
    ),
    (
        "Que valent les valeurs affichées ? Réponds seulement par la valeur.\n```python\nprint(10 // 3 + 10 % 3)\n```",
        "4",
    ),
    (
        "Que valent les valeurs affichées ? Réponds seulement par la valeur.\n```python\nx = [1, 2, 3]\nprint([i * 2 for i in x if i != 2])\n```",
        "[2, 6]",
    ),
]
TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "lire",
            "description": "Lit un fichier du projet.",
            "parameters": {"type": "object", "properties": {"chemin": {"type": "string"}}, "required": ["chemin"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "chercher",
            "description": "Cherche un mot dans les fichiers du projet.",
            "parameters": {"type": "object", "properties": {"motif": {"type": "string"}}, "required": ["motif"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "lister",
            "description": "Liste le contenu d'un dossier du projet.",
            "parameters": {"type": "object", "properties": {"dossier": {"type": "string"}}, "required": ["dossier"]},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "executer",
            "description": "Lance une commande dans le dossier du projet.",
            "parameters": {"type": "object", "properties": {"commande": {"type": "string"}}, "required": ["commande"]},
        },
    },
]
CASES_TOOLS = [
    ("Ouvre le fichier docs/notes.md et dis-moi ce qu'il contient.", "lire", "notes.md"),
    ("Où est définie la fonction connexion dans le projet ?", "chercher", "connexion"),
    ("Montre-moi le contenu du dossier docs.", "lister", "docs"),
    ("Lance les tests avec la commande pytest.", "executer", "pytest"),
    ("Quelle est la capitale de la France ?", None, None),
    ("Bonjour, comment vas-tu ?", None, None),
]
WORDS_FR = {
    "le",
    "la",
    "les",
    "de",
    "des",
    "du",
    "un",
    "une",
    "et",
    "est",
    "que",
    "qui",
    "dans",
    "pour",
    "pas",
    "sur",
    "au",
    "aux",
    "ce",
    "cette",
    "il",
    "elle",
    "à",
    "en",
    "par",
    "se",
}
WORDS_EN = {"the", "and", "is", "of", "to", "in", "that", "it", "for", "with", "this", "are"}
NICKNAMES = {
    "vitesse": "Vitesse",
    "outils": "Appel d'outils",
    "code": "Code (lecture)",
    "francais": "Français",
    "consignes": "Consignes",
}


def code_label(question):
    """The small program of the question, on one line (so the detail can say WHICH ones failed)."""
    m = re.search(r"```python\s*(.*?)```", question, re.S)
    code = m.group(1) if m else question
    return " ; ".join(line.strip() for line in code.strip().splitlines() if line.strip())[:70]


def clean(text):
    """The answer without the reasoning block (<think>…</think>) and without extra spaces."""
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.S | re.I).strip()


def is_french(text):
    """True when the answer is mostly French and hardly English (at least five words)."""
    words = re.findall(r"[a-zàâçéèêëîïôûùüÿœ']+", text.lower())
    if len(words) < 5:
        return False
    fr = sum(m in WORDS_FR for m in words) / len(words)
    en = sum(m in WORDS_EN for m in words) / len(words)
    return fr >= 0.12 and en < 0.05


def exact_reply(text, expected):
    """True when the expected value stands alone (not stuck to other digits or letters) on the last or the first line,
    and the answer stays short.
    A final full stop does not count ("Le résultat est 14." is right); "14.5" is not "14". Before, a model that ended with
    a sentence was marked wrong for a good answer."""
    answer = clean(text).replace("`", "").replace('"', "").replace("'", "")
    if not answer or len(answer) > 400:
        return False
    lines = [line for line in answer.splitlines() if line.strip()]
    pattern = r"(?<![\w.])" + re.escape(expected) + r"(?!\w)(?!\.\w)"
    return any(re.search(pattern, line, re.I) for line in (lines[-1], lines[0]))


def three_bullets(text):
    """True when the answer is exactly three bullet lines (four lines at most in all)."""
    lines = [line.strip() for line in clean(text).splitlines() if line.strip()]
    bullets = [line for line in lines if line.startswith(("-", "•", "*"))]
    return len(bullets) == 3 and len(lines) <= 4


def valid_json(text):
    """True when the answer is a JSON object giving Paris and France (accents and case ignored)."""
    answer = re.sub(r"^```(?:json)?\s*|\s*```$", "", clean(text), flags=re.I).strip()
    try:
        d = json.loads(answer)
    except ValueError:
        return False

    def norm(v):
        return re.sub(r"[^a-z]", "", str(v).lower().replace("é", "e"))

    return isinstance(d, dict) and norm(d.get("ville")) == "paris" and norm(d.get("pays")) == "france"


def grade_speed(tok_s):
    """Speed grade from 2 (under 8 tokens/s) up to 10 (60 tokens/s and more)."""
    for threshold, grade in ((8, 2), (15, 4), (30, 6), (60, 8)):
        if tok_s < threshold:
            return grade
    return 10


def grades_from(r):
    """Grades from 0 to 10 per role, from the results. Simple formulas, written here so that they can be challenged."""

    def part(key):
        x = r.get(key)
        return x["points"] / x["sur"] if x and x.get("sur") else None

    tool_share, code, fr, cons = part("outils"), part("code"), part("francais"), part("consignes")
    notes = {}
    if tool_share is not None and code is not None:
        notes["code"] = round(10 * (0.6 * code + 0.4 * tool_share))
    if fr is not None and cons is not None:
        notes["creatif"] = round(10 * (0.6 * fr + 0.4 * cons))
    parts = [p for p in (tool_share, code, fr, cons) if p is not None]
    if len(parts) == 4:
        notes["polyvalent"] = round(10 * sum(parts) / 4)
    if r.get("vitesse", {}).get("tok_s") is not None:
        n = grade_speed(r["vitesse"]["tok_s"])
        # a model that does not call the tools is no use to Lutin
        notes["rapide"] = min(n, 4) if tool_share is not None and tool_share < 0.67 else n
    return notes


def _result(details):
    """The score AND the detail, question by question: "1/3" alone does not say which ones failed."""
    return {"points": sum(d["ok"] for d in details), "sur": len(details), "details": details}


class EngineAdapter:
    """Lets the bench talk to ANY engine (llama.cpp, OpenAI-compatible server...) as it talks to Ollama: the bench sends
    requests in Ollama's format and the engine translates them.
    A failure of the engine becomes an `OllamaError`, which the bench can grade."""

    def __init__(self, moteur):
        self.moteur = moteur

    def json(self, path, body=None, timeout=60, **_):
        """Same contract as OllamaClient.json, for /api/chat only."""
        if path != "/api/chat":
            raise OllamaError(_t("Le banc ne demande que /api/chat."))
        from . import gate

        try:
            return gate.chat(self.moteur, dict(body, stream=False), timeout, gate.MEASURING)
        # the engine's error (ErreurMoteur) is a ValueError
        except (ValueError, OSError) as e:
            raise OllamaError(str(e)) from e


class Bench:
    """The tests of one model, run through `ollama` (a client with a `json` method)."""

    def __init__(self, ollama, model, num_ctx=4096, timeout=300, options=None):
        self.ollama, self.modele, self.num_ctx, self.delai = ollama, model, num_ctx, timeout
        # Ollama options on top of the defaults (calibration puts num_thread here)
        self.options = dict(options or {})
        self.penser = True

    def demander(self, messages, tools=None, num_predict=200):
        """One chat request with the bench options. Retries once without the "think" setting if the model refuses it."""
        corps = {
            "model": self.modele,
            "messages": messages,
            "stream": False,
            "options": dict({"temperature": 0, "num_predict": num_predict, "num_ctx": self.num_ctx}, **self.options),
        }
        if tools:
            corps["tools"] = tools
        if self.penser:
            corps["think"] = False
        try:
            return self.ollama.json("/api/chat", corps, self.delai)
        except OllamaError:
            # some models refuse the "think" setting: retry without it
            if self.penser:
                self.penser = False
                corps.pop("think", None)
                return self.ollama.json("/api/chat", corps, self.delai)
            raise

    def texte(self, question, num_predict=120):
        """The text answer to one question."""
        return (
            self.demander([{"role": "user", "content": question}], num_predict=num_predict).get("message") or {}
        ).get("content", "")

    def vitesse(self):
        """Generation speed (tokens/s) and load time, from one long answer."""
        r = self.demander(
            [{"role": "user", "content": "Écris un texte d'environ 150 mots sur la mer."}], num_predict=200
        )
        n, duration = r.get("eval_count") or 0, (r.get("eval_duration") or 0) / 1e9
        prompt_count, prompt_duration = r.get("prompt_eval_count") or 0, (r.get("prompt_eval_duration") or 0) / 1e9
        if n < 5 or duration <= 0:
            return {"tok_s": None, "charge_s": round((r.get("load_duration") or 0) / 1e9, 1)}
        return {
            "tok_s": round(n / duration, 1),
            "charge_s": round((r.get("load_duration") or 0) / 1e9, 1),
            "lecture_tok_s": round(prompt_count / prompt_duration)
            if prompt_count >= 20 and prompt_duration > 0
            else None,
        }

    def outils(self):
        """Does the model call the right tool, and only when one is needed?"""
        details = []
        for question, expected, pattern in CASES_TOOLS:
            msg = (
                self.demander([{"role": "user", "content": question}], tools=TOOLS, num_predict=100).get("message")
                or {}
            )
            calls = msg.get("tool_calls") or []
            ok = False
            if expected is None:
                ok = not calls and bool(clean(msg.get("content")))
            elif calls:
                f = calls[0].get("function") or {}
                args = f.get("arguments")
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        args = {}
                ok = f.get("name") == expected and pattern in json.dumps(args or {}, ensure_ascii=False)
            names = {
                "lire": _t("Ouvrir un fichier avec l'outil « lire »"),
                "chercher": _t("Chercher un mot avec l'outil « chercher »"),
                "lister": _t("Lister un dossier avec l'outil « lister »"),
                "executer": _t("Lancer une commande avec l'outil « executer »"),
            }
            details.append(
                {
                    "test": names.get(expected)
                    or (
                        _t("Répondre directement, sans outil, à une question de culture générale")
                        if "capitale" in question
                        else _t("Répondre simplement, sans outil, à une salutation")
                    ),
                    "ok": ok,
                }
            )
        return _result(details)

    def code(self):
        """Reads small programs and gives the value they print."""
        details = [
            {"test": _t("Lire un programme : {}").format(code_label(q)), "ok": exact_reply(self.texte(q, 80), a)}
            for q, a in QUESTIONS_CODE
        ]
        return _result(details)

    def francais(self):
        """French: explains, translates, corrects, in correct French."""
        a = clean(self.texte("Explique en une phrase, en français, pourquoi le ciel est bleu.", 120))
        b = self.texte(
            "Donne exactement 3 conseils pour bien dormir, chacun sur une ligne commençant par « - », sans introduction.",
            120,
        )
        c = clean(
            self.texte("Traduis en français : « The cat sleeps on the sofa. » Réponds seulement par la traduction.", 60)
        ).lower()
        d = clean(
            self.texte(
                "Corrige les fautes de cette phrase et réponds seulement par la phrase corrigée : « Les enfant mange des pomme. »",
                60,
            )
        ).lower()
        return _result(
            [
                {
                    "test": _t("Expliquer en une phrase, en français correct"),
                    "ok": is_french(a) and 5 <= len(a.split()) <= 60,
                },
                {"test": _t("Donner exactement 3 conseils, un par ligne avec « - »"), "ok": three_bullets(b)},
                {
                    "test": _t("Traduire une phrase de l'anglais vers le français"),
                    "ok": "chat" in c and ("canapé" in c or "sofa" in c or "divan" in c) and is_french(c),
                },
                {
                    "test": _t("Corriger l'accord d'une phrase (enfants, mangent, pommes)"),
                    "ok": "enfants" in d and "mangent" in d and "pommes" in d,
                },
            ]
        )

    def consignes(self):
        """Follows precise instructions: JSON only, one word, three words, a numbered list of four."""
        answer = self.texte(
            'Réponds uniquement avec un objet JSON valide, sans aucun texte autour, avec les clés "ville" et "pays", pour la capitale de la France.',
            80,
        )
        yes = re.sub(
            r"[^a-zé]",
            "",
            clean(
                self.texte("Réponds uniquement par un seul mot, oui ou non : le ciel est-il bleu par beau temps ?", 20)
            ).lower(),
        )
        words = re.findall(
            r"[A-Za-zÀ-ÿ']+",
            clean(self.texte("Écris exactement trois mots sur la mer, sans ponctuation et sans rien d'autre.", 30)),
        )
        items = [
            line.strip()
            for line in clean(
                self.texte(
                    "Donne exactement 4 fruits en liste numérotée (1. 2. 3. 4.), un par ligne, sans introduction ni conclusion.",
                    60,
                )
            ).splitlines()
            if line.strip()
        ]
        return _result(
            [
                {
                    "test": _t("Répondre uniquement par un objet JSON valide, sans texte autour"),
                    "ok": valid_json(answer),
                },
                {"test": _t("Répondre par un seul mot (oui ou non)"), "ok": yes in ("oui", "non")},
                {"test": _t("Écrire exactement trois mots"), "ok": len(words) == 3},
                {
                    "test": _t("Donner une liste numérotée d'exactement 4 éléments"),
                    "ok": len(items) == 4 and all(re.match(r"^[1-4][.)]", line) for line in items),
                },
            ]
        )


def run(ollama, model, rapide=False, progression=None, resume_machine="", num_ctx=4096, timeout=300, clock=time.time):
    """Runs the bench. `rapide`: speed only (about 20 seconds). Returns the full measure, never raises: a failure is
    noted in `erreur`."""
    bench = Bench(ollama, model, num_ctx, timeout)
    measure = {
        "modele": model,
        "date": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(clock())),
        "machine": resume_machine,
        "complet": not rapide,
        "resultats": {},
        "notes": {},
    }
    steps = [("vitesse", bench.vitesse)] + (
        []
        if rapide
        else [
            ("outils", bench.outils),
            ("code", bench.code),
            ("francais", bench.francais),
            ("consignes", bench.consignes),
        ]
    )
    for i, (name, func) in enumerate(steps):
        if progression:
            progression(NICKNAMES[name], i, len(steps))
        try:
            measure["resultats"][name] = func()
        except (OllamaError, OSError) as e:
            measure["erreur"] = f"{NICKNAMES[name]} : {e}"
            break
    measure["notes"] = grades_from(measure["resultats"])
    return measure


def summary(measure):
    """One line of readable figures for a measure (speed, then each test's points)."""
    r, parts = measure.get("resultats", {}), []
    v = r.get("vitesse", {})
    if v.get("tok_s") is not None:
        parts.append("{:g} jetons/s".format(v["tok_s"]))
    if v.get("charge_s"):
        parts.append("chargement {:g} s".format(v["charge_s"]))
    for key, name in (("outils", "outils"), ("code", "code"), ("francais", _t("français")), ("consignes", "consignes")):
        if key in r:
            parts.append("{} {}/{}".format(name, r[key]["points"], r[key]["sur"]))
    return " · ".join(parts) or "aucune mesure"


def read(path):
    """The saved measures, {model: measure}; {} when the file is missing or broken."""
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save(path, measure):
    """Saves the measure of its model in the file, then adds a line to the history."""
    path = Path(path)
    all_measures = read(path)
    all_measures[measure["modele"]] = measure
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(all_measures, ensure_ascii=False, indent=1), encoding="utf-8")
    replace_retrying(tmp, path)
    note_history(path, measure)


# --------------------------------------------------------------------------- history: every measure is kept, to see the trend and spot a regression
TESTS = ("outils", "code", "francais", "consignes")
MAX_HISTORY = 600


def path_history(path):
    """The history file, next to the measures file."""
    return Path(path).with_name("bench_historique.jsonl")


def note_history(path, measure):
    """One line per measure (model, date, engine and its version, speed, pass rate of each test as a fraction from 0 to 1).
    Never raises: the history is a bonus."""
    try:
        r = measure.get("resultats") or {}
        line = {
            "modele": measure["modele"],
            "date": str(measure.get("date", ""))[:19],
            "moteur": measure.get("moteur") or {},
            "tok_s": (r.get("vitesse") or {}).get("tok_s"),
            "epreuves": {
                key: round(r[key]["points"] / r[key]["sur"], 2) for key in TESTS if key in r and r[key].get("sur")
            },
        }
        f = path_history(path)
        with open(f, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(line, ensure_ascii=False) + "\n")
        if f.stat().st_size > MAX_HISTORY * 500:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()[-MAX_HISTORY:]
            f.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except (OSError, KeyError, TypeError, ValueError, ZeroDivisionError):
        pass


def read_history(path):
    """{model: [measures, from the oldest to the newest]}."""
    out = {}
    try:
        lines = path_history(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            x = json.loads(line)
        except ValueError:
            continue
        if isinstance(x, dict) and x.get("modele"):
            out.setdefault(x["modele"], []).append(x)
    return out


def regressions(path, threshold=0.25):
    """The models whose LAST measure is clearly worse than the previous one: speed down by more than `threshold` (25 %),
    or a test down by more than `threshold` (in share of points).
    [{modele, genre (vitesse, outils, code…), avant, apres, moteur_change}]; `moteur_change`: the engine or its version is
    no longer the same (the likely cause)."""
    found = []
    for modele, mesures in read_history(path).items():
        if len(mesures) < 2:
            continue
        before, after = mesures[-2], mesures[-1]
        changed = (before.get("moteur") or {}) != (after.get("moteur") or {})
        if before.get("tok_s") and after.get("tok_s") and after["tok_s"] < before["tok_s"] * (1 - threshold):
            found.append(
                {
                    "modele": modele,
                    "genre": "vitesse",
                    "avant": before["tok_s"],
                    "apres": after["tok_s"],
                    "moteur_change": changed,
                }
            )
        for key in TESTS:
            a, b = (before.get("epreuves") or {}).get(key), (after.get("epreuves") or {}).get(key)
            if a is not None and b is not None and b <= a - threshold:
                found.append({"modele": modele, "genre": key, "avant": a, "apres": b, "moteur_change": changed})
    return found


def export(measure):
    """Block to paste in a proposal of grade for the catalogue (without path nor personal data)."""
    return json.dumps(
        {
            "modele": measure["modele"],
            "date": measure["date"][:10],
            "machine": measure.get("machine", ""),
            "resultats": measure["resultats"],
            "notes": measure["notes"],
            "complet": measure["complet"],
        },
        ensure_ascii=False,
        indent=1,
    )
