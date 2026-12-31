"""Measure the quality of the word search (recall.py) on a small bilingual reference corpus.

    python tools/measure_recall.py
    python tools/measure_recall.py --meaning [--model nomic-embed-text] [--url http://127.0.0.1:11434]

Each question is a REWORDING of the expected passage (plurals, accents, conjugations, close synonyms, English): this is
what makes a too literal search fail. For the word search, it prints: - recall@1: the right answer is ranked first; -
recall@3: the right answer is among the first three; - MRR: mean of 1/rank of the right answer (1 = always first). The
tests require a minimum (tests/test_recall_measure.py): a regression of the search shows up at once.

`--meaning` asks a real embedding model of an Ollama that runs (nothing is downloaded; about a minute) and compares three
searches: by words, by meaning, and the two merged as `rappeler` does. It adds questions that share no word with their
answer, and questions that have none here: what those bring back says whether `embeddings.THRESHOLD` suits this model."""

import argparse
import collections
import json
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from lutin import core  # noqa: E402,F401  (load before recall: they import each other)
from lutin import embeddings, recall  # noqa: E402

CORPUS = {
    "sauvegarde": "# Sauvegarde\nLes sauvegardes de la base de données sont faites chaque nuit à trois heures et conservées pendant trente jours sur le NAS du salon.",
    "wol": "# Réveil à distance\nLe PC de jeu se réveille avec le Wake-on-LAN : il faut activer l'option dans le BIOS puis dans les propriétés de la carte réseau.",
    "chats": "# Les chats\nMes deux chats, Moka et Praline, mangent des croquettes sans céréales et vont chez le vétérinaire en mars pour leurs vaccins.",
    "facture": "# Facture électricité\nLa facture d'électricité de novembre s'élève à 84 euros ; le contrat heures creuses démarre à vingt-deux heures.",
    "docker": "# Docker\nLe conteneur de l'assistant redémarre automatiquement grâce à la politique restart: unless-stopped du fichier compose.",
    "voyage": "# Voyage à Lisbonne\nVol aller le 12 mai depuis Lyon, hôtel près du quartier de l'Alfama, trois nuits réservées, visite du château Saint-Georges.",
    "recette": "# Recette de la ratatouille\nCouper les courgettes, aubergines et poivrons en dés, les faire revenir séparément dans l'huile d'olive puis mijoter quarante minutes.",
    "backup_en": "# Router settings\nThe router admin page is on 192.168.1.1; the Wi-Fi password was changed in January and the guest network is disabled.",
    "guitare": "# Guitare\nJe joue une Telecaster accordée en ré standard ; les cordes sont changées tous les deux mois, calibre dix.",
    "code": "# Revue de code\nLes fonctions de plus de cinquante lignes doivent être découpées ; les tests unitaires sont obligatoires avant la fusion de la branche.",
    "vpn": "# Accès distant\nLe tunnel WireGuard relie le mini-PC au téléphone ; le port 51820 en UDP est ouvert sur la box.",
    "budget": "# Budget vacances\nLe budget total des vacances d'été est fixé à deux mille euros, dont six cents pour le logement.",
}

# (reworded question, id of the expected passage)
QUESTIONS = [
    ("à quelle heure sont sauvegardées mes bases de données ?", "sauvegarde"),
    ("combien de temps garde-t-on les backups ?", "sauvegarde"),
    ("comment réveiller mon ordinateur de jeu à distance ?", "wol"),
    ("activer le wake on lan dans le bios", "wol"),
    ("quand les chats vont-ils chez le vétérinaire ?", "chats"),
    ("que mange mon chat ?", "chats"),
    ("combien coûte l'électricité en novembre ?", "facture"),
    ("à partir de quand commencent les heures creuses ?", "facture"),
    ("comment le conteneur se relance-t-il tout seul ?", "docker"),
    ("politique de redémarrage du compose", "docker"),
    ("quel jour part l'avion pour Lisbonne ?", "voyage"),
    ("où dormir à Lisbonne ?", "voyage"),
    ("comment cuire les légumes de la ratatouille ?", "recette"),
    ("combien de temps faire mijoter ?", "recette"),
    ("what is the wifi password policy of the router?", "backup_en"),
    ("address of the router admin page", "backup_en"),
    ("quand changer les cordes de ma guitare ?", "guitare"),
    ("accordage de la Telecaster", "guitare"),
    ("quelle taille maximale pour une fonction ?", "code"),
    ("les tests sont-ils obligatoires avant de fusionner ?", "code"),
    ("quel port ouvrir pour le tunnel vpn ?", "vpn"),
    ("wireguard entre le mini pc et le téléphone", "vpn"),
    ("combien d'argent prévu pour les vacances ?", "budget"),
    ("coût du logement pendant les vacances d'été", "budget"),
]


