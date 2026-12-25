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

**Lutin est un assistant IA qui tourne sur ton propre ordinateur.** Pas de compte, pas d'abonnement, pas de télémétrie : tes conversations, tes
fichiers et tes modèles restent chez toi, et un mode hors ligne strict le garantit. Lutin regarde ta carte graphique, ta mémoire et tes disques,
**choisit les modèles qui tiennent**, les installe avec le moteur qui les fait tourner, puis travaille avec toi dans le navigateur ou le terminal :
il lit, cherche et modifie les fichiers d'un dossier que tu choisis, **toujours avec ton accord**. En français et en anglais, de l'interface à la
ligne de commande.

<p align="center">
  <img src="assets/capture-app-chat.fr.png" alt="Le Chat de Lutin : une conversation où il a lu un fichier, corrigé une faute et propose d'annuler" width="94%">
</p>

> **La version 2.2 est la version stable actuelle ; la 3.0 est en préparation** (versions candidates sur le canal `rc`, pas encore publiées). Cette
> page montre la 3.0 : voir [Nouveautés de la 3.0](#nouveautés-de-la-30). Tes données ne sont migrées que si tu es d'accord, avec une sauvegarde,
> et peuvent revenir en arrière ([ROLLBACK](docs/ROLLBACK.fr.md)). Testé sous Windows et Linux en CI ; macOS et les cartes AMD et Intel ne sont
> pas encore vérifiés : [ce qui est vérifié et ce qui ne l'est pas](docs/DECISIONS.fr.md#connu-mais-pas-vérifié) et [la matrice de compatibilité](docs/v2/COMPATIBILITY.md).

**Démarrage rapide**, en trois étapes :

1. **Installer.** Windows (PowerShell) : `irm https://raw.githubusercontent.com/Slater-proj/lutin/main/installateur/install.ps1 | iex` ·
   Linux / macOS : `curl -fsSL https://raw.githubusercontent.com/Slater-proj/lutin/main/installateur/install.sh | bash` · Docker : [plus bas](#installation).
2. **Lancer `lutin`** et appuyer sur Entrée. Il ouvre http://127.0.0.1:8777/ dans ton navigateur et regarde ta machine : **Prépare Lutin pour moi** dit ce qu'il va installer et combien ça pèse, puis fait tout après un seul oui.
3. **Lui parler.** Choisis un dossier de travail, demande quelque chose ; chaque modification de fichier ou commande attend ton accord.

## Pourquoi Lutin

<!-- WHY-LUTIN : tableau des différences. Chaque ligne doit rester vraie et liée à ce que PROGRESS.md marque comme fait. -->

| | |
|---|---|
| **Il choisit pour toi** | Pour chaque rôle (polyvalent, rapide, créatif, code, images), le meilleur modèle qui tient dans ta mémoire, avec une phrase pour dire pourquoi. Un banc d'essai intégré mesure la vitesse, les outils, le code et le respect des consignes **sur ta machine**, au lieu de deviner. |
| **Ton moteur, ton choix** | Ollama, llama.cpp, LM Studio, ExLlamaV3, Colibri ou tout serveur compatible OpenAI : Lutin les installe, les démarre, les met à jour et les compare, et ne propose que ceux qui peuvent tourner ici. |
| **Tu gardes la main** | Chaque modification de fichier et chaque commande attend ton accord, avec les différences sous les yeux. Les dix derniers tours s'annulent, avec instantanés, journal des actions, règles pour ce qui peut tourner sans demander, sauvegarde en un clic. |
| **Une mémoire que tu lis et corriges** | Chaque note a son auteur, sa source et son historique ; un bilan trouve doublons et contradictions sans modèle ; export et import. Ce que Lutin apprend attend ta validation. |
| **Chez toi, vraiment** | Trois niveaux d'accès (cette machine seulement, ton réseau local avec un code d'appairage, derrière ton proxy), mode hors ligne strict, aucune télémétrie, aucun compte. |
| **Tous tes ordinateurs, un seul assistant** | Appaire tes PC : utilise depuis ton portable les modèles de celui qui a la grosse carte graphique, reprends une conversation qu'il tient, réveille-le et éteins-le. Rien n'est accordé à distance : chaque droit est demandé, puis accepté sur la machine concernée. |
| **Il travaille pendant ton absence** | Tâches planifiées (règles cron comprises), longues missions menées seul, objectifs jamais déclarés atteints sans preuve, reprise après un plantage, et le résultat envoyé sur Gotify, ntfy, Telegram ou un webhook. |
| **Extensible, sans risque** | Connecteurs MCP, extensions (Telegram, mail, ComfyUI…) et skills tierces sont coupés tant que tu ne les actives pas, ne joignent que les sites qu'ils déclarent, et sont examinés avant que quoi que ce soit soit copié. |
| **Ton contexte, gardé** | Reprends ton historique ChatGPT ou Claude, un projet Claude Code (`CLAUDE.md`, `.claude/`) ou les données d'un autre assistant, une catégorie à la fois, sans rien écraser ; garde tes prompts sous `/nom`. |
| **Discret quand tu le veux** | Une conversation temporaire jamais enregistrée, et une conversation partagée en un seul fichier HTML autonome : aucun script, rien chargé de l'extérieur. |
| **Facile à installer** | Une commande sous Windows, une sous Linux, ou une image Docker (Lutin seul ; la page installe le moteur). Peu de dépendances Python, figées et vérifiées par empreinte ; relancer l'installation ne casse rien de ce qui marche. |

## Nouveautés de la 3.0

- **De plus gros modèles sur une machine modeste.** Avant tout téléchargement, Lutin montre où un modèle se placerait (carte graphique, mémoire
  vive, SSD), quelle précision prendre, la longueur de conversation qui reste et la vitesse à attendre ; il démarre llama.cpp avec les réglages
  de ce plan. Une mesure sur ta machine corrige ensuite les estimations.
- **Des modèles en ligne, seulement si tu en veux.** Anthropic, OpenAI, OpenRouter, Gemini ou Mistral avec ta propre clé. Rien ne part tout seul :
  chaque projet dit ce qu'il laisse sortir, une carte montre le texte exact avant l'envoi tant que tu n'as pas autorisé le projet, les secrets reconnus
  sont masqués, les adresses e-mail, téléphones et numéros de compte sont remplacés puis remis dans la réponse (pas les noms), le budget du mois est une limite, et le **Journal** garde ce qui est parti.
- **Chaque changement gardé, comparé ou annulé**, fichier par fichier, les deux versions côte à côte.
- **Une nouvelle interface** : conversations, carte, projets, mémoire, agents, automatisations, modèles, machines, extensions et journal ont chacun
  leur place ; une seule file pour ce qui t'attend ; des panneaux à ta largeur ; en clair et en sombre ; pensée aussi pour le téléphone, où elle
  s'installe comme une application.
- **Clés et jetons chiffrés** dans un seul coffre, avec la protection de ton système ou un mot de passe principal.
- **Expérimental, désactivé par défaut** : une équipe de 1 à 4 agents, chacun dans sa copie du projet, dont tu modifies le plan et relis le travail ;
  Aider, Claude Code (avec une clé d'API) ou Codex peuvent en faire partie. Aucune mesure ne dit encore qu'une équipe fait mieux qu'un seul agent.

Le détail, avec ce qui a été essayé et ce qui ne l'a pas été : [FEATURES](docs/FEATURES.fr.md) et la [feuille de route](docs/v3/ROADMAP_V3.md) (en anglais).

## Nouveautés de la 2.2

La liste détaillée est dans le [CHANGELOG](CHANGELOG.md) (en anglais) ; le plan derrière elle dans [docs/v2/PLAN_2_2.md](docs/v2/PLAN_2_2.md).

- **La carte d'un projet** (éteinte tant que tu ne l'allumes pas, Carte) : quand la machine ne fait rien, Lutin résume
  les sujets et les conversations d'un projet, dessinés en constellation ; le modèle la consulte, relit la source exacte avant d'affirmer
  un fait et garde les décisions prises. Un modèle local n'a plus besoin qu'on lui répète tout le projet.
- **Ctrl+K** mène à n'importe quel écran, réglage, conversation, projet ou modèle ; les sources d'une réponse s'ouvrent à côté d'elle ;
  une barre en haut suit chaque téléchargement et chaque installation, quoi qui les ait lancés.
- **Depuis un script** : des images dans le point d'accès compatible OpenAI, un mode par lots (`lutin batch`), des permissions par
  projet, et [une page d'exemples que les tests exécutent](docs/SCRIPTING.fr.md).
- **Une revue de chaque bouton** : rien de ce qui est tapé ne se perd, les actions destructrices demandent une fois de plus, un appareil
  sans le droit voit pourquoi, et chaque écran a été regardé en large et en étroit, clair et sombre.

## Nouveautés de la 2.0

Tout est écrit, avec ses tests, dans [docs/v2/PROGRESS.md](docs/v2/PROGRESS.md) (en anglais) ; ce qui n'est pas fait y est aussi.

- **Une mémoire que tu peux lire et corriger** : un seul magasin durable, chaque note avec son auteur, sa source et son historique ; un centre
  de la mémoire (chercher, modifier, revenir à une version, oublier, supprimer pour de bon), un bilan qui trouve doublons et contradictions sans
  modèle, l'export et l'import de la mémoire d'un projet, et une recherche dans les anciens messages. Ce que Lutin apprend (notes, skills)
  attend ta validation. Les projets portent leurs consignes, leur modèle et leur mémoire.
- **Un travail qui dure** : les dix derniers tours d'une conversation peuvent être annulés, une étape facultative « plan d'abord » montre le
  plan avant le travail, missions et tâches planifiées partagent un modèle de tâche avec budgets et reprise après un plantage, les tâches
  planifiées acceptent des règles cron, les recettes sont des tâches enregistrées avec paramètres et vérifications, et `lutin run "tâche"` en
  lance une depuis le terminal.
- **Une exécution plus sûre** : une seule décision pour chaque commande, un environnement minimal pour ce que Lutin démarre, des limites de
  mémoire et de processus, les commandes longues suivies en arrière-plan (sortie, annulation), des copies éphémères d'un projet fusionnées
  fichier par fichier, des instantanés, et un espace Docker facultatif. Les skills tierces attendent en quarantaine ; ce qui vient de
  l'extérieur est examiné à la recherche de consignes cachées.
- **Diagnostic** : rejeu d'une conversation enregistrée, mesures locales, une vue des tâches suivies et des espaces de travail, et un export
  des traces facultatif (désactivé par défaut, vers ton propre collecteur). Rien ne quitte ta machine sans que tu l'actives.
- **Objectifs et pouls** : un objectif durable est jugé à chaque cycle et n'est jamais déclaré atteint sans preuve (il peut aussi lancer tes
  commandes de vérification) ; il reste en lecture seule tant que tu ne le rends pas autonome, et ne démarre que depuis la page. Les pouls sont
  des vérifications périodiques en lecture seule dans une conversation inactive, désactivées par défaut ; ce qui demande ton attention
  s'affiche dans la conversation (et sur Telegram si cette extension est active).
- **Plus de maîtrise sur les modèles et les fichiers** : un modèle différent par fonction (résumés, recherche, vision, mémoire…), une
  grammaire d'outils expérimentale pour llama.cpp (désactivée par défaut), un banc de capacités, et une fenêtre de suppression qui propose
  de mettre à la corbeille les fichiers créés par une conversation (seulement ceux qui n'ont pas changé, chacun coché par toi). Les tâches
  suivies sont rattachées de nouveau après un plantage, mais fermer Lutin proprement les arrête toutes.
- **Un centre de l'API et un point d'accès compatible OpenAI** : Machines > API réunit l'adresse, le niveau d'accès et les jetons. Le point
  d'accès est désactivé par défaut, a ses propres jetons et n'est qu'une porte simple vers les modèles, sans outils, mémoire, fichiers ni réflexion.
- **Un appareil jumelé ne fait que lire** tant que son propriétaire ne lui a pas donné le droit d'écrire.

Passer à la 2.0 : [MIGRATION](docs/v2/MIGRATION_AND_ROLLBACK.md) (ce qui change dans tes données, comment revenir en arrière ; en anglais) et le
[CHANGELOG](CHANGELOG.md) (ce qui change pour toi).

## Un aperçu de l'interface

<p align="center">
  <img src="assets/capture-app-models.fr.png" alt="Les modèles recommandés : Qwen 4 avec les précisions au choix, la place qu'il prend sur la carte graphique, en mémoire et sur le disque, et la vitesse à attendre" width="94%">
</p>

**Modèles** : ceux qui conviennent à cette machine et, pour chacun, où il se place et à quelle vitesse il devrait répondre, avant tout
téléchargement ; tout le catalogue, les modèles installés, les mesures, les moteurs et les fournisseurs en ligne.

<p align="center">
  <img src="assets/capture-app-map.fr.png" alt="La carte d'un projet : le projet au centre, ses sujets, ses conversations autour et ses décisions" width="94%">
</p>

**Carte** (éteinte tant que tu ne l'allumes pas) : les sujets, les conversations et les décisions d'un projet. Un clic ouvre un élément, un clic droit montre ce que tu peux en faire.

<p align="center">
  <img src="assets/capture-app-compare.fr.png" alt="Un fichier modifié, avant à gauche et maintenant à droite, les lettres changées marquées, avec les boutons Garder et Annuler ce fichier" width="94%">
</p>

**Changements** : ce que chaque demande a fait à tes fichiers, côte à côte ; garde un fichier ou remets-le comme avant, puis passe au suivant.

## Plusieurs ordinateurs, un seul assistant

Lutin sur ton portable peut utiliser le moteur du fixe qui a la carte graphique. Sur le fixe, **Machines › Prêter cette machine**
donne un code à usage unique ; sur le portable, **Machines** s'appaire avec. Ensuite :

- le Chat propose les modèles de chaque machine qui répond, sous son nom ; si elle s'éteint, cette machine répond à sa place, sans perdre un mot ;
- une conversation tenue par le fixe se poursuit depuis le portable, ses fichiers, ses outils et ses accords restant sur le fixe ;
- le fixe se réveille (Wake-on-LAN), se met à jour ou s'éteint depuis le portable, **seulement si son propriétaire l'a autorisé sur le fixe
  lui-même**.

Comment ça marche et ce qui passe sur le réseau : [docs/CLUSTER_ARCHITECTURE.fr.md](docs/CLUSTER_ARCHITECTURE.fr.md).

## Installation

Rien à installer avant sous Windows (l'installateur apporte Python si besoin) ; sous Linux et macOS il faut Python 3.12 ou plus. Aucun droit
administrateur.

**Windows** : `lutin-setup-*.exe` depuis la [dernière version](https://github.com/Slater-proj/lutin/releases/latest), ou dans PowerShell :
```powershell
irm https://raw.githubusercontent.com/Slater-proj/lutin/main/installateur/install.ps1 | iex
```

**Linux / macOS**
```bash
curl -fsSL https://raw.githubusercontent.com/Slater-proj/lutin/main/installateur/install.sh | bash
```

**Docker** (serveur, NAS) : une seule image avec Lutin seul ; la page installe le moteur choisi dans `/engines` — [docs/DOCKER.fr.md](docs/DOCKER.fr.md)
```bash
docker run -d --name lutin -p 127.0.0.1:8777:8777 -v lutin-data:/data -v lutin-models:/models -v lutin-engines:/engines -v "$PWD/workspace":/workspace ghcr.io/slater-proj/lutin:latest
```

L'installateur met la dernière version dans un environnement à part, ajoute la commande `lutin`, puis lance l'**installation guidée** : langue,
examen de ta machine, qui peut utiliser Lutin, où vont les dossiers et les modèles, les modèles recommandés, et le moteur si besoin. Le relancer
ne risque rien : à jour, il ne change rien ; sinon il met à jour sans toucher à tes réglages, tes conversations ni tes modèles.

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
