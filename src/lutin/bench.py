"""Banc d'essai : mesure CE qu'un modèle fait sur CETTE machine (vitesse, appel d'outils, code, français, consignes).

Une vingtaine de questions courtes à réponse vérifiable automatiquement, une seule fois chacune, température 0 : c'est un **indicateur**, pas un classement scientifique.
Aucun code écrit par le modèle n'est exécuté : les questions de code demandent le résultat d'un petit programme, vérifié par comparaison.
Tout reste local (Ollama sur cette machine) ; le résultat est gardé dans le cache et peut être exporté pour proposer une note au catalogue.
"""

import json
import re
import time
from pathlib import Path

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
    """Le petit programme de la question, sur une ligne (pour dire dans le détail LESQUELLES ont échoué)."""
    m = re.search(r"```python\s*(.*?)```", question, re.S)
    code = m.group(1) if m else question
    return " ; ".join(ligne.strip() for ligne in code.strip().splitlines() if ligne.strip())[:70]


def clean(texte):
    """Réponse sans bloc de réflexion (<think>…</think>) ni espaces superflus."""
    return re.sub(r"<think>.*?</think>", "", texte or "", flags=re.S | re.I).strip()


def is_french(texte):
    mots = re.findall(r"[a-zàâçéèêëîïôûùüÿœ']+", texte.lower())
    if len(mots) < 5:
        return False
    fr = sum(m in WORDS_FR for m in mots) / len(mots)
    en = sum(m in WORDS_EN for m in mots) / len(mots)
    return fr >= 0.12 and en < 0.05


def exact_reply(texte, attendu):
    """La valeur attendue figure seule (pas collée à d'autres chiffres ou lettres) dans la dernière ou dans la première ligne, et la réponse reste courte.
    Un point final ne compte pas (« Le résultat est 14. » est juste) ; « 14.5 » n'est pas « 14 ». Avant, un modèle qui concluait par une phrase se voyait compter faux une bonne réponse."""
    t = clean(texte).replace("`", "").replace('"', "").replace("'", "")
    if not t or len(t) > 400:
        return False
    lignes = [ligne for ligne in t.splitlines() if ligne.strip()]
    motif = r"(?<![\w.])" + re.escape(attendu) + r"(?!\w)(?!\.\w)"
    return any(re.search(motif, ligne, re.I) for ligne in (lignes[-1], lignes[0]))


def three_bullets(texte):
    lignes = [ligne.strip() for ligne in clean(texte).splitlines() if ligne.strip()]
    puces = [ligne for ligne in lignes if ligne.startswith(("-", "•", "*"))]
    return len(puces) == 3 and len(lignes) <= 4


def valid_json(texte):
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", clean(texte), flags=re.I).strip()
    try:
        d = json.loads(t)
    except ValueError:
        return False

    def norm(v):
        return re.sub(r"[^a-z]", "", str(v).lower().replace("é", "e"))

    return isinstance(d, dict) and norm(d.get("ville")) == "paris" and norm(d.get("pays")) == "france"


def grade_speed(tok_s):
    for seuil, note in ((8, 2), (15, 4), (30, 6), (60, 8)):
        if tok_s < seuil:
            return note
    return 10


def grades_from(r):
    """Notes de 0 à 10 par rôle d'après les résultats. Formules simples, écrites ici pour qu'on puisse les contester."""

    def part(cle):
        x = r.get(cle)
        return x["points"] / x["sur"] if x and x.get("sur") else None

    outils, code, fr, cons = part("outils"), part("code"), part("francais"), part("consignes")
    notes = {}
    if outils is not None and code is not None:
        notes["code"] = round(10 * (0.6 * code + 0.4 * outils))
    if fr is not None and cons is not None:
        notes["creatif"] = round(10 * (0.6 * fr + 0.4 * cons))
    parts = [p for p in (outils, code, fr, cons) if p is not None]
    if len(parts) == 4:
        notes["polyvalent"] = round(10 * sum(parts) / 4)
    if r.get("vitesse", {}).get("tok_s") is not None:
        n = grade_speed(r["vitesse"]["tok_s"])
        notes["rapide"] = (
            min(n, 4) if outils is not None and outils < 0.67 else n
        )  # un modèle qui n'appelle pas les outils ne sert pas à Lutin
    return notes