# No word in common with the expected passage: only the meaning finds it.
WITHOUT_A_WORD = [
    ("protection contre la perte de fichiers", "sauvegarde"),
    ("allumer la machine depuis une autre pièce", "wol"),
    ("santé des animaux de la maison", "chats"),
    ("prix du courant consommé le mois dernier", "facture"),
    ("relance du service après un plantage", "docker"),
    ("séjour au Portugal", "voyage"),
    ("plat provençal pour le dîner", "recette"),
    ("wireless access code for visitors", "backup_en"),
    ("instrument de musique que je pratique", "guitare"),
    ("règles de qualité des développeurs", "code"),
    ("se connecter chez soi quand on est dehors", "vpn"),
    ("somme prévue pour partir en août", "budget"),
]
# Nothing in the corpus answers these: whatever comes back is wrong.
WITHOUT_AN_ANSWER = [
    "qui a gagné la coupe du monde de rugby ?",
    "comment tailler un rosier au printemps ?",
    "quelle est la capitale de la Mongolie ?",
    "horaires de la piscine municipale",
    "how do I file a patent application?",
    "traduction du mot bonheur en japonais",
]


def indexer(corpus=None):
    """The chunks of the corpus with their word counts, the way recall.file_chunks builds them."""
    chunks = []
    for doc_id, text in (corpus or CORPUS).items():
        for m in recall.split_text(text, doc_id):
            m["tf"] = collections.Counter(recall.words(m["titre"] + " " + m["texte"]))
            m["longueur"] = sum(m["tf"].values()) or 1
            chunks.append(m)
    df = collections.Counter()
    for m in chunks:
        df.update(m["tf"].keys())
    return chunks, df, (sum(m["longueur"] for m in chunks) / len(chunks)) or 1.0


def mesurer(corpus=None, questions=None, rang_max=3):
    """{rappel_1, rappel_3, mrr, ratees: [(question, expected, found)]} for the word search alone."""
    chunks, df, average = indexer(corpus)
    questions = questions or QUESTIONS
    first = top3 = 0
    reciprocal = 0.0
    missed = []
    for question, expected in questions:
        terms = set(recall.words(question))
        ranked = recall.rank_chunks(chunks, df, average, len(chunks), terms, 10, 1) if terms else []
        sources = [c["m"]["source"] for c in ranked]
        if sources[:1] == [expected]:
            first += 1
        if expected in sources[:rang_max]:
            top3 += 1
        if expected in sources:
            reciprocal += 1.0 / (sources.index(expected) + 1)
        else:
            missed.append((question, expected, sources[:1]))
    n = len(questions)
    return {"rappel_1": first / n, "rappel_3": top3 / n, "mrr": reciprocal / n, "ratees": missed, "questions": n}


def ollama_vectors(url, model):
    """What turns texts into vectors with an Ollama that runs: the call Lutin makes, without its settings."""

    def vectors(texts):
        body = json.dumps({"model": model, "input": [text[:1500] for text in texts]}).encode()
        request = urllib.request.Request(url.rstrip("/") + "/api/embed", body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=120) as answer:
            return [embeddings._normalize(vector) for vector in json.load(answer)["embeddings"]]

    return vectors


