<p align="center">
  <img src="assets/banner.fr.svg" alt="Lutin : ton assistant IA, chez toi" width="100%">
</p>

<p align="center"><a href="README.md">English</a> · <b>Français</b></p>

<p align="center">
  <a href="https://github.com/Slater-proj/lutin/actions/workflows/release.yml?query=branch%3Amain"><img alt="Tests" src="https://github.com/Slater-proj/lutin/actions/workflows/release.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/Slater-proj/lutin/releases/latest"><img alt="Dernière version" src="https://img.shields.io/github/v/release/Slater-proj/lutin?label=version&color=2fc08f"></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-2fc08f">
  <img alt="Dépendances : peu, versions figées avec empreintes" src="https://img.shields.io/badge/d%C3%A9pendances-peu%2C%20fig%C3%A9es-2fc08f">
  <a href="LICENSE"><img alt="Licence MIT" src="https://img.shields.io/badge/licence-MIT-2fc08f"></a>
</p>

**Lutin est un assistant IA qui tourne sur ton propre ordinateur, et qui s'installe tout seul.** Pas de compte, pas d'abonnement, pas de
télémétrie. Il regarde ta machine, **choisit les modèles qui tiennent**, les installe avec leur moteur, puis travaille avec toi : il discute, cherche
sur le web en citant ses pages, écrit des documents et de petites applications, modifie les fichiers d'un dossier que tu choisis, **toujours avec
ton accord**. En français et en anglais, dans le navigateur, sur le téléphone et dans le terminal.

<p align="center">
  <img src="assets/capture-app-creation.fr.png" alt="Une conversation à gauche ; à droite, la page que Lutin vient de créer : un graphique de photos par mois avec trois boutons d'année" width="94%">
</p>

<p align="center">
  <a href="#démarrer">Démarrer</a> · <a href="#ce-quil-sait-faire">Ce qu'il sait faire</a> · <a href="#sur-une-machine-modeste">Machine modeste</a> ·
  <a href="#la-sécurité-en-bref">Sécurité</a> · <a href="docs/README.fr.md">Documentation</a>
</p>