def _result(details):
    """Le score ET le détail question par question : « 1/3 » seul ne dit pas lesquelles ont échoué."""
    return {"points": sum(d["ok"] for d in details), "sur": len(details), "details": details}


class EngineAdapter:
    """Fait parler le banc à N'IMPORTE QUEL moteur (llama.cpp, serveur compatible OpenAI…) comme à Ollama : le banc envoie des demandes au format d'Ollama, le moteur les traduit.
    Une panne du moteur devient une `ErreurOllama`, que le banc sait noter."""

    def __init__(self, moteur):
        self.moteur = moteur

    def json(self, chemin, corps=None, delai=60, **_):
        if chemin != "/api/chat":
            raise OllamaError(_t("Le banc ne demande que /api/chat."))
        try:
            return self.moteur.chat(dict(corps, stream=False), delai)
        except (ValueError, OSError) as e:  # ErreurMoteur est une ValueError
            raise OllamaError(str(e)) from e


class Bench:
    def __init__(self, ollama, modele, num_ctx=4096, delai=300, options=None):
        self.ollama, self.modele, self.num_ctx, self.delai = ollama, modele, num_ctx, delai
        self.options = dict(options or {})  # options d'Ollama en plus (le calibrage y met num_thread)
        self.penser = True

    def demander(self, messages, outils=None, num_predict=200):
        corps = {
            "model": self.modele,
            "messages": messages,
            "stream": False,
            "options": dict({"temperature": 0, "num_predict": num_predict, "num_ctx": self.num_ctx}, **self.options),
        }
        if outils:
            corps["tools"] = outils
        if self.penser:
            corps["think"] = False
        try:
            return self.ollama.json("/api/chat", corps, self.delai)
        except OllamaError:
            if self.penser:  # certains modèles refusent le réglage « think » : on réessaie sans
                self.penser = False
                corps.pop("think", None)
                return self.ollama.json("/api/chat", corps, self.delai)
            raise

    def texte(self, question, num_predict=120):
        return (
            self.demander([{"role": "user", "content": question}], num_predict=num_predict).get("message") or {}
        ).get("content", "")

    def vitesse(self):
        r = self.demander(
            [{"role": "user", "content": "Écris un texte d'environ 150 mots sur la mer."}], num_predict=200
        )
        n, duree = r.get("eval_count") or 0, (r.get("eval_duration") or 0) / 1e9
        lu, duree_lu = r.get("prompt_eval_count") or 0, (r.get("prompt_eval_duration") or 0) / 1e9
        if n < 5 or duree <= 0:
            return {"tok_s": None, "charge_s": round((r.get("load_duration") or 0) / 1e9, 1)}
        return {
            "tok_s": round(n / duree, 1),
            "charge_s": round((r.get("load_duration") or 0) / 1e9, 1),
            "lecture_tok_s": round(lu / duree_lu) if lu >= 20 and duree_lu > 0 else None,
        }

    def outils(self):
        details = []
        for question, attendu, motif in CASES_TOOLS:
            msg = (
                self.demander([{"role": "user", "content": question}], outils=TOOLS, num_predict=100).get("message")
                or {}
            )
            appels = msg.get("tool_calls") or []
            ok = False
            if attendu is None:
                ok = not appels and bool(clean(msg.get("content")))
            elif appels:
                f = appels[0].get("function") or {}
                args = f.get("arguments")
                if isinstance(args, str):
                    try:
                        args = json.loads(args)
                    except ValueError:
                        args = {}
                ok = f.get("name") == attendu and motif in json.dumps(args or {}, ensure_ascii=False)
            noms = {
                "lire": _t("Ouvrir un fichier avec l'outil « lire »"),
                "chercher": _t("Chercher un mot avec l'outil « chercher »"),
                "lister": _t("Lister un dossier avec l'outil « lister »"),
                "executer": _t("Lancer une commande avec l'outil « executer »"),
            }
            details.append(
                {
                    "test": noms.get(attendu)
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
        details = [
            {"test": _t("Lire un programme : {}").format(code_label(q)), "ok": exact_reply(self.texte(q, 80), a)}
            for q, a in QUESTIONS_CODE
        ]
        return _result(details)

    def francais(self):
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
        t = self.texte(
            'Réponds uniquement avec un objet JSON valide, sans aucun texte autour, avec les clés "ville" et "pays", pour la capitale de la France.',
            80,
        )
        oui = re.sub(
            r"[^a-zé]",
            "",
            clean(
                self.texte("Réponds uniquement par un seul mot, oui ou non : le ciel est-il bleu par beau temps ?", 20)
            ).lower(),
        )
        mots = re.findall(
            r"[A-Za-zÀ-ÿ']+",
            clean(self.texte("Écris exactement trois mots sur la mer, sans ponctuation et sans rien d'autre.", 30)),
        )
        liste = [
            ligne.strip()
            for ligne in clean(
                self.texte(
                    "Donne exactement 4 fruits en liste numérotée (1. 2. 3. 4.), un par ligne, sans introduction ni conclusion.",
                    60,
                )
            ).splitlines()
            if ligne.strip()
        ]
        return _result(
            [
                {"test": _t("Répondre uniquement par un objet JSON valide, sans texte autour"), "ok": valid_json(t)},
                {"test": _t("Répondre par un seul mot (oui ou non)"), "ok": oui in ("oui", "non")},
                {"test": _t("Écrire exactement trois mots"), "ok": len(mots) == 3},
                {
                    "test": _t("Donner une liste numérotée d'exactement 4 éléments"),
                    "ok": len(liste) == 4 and all(re.match(r"^[1-4][.)]", ligne) for ligne in liste),
                },
            ]
        )


def run(ollama, modele, rapide=False, progression=None, resume_machine="", num_ctx=4096, delai=300, horloge=time.time):
    """Lance le banc. `rapide` : seulement la vitesse (environ 20 secondes). Renvoie la mesure complète, jamais d'exception : une panne est notée dans `erreur`."""
    banc = Bench(ollama, modele, num_ctx, delai)
    mesure = {
        "modele": modele,
        "date": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(horloge())),
        "machine": resume_machine,
        "complet": not rapide,
        "resultats": {},
        "notes": {},
    }
    etapes = [("vitesse", banc.vitesse)] + (
        []
        if rapide
        else [("outils", banc.outils), ("code", banc.code), ("francais", banc.francais), ("consignes", banc.consignes)]
    )
    for i, (nom, fonction) in enumerate(etapes):
        if progression:
            progression(NICKNAMES[nom], i, len(etapes))
        try:
            mesure["resultats"][nom] = fonction()
        except (OllamaError, OSError) as e:
            mesure["erreur"] = f"{NICKNAMES[nom]} : {e}"
            break
    mesure["notes"] = grades_from(mesure["resultats"])
    return mesure


def summary(mesure):
    r, morceaux = mesure.get("resultats", {}), []
    v = r.get("vitesse", {})
    if v.get("tok_s") is not None:
        morceaux.append("{:g} jetons/s".format(v["tok_s"]))
    if v.get("charge_s"):
        morceaux.append("chargement {:g} s".format(v["charge_s"]))
    for cle, nom in (("outils", "outils"), ("code", "code"), ("francais", _t("français")), ("consignes", "consignes")):
        if cle in r:
            morceaux.append("{} {}/{}".format(nom, r[cle]["points"], r[cle]["sur"]))
    return " · ".join(morceaux) or "aucune mesure"


def read(chemin):
    try:
        d = json.loads(Path(chemin).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save(chemin, mesure):
    chemin = Path(chemin)
    tout = read(chemin)
    tout[mesure["modele"]] = mesure
    chemin.parent.mkdir(parents=True, exist_ok=True)
    tmp = chemin.with_suffix(".tmp")
    tmp.write_text(json.dumps(tout, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(chemin)
    note_history(chemin, mesure)


# --------------------------------------------------------------------------- l'historique : chaque mesure est gardée, pour voir l'évolution et repérer une régression
TESTS = ("outils", "code", "francais", "consignes")
MAX_HISTORY = 600


def path_history(chemin):
    return Path(chemin).with_name("bench_historique.jsonl")


def note_history(chemin, mesure):
    """Une ligne par mesure (modèle, date, moteur et sa version, vitesse, réussite de chaque épreuve en fraction de 0 à 1). Ne lève jamais : l'historique est un plus."""
    try:
        r = mesure.get("resultats") or {}
        ligne = {
            "modele": mesure["modele"],
            "date": str(mesure.get("date", ""))[:19],
            "moteur": mesure.get("moteur") or {},
            "tok_s": (r.get("vitesse") or {}).get("tok_s"),
            "epreuves": {
                cle: round(r[cle]["points"] / r[cle]["sur"], 2) for cle in TESTS if cle in r and r[cle].get("sur")
            },
        }
        f = path_history(chemin)
        with open(f, "a", encoding="utf-8") as fichier:
            fichier.write(json.dumps(ligne, ensure_ascii=False) + "\n")
        if f.stat().st_size > MAX_HISTORY * 500:
            lignes = f.read_text(encoding="utf-8", errors="replace").splitlines()[-MAX_HISTORY:]
            f.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    except (OSError, KeyError, TypeError, ValueError, ZeroDivisionError):
        pass


def read_history(chemin):
    """{modèle: [mesures, de la plus ancienne à la plus récente]}."""
    sortie = {}
    try:
        lignes = path_history(chemin).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return sortie
    for ligne in lignes:
        try:
            x = json.loads(ligne)
        except ValueError:
            continue
        if isinstance(x, dict) and x.get("modele"):
            sortie.setdefault(x["modele"], []).append(x)
    return sortie


def regressions(chemin, seuil=0.25):
    """Les modèles dont la DERNIÈRE mesure est nettement moins bonne que la précédente : vitesse en baisse de plus de `seuil` (25 %) ou une épreuve en baisse de plus de `seuil` (en part des points).
    [{modele, genre (vitesse, outils, code…), avant, apres, moteur_change}] ; `moteur_change` : le moteur ou sa version n'est plus le même (la cause probable)."""
    trouvees = []
    for modele, mesures in read_history(chemin).items():
        if len(mesures) < 2:
            continue
        avant, apres = mesures[-2], mesures[-1]
        change = (avant.get("moteur") or {}) != (apres.get("moteur") or {})
        if avant.get("tok_s") and apres.get("tok_s") and apres["tok_s"] < avant["tok_s"] * (1 - seuil):
            trouvees.append(
                {
                    "modele": modele,
                    "genre": "vitesse",
                    "avant": avant["tok_s"],
                    "apres": apres["tok_s"],
                    "moteur_change": change,
                }
            )
        for cle in TESTS:
            a, b = (avant.get("epreuves") or {}).get(cle), (apres.get("epreuves") or {}).get(cle)
            if a is not None and b is not None and b <= a - seuil:
                trouvees.append({"modele": modele, "genre": cle, "avant": a, "apres": b, "moteur_change": change})
    return trouvees


def export(mesure):
    """Bloc à coller dans une proposition de note au catalogue (sans chemin ni donnée personnelle)."""
    return json.dumps(
        {
            "modele": mesure["modele"],
            "date": mesure["date"][:10],
            "machine": mesure.get("machine", ""),
            "resultats": mesure["resultats"],
            "notes": mesure["notes"],
            "complet": mesure["complet"],
        },
        ensure_ascii=False,
        indent=1,
    )
