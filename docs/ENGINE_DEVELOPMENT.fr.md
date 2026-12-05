# Ajouter un moteur

Deux cas, du plus simple au plus complet. (English version: [ENGINE_DEVELOPMENT.md](ENGINE_DEVELOPMENT.md).)

## 1. Le serveur parle déjà l'interface OpenAI (`/v1/chat/completions`)

Aucun code. Ajoute une entrée à `tools/moteurs.source.json` (identifiant, nom, `"genre": "openai"`, adresse habituelle, description en français et en anglais, forces/limites facultatives, site), augmente `version` et `date`, puis lance `python tools/sign_engine_catalog.py` (voir [ENGINE_CATALOG.fr.md](ENGINE_CATALOG.fr.md)). Le moteur apparaît alors dans la liste « Choisir un serveur connu… » de la carte du serveur externe. Lutin ne l'installe ni ne le démarre : tu donnes son adresse, il gère ses modèles lui-même.

## 2. Lutin doit installer, démarrer ou mettre à jour le moteur lui-même

Écris une sous-classe de `OpenAIEngine` (`src/lutin/openai_engine.py`) pour un serveur de type OpenAI, ou de `Engine` (`src/lutin/engines.py`) sinon, et enregistre-la à côté des autres dans `agent.py`. Le modèle à suivre est `LlamaCppEngine` dans `llamacpp_engine/llamacpp.py`. Ce qu'elle doit fournir :

- `is_active`, `models`, `chat`, `chat_stream` : discuter, au format de messages d'Ollama (la traduction se fait aux frontières du moteur).
- `status`, `actions` (installer, désinstaller, démarrer, arrêter, mettre à jour, chacune avec `possible` et une `raison` si ce n'est pas possible), `perform` : la carte des Réglages en est construite.
- `downloadable`, `delete_model` quand Lutin peut gérer les modèles.
- Des tests avec un faux serveur (ni réseau, ni vrai programme) ; ceux de llama.cpp montrent le principe.
- Textes en français dans le code, en anglais dans `src/lutin/langues/messages.en.json` (des tests vérifient que rien ne manque).

## Grille de capacités et suite de conformité

Chaque moteur déclare une grille (`grid()` dans `src/lutin/engines.py`) : pour chaque fonction (discuter, flux, bouton Arrêter, appels d'outils, raisonnement, images, embeddings, plusieurs modèles, téléchargement, installation), **natif** (le moteur le fait lui-même), **adapté** (Lutin traduit ou complète), **non supporté** ou **non testé**, avec une note d'une ligne. La grille s'affiche sur la carte du moteur (Modèles › Moteurs › « Ce que ce moteur sait faire »).

`engines.CONTRACT` écrit ce que **chaque moteur** répond de la même façon, quelle que soit sa grille : les formats de `models`, `chat` et `chat_stream`, et les erreurs (un refus lève `urllib.error.HTTPError` dont le corps porte le message du serveur, un moteur muet `TimeoutError` dans le délai de l'appelant, un moteur injoignable `urllib.error.URLError` ; `is_active` et `models` ne lèvent jamais). `engines.REQUIRED` liste les opérations qu'un moteur écrit lui-même.

`tests/test_engine_conformance.py` joue les **mêmes vérifications sur chaque moteur** (Ollama, llama.cpp, ExLlamaV3, LM Studio, Colibri, serveur externe) contre un faux serveur : le contrat, puis chaque case « natif » ou « adapté » de la grille, qui ne peut pas promettre ce que l'adaptateur ne sait pas faire. Un nouveau moteur entre dans ce fichier dans le même changement (une garde le compare à `engines.ENGINES`). Les fonctions qu'un faux serveur seul ne peut pas vérifier (plusieurs modèles, téléchargement, installation) sont listées dans `CHECKED_ELSEWHERE` avec le test qui s'en charge.
