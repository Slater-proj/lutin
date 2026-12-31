[English](REFERENCE.md) · **Français**

# Aide-mémoire

Ce qu'on cherche une fois Lutin installé : les commandes, les portes pour un script, les niveaux de sécurité, les dossiers, la construction.
Pour découvrir Lutin : [le README](../README.fr.md).

## Dans le terminal

| Commande | Rôle |
|---|---|
| `lutin` | ouvre Lutin : [la console](#la-console) ici, la page dans le navigateur |
| `lutin serve` | le serveur seul, sans console (service, script) |
| `lutin chat` | la console sans ouvrir le navigateur ; `lutin chat "question"` pour une réponse directe |
| `lutin run "tâche"` | une tâche sans personne pour répondre : ce qui demande un accord est refusé et dit ; `--json` écrit les événements (NDJSON) puis une ligne `result` ; code de sortie 0 fait, 1 échec, 2 Lutin ne tourne pas, 3 quelque chose a été refusé ; `--auto-writes`, `--auto-commands` pour les permettre |
| `lutin batch "consigne" --folder … --output …` | une consigne appliquée à beaucoup de fichiers, un fichier de réponse chacun ([mode lot](SCRIPTING.fr.md#4-le-mode-lot)) ; `lutin batch-status <id>` dit où il en est |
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

### La console

`lutin` ouvre une console dans le terminal : le serveur démarre derrière (ou celui qui tourne déjà est rejoint), et la page s'ouvre dans le
navigateur quand la machine a un écran. Sortir par deux Ctrl+C arrête le serveur que cette console a démarré, jamais un autre. Dans un service, un
script ou un tube, `lutin` démarre toujours le serveur seul, comme `lutin serve`.

| Dans la console | Ce que ça fait |
|---|---|
| écrire, puis Entrée | ton message ; Alt + Entrée (ou `\` en fin de ligne) va à la ligne, ↑ rappelle ce que tu as envoyé |
| Échap | arrête la réponse ; ce qui est écrit est gardé |
| `/nouvelle` · `/conversations` | commencer une conversation, ou en reprendre une (écrire cherche) |
| `/modele` · `/telecharger` | le modèle qui répond, ou un nouveau adapté à cette machine, avec sa progression |
| `/lieu` · `/reglages mots` | où répond cette conversation (ici ou en ligne), et tous les réglages, trouvés par des mots, expliqués, puis changés |
| `/fichiers` | les fichiers de la dernière demande : en ouvrir un, ou tout remettre comme avant |
| `/dossier` · `/joindre fichier` | où Lutin travaille (le dossier où tu es peut être ajouté), un fichier pour le prochain message |
| `/mode` · `/reflexion` | général, technique, écriture, recherche ou discussion ; laisser le modèle réfléchir d'abord |
| `/etat` · `/page` · `/aide` · `/quitter` | la machine et le moteur, la page, toutes les touches, la sortie |

Avant d'écrire un fichier ou de lancer une commande, Lutin montre tout le changement et attend : Entrée autorise, Échap refuse. Les commandes
ont aussi leur nom anglais. `NO_COLOR=1` enlève les couleurs. Quand une réponse atteint une limite, la console propose le réglage à changer et continue après ton oui ;
quand une demande partirait en ligne, elle demande d'abord, et peut montrer mot pour mot ce qui partirait. Le premier démarrage pose les quelques choix
qui comptent le plus.

**Sous Linux, sans écran.** Tout ce qui sert chaque jour est dans le terminal : installer, choisir et télécharger des modèles, discuter avec les
outils et les accords, les réglages, les fichiers faits, et les commandes ci-dessus (sauvegarde, tâches dans un script, lots, mesures, mise à jour). Ce qui se regarde reste dans la
page : agents, automatisations, carte, centre de la mémoire, créations, recherche approfondie. Une page faite par Lutin a une adresse à ouvrir dans le navigateur d'un autre appareil. `/page` donne la ligne à taper
sur ton propre ordinateur pour l'ouvrir par SSH, sans ouvrir le serveur au réseau.

## Depuis un script

Quatre portes permettent à un programme d'utiliser Lutin sans sa page, chacune documentée avec des exemples que les
tests lancent : [SCRIPTING.fr.md](SCRIPTING.fr.md).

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
| 2. Réseau local | les appareils que tu as appairés | un code d'appairage à 6 chiffres (10 min, 5 essais), une session par appareil (30 jours sans usage, un an au plus), révocable |
| 3. Proxy | ce que ton proxy laisse passer | une identité n'est crue que si elle vient de l'adresse du proxy que tu as déclarée |

Les accords automatiques sont décochés par défaut à tous les niveaux et se règlent par conversation : toute personne admise peut les cocher. En mode hors ligne strict, seuls cette machine et son moteur sont joints. Le détail :
[SECURITY.fr.md](SECURITY.fr.md) · ce qui a été revu et ce qui reste ouvert : [SECURITY_AUDIT.fr.md](SECURITY_AUDIT.fr.md) ·
ce que Lutin peut contacter : [PRIVACY.fr.md](PRIVACY.fr.md) · mettre à jour et revenir en arrière : [ROLLBACK.fr.md](ROLLBACK.fr.md).

## Où sont mes fichiers ?

| Quoi | Windows | Linux |
|---|---|---|
| Configuration, mémoire, conversations, journal | `%APPDATA%\Lutin` | `~/.config/lutin`, `~/.local/share/lutin` |
| Cache (peut être supprimé) | `%LOCALAPPDATA%\Lutin\cache` | `~/.cache/lutin` |
| Dossiers de travail | ceux que tu as choisis (`~/Lutin` par défaut) | idem |

`LUTIN_HOME=<dossier>` met tout dans un seul dossier (mode portable). `LUTIN_CONFIG` est posé par Lutin lui-même pour les programmes qu'il lance : pour une autre configuration, choisis son dossier avec `LUTIN_HOME`.

## Construire et contribuer

```bash
python tests/run_tests.py                        # tous les tests, un processus par fichier (Chrome sert s'il est installé)
python -m pip install ruff && python -m ruff check src tests tools
cd frontend && npm ci --ignore-scripts && npm run check && npm test && npm run build   # la nouvelle interface, dans src/lutin/web/app/
python tools/captures.py && python tools/film.py && python tools/console_picture.py      # les images du README, depuis un serveur de démonstration sans aucune donnée réelle
```

La construction est écrite : [l'architecture de la 2.0](v2/ARCHITECTURE.md), [l'API versionnée](modernization/API_V1.md),
[les décisions](adr/README.md) et l'[histoire de la 1.x](modernization/PLAN.md) (en anglais, comme tout le dépôt à partir de la 1.0). Chaque
fusion dans `main` publie une version (étiquette, GitHub Release, images Docker) : [PUBLISHING.fr.md](PUBLISHING.fr.md). Les
contributions en français ou en anglais sont bienvenues : [CONTRIBUTING.fr.md](../CONTRIBUTING.fr.md).
