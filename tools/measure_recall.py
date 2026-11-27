"""Measure the quality of the word search (recall.py) on a small bilingual reference corpus.

    python tools/measure_recall.py

Each question is a REWORDING of the expected passage (plurals, accents, conjugations, close synonyms, English): this is
what makes a too literal search fail. For the word search, it prints: - recall@1: the right answer is ranked first; -
recall@3: the right answer is among the first three; - MRR: mean of 1/rank of the right answer (1 = always first). The
tests require a minimum (tests/test_recall_measure.py): a regression of the search shows up at once."""

import collections
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from lutin import core  # noqa: E402,F401  (load before recall: they import each other)
from lutin import recall  # noqa: E402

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


if __name__ == "__main__":
    result = mesurer()
    print(
        "{} questions : rappel@1 {:.0%} · rappel@3 {:.0%} · MRR {:.2f}".format(
            result["questions"], result["rappel_1"], result["rappel_3"], result["mrr"]
        )
    )
    for question, expected, found in result["ratees"]:
        print("  manquée : « {} » (attendu : {}, trouvé : {})".format(question, expected, found or "rien"))
