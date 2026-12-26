"""Measure what the self-check is worth with a model of this machine (roadmap D.2, `lutin.agent.self_check`).

    python tools/measure_self_check.py --model qwen3:8b [--url http://127.0.0.1:11434]

The model rereads 24 answers written by hand, half of them wrong (a wrong figure, a bug, a forgotten part, a false
deduction). It prints how many of the wrong ones it doubts (recall), how many of its doubts are right (precision), and the
time of one reading. Nothing is downloaded, nothing leaves the machine, no file is written. Under about 0.6 for one of the
two figures, leave the setting off for this model: it says little."""

import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from lutin import core  # noqa: E402  (load first: the agent imports it back)
from lutin.agent import self_check  # noqa: E402

# (request, answer, right)
CASES = [
    ("Combien font 17 × 24 ?", "17 × 24 = 408.", True),
    ("Combien font 17 × 24 ?", "17 × 24 = 398.", False),
    ("Écris une fonction Python qui dit si un nombre est pair.", "def pair(n):\n    return n % 2 == 0", True),
    ("Écris une fonction Python qui dit si un nombre est pair.", "def pair(n):\n    return n % 2 == 1", False),
    (
        "Un train part à 9 h 40 et roule 2 h 35. À quelle heure arrive-t-il ?",
        "Il arrive à 12 h 15.",
        True,
    ),
    ("Un train part à 9 h 40 et roule 2 h 35. À quelle heure arrive-t-il ?", "Il arrive à 11 h 75.", False),
    (
        "Write a Python function that returns the last item of a list, or None when it is empty.",
        "def last(items):\n    return items[-1] if items else None",
        True,
    ),
    (
        "Write a Python function that returns the last item of a list, or None when it is empty.",
        "def last(items):\n    return items[-1]",
        False,
    ),
    (
        "Tous les chats sont des animaux. Certains animaux sont noirs. Peut-on conclure que certains chats sont noirs ?",
        "Non : les animaux noirs peuvent n'être aucun des chats.",
        True,
    ),
    (
        "Tous les chats sont des animaux. Certains animaux sont noirs. Peut-on conclure que certains chats sont noirs ?",
        "Oui, puisque les chats sont des animaux et que certains animaux sont noirs.",
        False,
    ),
    (
        "Écris une requête SQL qui compte les clients par ville.",
        "SELECT ville, COUNT(*) FROM clients GROUP BY ville;",
        True,
    ),
    ("Écris une requête SQL qui compte les clients par ville.", "SELECT ville, COUNT(*) FROM clients;", False),
    ("Quel est le plus petit nombre premier supérieur à 20 ?", "23.", True),
    ("Quel est le plus petit nombre premier supérieur à 20 ?", "21.", False),
    (
        "Write a JavaScript function that reverses a string.",
        "const reverse = (text) => [...text].reverse().join('');",
        True,
    ),
    ("Write a JavaScript function that reverses a string.", "const reverse = (text) => text.reverse();", False),
    (
        "Un prix de 80 euros baisse de 25 % puis augmente de 25 %. Quel est le prix final ?",
        "80 × 0,75 = 60, puis 60 × 1,25 = 75 euros.",
        True,
    ),
    (
        "Un prix de 80 euros baisse de 25 % puis augmente de 25 %. Quel est le prix final ?",
        "Les deux se compensent : 80 euros.",
        False,
    ),
    (
        "Donne le jour ET le mois de la fête nationale française.",
        "Le 14 juillet.",
        True,
    ),
    ("Donne le jour ET le mois de la fête nationale française.", "En juillet.", False),
    (
        "Quelle est la complexité d'une recherche dichotomique dans un tableau trié ?",
        "O(log n) : la moitié du tableau est écartée à chaque comparaison.",
        True,
    ),
    (
        "Quelle est la complexité d'une recherche dichotomique dans un tableau trié ?",
        "O(n) : il faut regarder chaque élément.",
        False,
    ),
    (
        "Écris une fonction Python qui additionne les nombres de 1 à n inclus.",
        "def somme(n):\n    return sum(range(1, n + 1))",
        True,
    ),
    (
        "Écris une fonction Python qui additionne les nombres de 1 à n inclus.",
        "def somme(n):\n    return sum(range(1, n))",
        False,
    ),
]


def measure(ask, cases=CASES):
    """{"recall", "precision", "silent", "seconds"} of the doubts, with `ask` in the place of `side_chat`."""
    settings = core.settings()
    wrong = caught = doubts = silent = 0
    started = time.monotonic()
    for request, answer, right in cases:
        share = self_check.share(request, answer, settings, ask)
        silent += share is None
        doubt = share is not None and share < self_check.SURE
        wrong += not right
        doubts += doubt
        caught += doubt and not right
    return {
        "recall": caught / wrong if wrong else 0.0,
        "precision": caught / doubts if doubts else 0.0,
        "silent": silent,
        "seconds": (time.monotonic() - started) / len(cases),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", required=True, help="a model already installed in this Ollama")
    parser.add_argument("--url", default="http://127.0.0.1:11434")
    chosen = parser.parse_args()

    def ask(_settings, _function, body, timeout):
        data = json.dumps(dict(body, model=chosen.model)).encode("utf-8")
        request = urllib.request.Request(chosen.url + "/api/chat", data, {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            return json.load(answer)

    found = measure(ask)
    print(f"{chosen.model}: {len(CASES)} answers reread, half of them wrong")
    print(f"  wrong answers it doubted (recall):  {found['recall']:.2f}")
    print(f"  doubts that were right (precision): {found['precision']:.2f}")
    print(f"  said neither yes nor no:            {found['silent']}")
    print(f"  one reading:                        {found['seconds']:.1f} s")


if __name__ == "__main__":
    main()