> **La version stable est la 2.2 ; cette page montre la 3.0, en préparation** (canal `rc`). Les commandes ci-dessous installent la version stable ; pour
> essayer la 3.0, prends l'installateur de sa préversion dans les [versions](https://github.com/Slater-proj/lutin/releases), quand elle y sera, ou l'image `:next`.
> Tes données ne sont migrées que si tu es d'accord, avec une sauvegarde, et peuvent revenir en arrière ([ROLLBACK](docs/ROLLBACK.fr.md)). Testé sous Windows
> et Linux ; macOS et les cartes AMD et Intel ne sont pas encore vérifiés : [ce qui l'est et ce qui ne l'est pas](docs/DECISIONS.fr.md#connu-mais-pas-vérifié).

## Démarrer

1. **Installer**, sans droit administrateur. [Le programme d'installation](https://github.com/Slater-proj/lutin/releases/latest) pour Windows, ou une commande :
   ```powershell
   irm https://raw.githubusercontent.com/Slater-proj/lutin/main/installateur/install.ps1 | iex
   ```
   Linux et macOS (Python 3.12 ou plus) :
   ```bash
   curl -fsSL https://raw.githubusercontent.com/Slater-proj/lutin/main/installateur/install.sh | bash
   ```
2. **Appuyer sur Entrée.** Ton navigateur s'ouvre. **Prépare Lutin pour moi** dit ce qui va être installé et combien ça pèse, puis fait tout après un seul oui.
3. **Lui parler.** « Crée une page qui… », « Cherche sur le web… », « Corrige ce fichier » : chaque modification et chaque commande attend ton accord.

Pour un serveur ou un NAS : [Docker](#installation).

## Ce qu'il sait faire

### Chercher à fond, et prouver

Une question devient un plan que tu peux changer ; Lutin lit les pages une à une, écrit un rapport et contrôle chaque affirmation avec le passage
qu'elle cite. Un clic sur un numéro ouvre ce passage. Les phrases sans source sont comptées, pas cachées.

<p align="center">
  <img src="assets/capture-app-research.fr.png" alt="Un rapport de recherche ouvert à côté de la conversation, chaque phrase suivie du numéro de sa source" width="94%">
</p>

### Créer à côté de la conversation

Une lettre, une page web, un schéma, un script : la création s'ouvre dans un panneau, avec toutes ses versions. Sélectionne un passage et demande
un changement de ce passage seulement. Une page tourne dans un cadre fermé, sans accès à tes données.

### Travailler sur tes fichiers, sans surprise

Les différences sont montrées avant chaque modification, et chaque changement se garde ou s'annule, fichier par fichier. Les dix derniers tours
s'annulent aussi.

<p align="center">
  <img src="assets/capture-app-compare.fr.png" alt="Un fichier modifié, avant à gauche et maintenant à droite, les lettres changées marquées, avec les boutons Garder et Annuler ce fichier" width="94%">
</p>

### Dire ce que ta machine peut porter

Avant tout téléchargement : où le modèle se place (carte graphique, mémoire, SSD), la précision à prendre, la vitesse à attendre. Une mesure chez
toi corrige ensuite l'estimation. « Automatique » choisit le modèle à chaque question.

<p align="center">
  <img src="assets/capture-app-models.fr.png" alt="Les modèles recommandés : Qwen 4 avec les précisions au choix, la place qu'il prend sur la carte graphique, en mémoire et sur le disque, et la vitesse à attendre" width="94%">
</p>

### Et aussi

<!-- WHY-LUTIN : tableau des différences. Chaque ligne doit rester vraie et liée à ce que docs/v3/ROADMAP_V3.md marque comme fait. -->

| | |
|---|---|
| **Une mémoire que tu lis et corriges** | Chaque note a son auteur, sa source et son historique. Ce que Lutin apprend attend ta validation. |
| **La carte d'un projet** | Ses sujets, ses conversations et ses décisions, dessinés ; le modèle la consulte au lieu de tout te redemander (éteinte par défaut). |
| **Il travaille pendant ton absence** | Tâches planifiées, longues missions, objectifs jamais déclarés atteints sans preuve ; le résultat sur Gotify, ntfy, Telegram ou un webhook. |
| **Tous tes ordinateurs, un seul assistant** | Le portable utilise la carte graphique du fixe, continue ses conversations et le réveille, **si tu l'as accepté sur le fixe** ([comment](docs/CLUSTER_ARCHITECTURE.fr.md)). |
| **Ton moteur, ton choix** | Ollama, llama.cpp, LM Studio, ExLlamaV3, Colibri ou tout serveur compatible OpenAI, installés, mis à jour et comparés. |
| **Des modèles en ligne, si tu en veux** | Cinq fournisseurs avec ta clé. Une carte montre le texte exact avant l'envoi, les secrets reconnus sont masqués, le budget est une limite, le Journal garde ce qui est parti. |
| **Extensible, sans risque** | Connecteurs MCP, Telegram, mail, ComfyUI, skills : coupés tant que tu ne les actives pas, et examinés avant d'être copiés. |
| **Ton historique vient avec toi** | ChatGPT, Claude, un projet Claude Code ou un autre assistant, une catégorie à la fois, sans rien écraser. |
| **Des agents en équipe** | Expérimental et éteint : 1 à 4 agents, chacun dans sa copie du projet, dont tu relis le travail. Rien ne dit encore qu'une équipe fait mieux qu'un seul. |

Tout, avec ce qui a été essayé et ce qui ne l'a pas été : [FEATURES](docs/FEATURES.fr.md) · [CHANGELOG](CHANGELOG.md) et [feuille de route](docs/v3/ROADMAP_V3.md) (en anglais).

## Sur une machine modeste

Lutin est fait pour une carte de 4 Go, ou sans carte du tout, autant que pour une grosse. Ce qu'on peut demander à chaque taille de modèle :

| Modèle | Pour quoi |
|---|---|
| `qwen3:1.7b` | les réponses courtes, tout de suite |
| `granite4:tiny-h` | le modèle de tous les jours d'une petite carte : fichiers, web, recherche approfondie |
| `qwen3:8b` | les textes et le code plus soignés, en patientant sur une petite carte |

Lutin annonce la vitesse à attendre sur ta machine avant tout téléchargement, et la mesurer prend une minute. Un petit modèle se trompe plus qu'un
grand : Lutin rattrape une partie de ses erreurs (une source oubliée, un « c'est fait » sans rien faire), pas toutes.
[Ce qui a été essayé, et ce que les petits modèles font de travers](docs/VALIDATION.fr.md#essayé-avec-de-vrais-modèles).

## Installation

| | |
|---|---|
| **Windows** | `lutin-setup-*.exe` ou la commande [plus haut](#démarrer) ; Python est apporté si besoin |
| **Linux, macOS** | la commande [plus haut](#démarrer), avec Python 3.12 ou plus |
| **Docker** | une image avec Lutin seul ; la page installe le moteur ([docs/DOCKER.fr.md](docs/DOCKER.fr.md)) |

```bash
docker run -d --name lutin -p 127.0.0.1:8777:8777 -v lutin-data:/data -v lutin-models:/models -v lutin-engines:/engines -v "$PWD/workspace":/workspace ghcr.io/slater-proj/lutin:latest
```

L'installateur met Lutin dans un environnement à part et ajoute la commande `lutin`. Quatre dépendances Python, figées et vérifiées par empreinte.
Le relancer ne risque rien : il met à jour sans toucher à tes réglages, tes conversations ni tes modèles. Sans écran, ou si tu préfères le terminal,
`lutin setup` pose les mêmes questions sur place.

## Dans le terminal

| Commande | Rôle |
|---|---|
| `lutin` | démarre Lutin et l'ouvre dans le navigateur |
| `lutin chat` | discuter dans le terminal ; `lutin chat "question"` pour une réponse directe |
| `lutin run "tâche"` | une tâche sans personne pour répondre : ce qui demande un accord est refusé et dit ; `--json` écrit les événements (NDJSON) puis une ligne `result` ; code de sortie 0 fait, 1 échec, 2 Lutin ne tourne pas, 3 quelque chose a été refusé ; `--auto-writes`, `--auto-commands` pour les permettre |
| `lutin batch "consigne" --folder … --output …` | une consigne appliquée à beaucoup de fichiers, un fichier de réponse chacun ([mode lot](docs/SCRIPTING.fr.md#4-le-mode-lot)) ; `lutin batch-status <id>` dit où il en est |
| `lutin models` | les modèles recommandés pour ta machine, installer, retirer, mettre à jour |
| `lutin bench [modèle]` | mesurer un modèle ici : vitesse, outils, code, français, consignes |
| `lutin update` | mettre Lutin à jour et chercher les mises à jour des modèles |
| `lutin offline on\|off\|status` | mode hors ligne strict |
| `lutin log` | ce que Lutin a modifié ou lancé, avec quel accord et pour qui |
| `lutin backup` · `lutin restore` | exporter ou remettre tes données en `.zip` |
| `lutin pin` · `lutin devices` · `lutin security` | l'accès depuis tes autres appareils |
| `lutin import-project <dossier>` | reprendre un projet Claude |
| `lutin migrate <dossier ou .zip>` | reprendre les données d'un autre assistant |
| `lutin language [fr\|en\|auto]` | la langue de l'application |
| `lutin doctor` | un diagnostic à coller dans un signalement (sans contenu personnel) |

Chaque commande a un nom anglais ; les anciens noms français marchent toujours. `lutin --help` les explique dans ta langue.

## Depuis un script

Quatre portes permettent à un programme d'utiliser Lutin sans sa page, chacune documentée avec des exemples que les
tests lancent : [docs/SCRIPTING.fr.md](docs/SCRIPTING.fr.md).

- **Le point d'accès OpenAI** `/v1` (désactivé par défaut) : éditeurs, carnets et bibliothèques clientes d'OpenAI
  utilisent les modèles de cette machine, texte et images, avec un jeton que tu crées et peux révoquer ; ni outil, ni
  fichier, ni mémoire.
- **L'API** `/api/v1` : tout ce que fait la page, pour un programme de cette machine qui lit le fichier de console.
- **La ligne de commande** : `lutin run "tâche" --json` pour une tâche sans personne pour répondre, et les autres
  commandes ci-dessus.
- **Le mode lot** : une consigne appliquée à beaucoup de fichiers, un fichier de réponse chacun et un `results.jsonl`
  (`lutin batch` ou `POST /api/v1/batches`).

## La sécurité en bref

| Niveau | Qui peut joindre Lutin | Protection |
|---|---|---|
| 1. Cette machine | toi, sur cet ordinateur | écoute sur `127.0.0.1` seulement ; jeton de page ; nom d'hôte et origine vérifiés |
| 2. Réseau local | les appareils que tu as appairés | un code d'appairage à 6 chiffres (10 min, 5 essais), une session par appareil, révocable |
| 3. Proxy | ce que ton proxy laisse passer | une identité n'est crue que si elle vient de l'adresse du proxy que tu as déclarée |

Aux niveaux 2 et 3, les accords automatiques sont coupés. En mode hors ligne strict, seuls cette machine et son moteur sont joints. Le détail :
[docs/SECURITY.fr.md](docs/SECURITY.fr.md) · ce qui a été revu et ce qui reste ouvert : [docs/SECURITY_AUDIT.fr.md](docs/SECURITY_AUDIT.fr.md) ·
ce que Lutin peut contacter : [docs/PRIVACY.fr.md](docs/PRIVACY.fr.md) · mettre à jour et revenir en arrière : [docs/ROLLBACK.fr.md](docs/ROLLBACK.fr.md).

## Où sont mes fichiers ?

| Quoi | Windows | Linux |
|---|---|---|
| Configuration, mémoire, conversations, journal | `%APPDATA%\Lutin` | `~/.config/lutin`, `~/.local/share/lutin` |
| Cache (peut être supprimé) | `%LOCALAPPDATA%\Lutin\cache` | `~/.cache/lutin` |
| Dossiers de travail | ceux que tu as choisis (`~/Lutin` par défaut) | idem |

`LUTIN_HOME=<dossier>` met tout dans un seul dossier (mode portable). `LUTIN_CONFIG` est posé par Lutin lui-même pour les programmes qu'il lance : pour une autre configuration, choisis son dossier avec `LUTIN_HOME`.

## Documentation

Tout, par sujet : [docs/README.fr.md](docs/README.fr.md) — ce que fait Lutin ([FEATURES](docs/FEATURES.fr.md)), les modèles
([MODELS](docs/MODELS.fr.md)), Docker ([DOCKER](docs/DOCKER.fr.md)), plusieurs ordinateurs ([CLUSTER_ARCHITECTURE](docs/CLUSTER_ARCHITECTURE.fr.md)),
les vérifications sur du vrai matériel ([VALIDATION](docs/VALIDATION.fr.md)).

## Construire et contribuer

```bash
python tests/run_tests.py                        # tous les tests, un processus par fichier (Chrome sert s'il est installé)
python -m pip install ruff && python -m ruff check src tests tools
cd frontend && npm ci --ignore-scripts && npm run check && npm test && npm run build   # la nouvelle interface, dans src/lutin/web/app/
python tools/captures.py                            # les captures de cette page, depuis un serveur de démonstration sans aucune donnée réelle
```

La construction est écrite : [l'architecture de la 2.0](docs/v2/ARCHITECTURE.md), [l'API versionnée](docs/modernization/API_V1.md),
[les décisions](docs/adr/README.md) et l'[histoire de la 1.x](docs/modernization/PLAN.md) (en anglais, comme tout le dépôt à partir de la 1.0). Chaque
fusion dans `main` publie une version (étiquette, GitHub Release, images Docker) : [docs/PUBLISHING.fr.md](docs/PUBLISHING.fr.md). Les
contributions en français ou en anglais sont bienvenues : [CONTRIBUTING.fr.md](CONTRIBUTING.fr.md).

## Licence

MIT. Lutin n'embarque aucun modèle : chaque modèle garde sa propre licence, affichée dans le catalogue.