def _scores(ranked, questions):
    """{first, top3}: the share of the questions whose passage is first, then among the first three."""
    first = sum(sources[:1] == [expected] for sources, (_question, expected) in zip(ranked, questions, strict=True))
    top3 = sum(expected in sources[:3] for sources, (_question, expected) in zip(ranked, questions, strict=True))
    return {"first": first / len(questions), "top3": top3 / len(questions)}


def measure_meaning(vectors, threshold=embeddings.THRESHOLD):
    """The searches by words, by meaning and merged, on both sets of questions, with a real model behind `vectors(texts)`.

    Returns {"rephrased", "no_word": {"words", "meaning", "merged": {"first", "top3"}}, "right": the similarities of the
    right passages, "wrong": the best one of a wrong passage for each question without an answer, "intruders": how many of
    those pass the threshold}."""
    chunks, df, average = indexer()
    passages = vectors([chunk["texte"] for chunk in chunks])

    def close(question):
        asked = vectors([question])[0]
        near = [(sum(a * b for a, b in zip(asked, one, strict=True)), index) for index, one in enumerate(passages)]
        return sorted(near, reverse=True)

    report, right = {}, []
    for name, questions in (("rephrased", QUESTIONS), ("no_word", WITHOUT_A_WORD)):
        ranked = {"words": [], "meaning": [], "merged": []}
        for question, expected in questions:
            terms = set(recall.words(question))
            by_words = recall.rank_chunks(chunks, df, average, len(chunks), terms, recall.POOL, 1)
            near = close(question)
            right += [similarity for similarity, index in near if chunks[index]["source"] == expected][:1]
            kept = [(chunks[index], similarity) for similarity, index in near if similarity >= threshold]
            ranked["words"].append([p["m"]["source"] for p in by_words])
            ranked["meaning"].append([chunk["source"] for chunk, _ in kept])
            ranked["merged"].append([p["m"]["source"] for p in recall.fused(by_words, kept, terms)])
        report[name] = {search: _scores(found, questions) for search, found in ranked.items()}
    wrong = [close(question)[0][0] for question in WITHOUT_AN_ANSWER]
    return dict(report, right=sorted(right), wrong=sorted(wrong), intruders=sum(s >= threshold for s in wrong))


def print_meaning(report):
    print("%-34s %14s %14s %14s" % ("rappel@1 / rappel@3", "mots", "sens", "les deux"))
    for name, title in (("rephrased", "questions reformulées"), ("no_word", "aucun mot commun")):
        cells = ["{first:.0%} / {top3:.0%}".format(**report[name][search]) for search in ("words", "meaning", "merged")]
        print("%-34s %14s %14s %14s" % (title, *cells))
    right, wrong = report["right"], report["wrong"]
    print(f"ressemblance des bons passages : {right[0]:.2f} à {right[-1]:.2f} (médiane {right[len(right) // 2]:.2f})")
    print(
        "questions sans réponse ici : {:.2f} à {:.2f} ; {} sur {} passent le seuil de {:.2f}".format(
            wrong[0], wrong[-1], report["intruders"], len(wrong), embeddings.THRESHOLD
        )
    )


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--meaning", action="store_true")
    parser.add_argument("--model", default=embeddings.DEFAULT_MODEL)
    parser.add_argument("--url", default="http://127.0.0.1:11434")
    asked = parser.parse_args()
    if asked.meaning:
        try:
            return print_meaning(measure_meaning(ollama_vectors(asked.url, asked.model)))
        except OSError as error:
            raise SystemExit(f"Ollama ne répond pas avec « {asked.model} » ({asked.url}) : {error}") from None
    result = mesurer()
    print(
        "{} questions : rappel@1 {:.0%} · rappel@3 {:.0%} · MRR {:.2f}".format(
            result["questions"], result["rappel_1"], result["rappel_3"], result["mrr"]
        )
    )
    for question, expected, found in result["ratees"]:
        print("  manquée : « {} » (attendu : {}, trouvé : {})".format(question, expected, found or "rien"))
    return None


if __name__ == "__main__":
    main()
