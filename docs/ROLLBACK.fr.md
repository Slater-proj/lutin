[English](ROLLBACK.md) · **Français**

# Mettre à jour sans risque, et revenir en arrière

## Ce que Lutin fait pour toi

- **Avant toute mise à jour** (`lutin update`, ou le bouton de la page) Lutin sauvegarde tes données (réglages, conversations, projets et leur mémoire, journal des actions) dans un `.zip` et garde les **trois dernières**. Si cette sauvegarde échoue (disque plein…), tu en es prévenu et la mise à jour continue.
- **Si la mise à jour échoue** (pas de réseau, erreur de pip), ta version actuelle reste en place : Lutin ne laisse rien d'installé à moitié.
- **Tes conversations sont dans une base** (`donnees/lutin.db`, SQLite, depuis la 1.0). `lutin export --conversations [dossier]` les réécrit en fichiers JSON de la 0.x (en lecture seule, même pendant que Lutin tourne) : une version antérieure les lit dans son dossier `donnees/conversations/`. Une base devenue illisible n'est jamais remplacée sans rien dire : elle est déplacée dans `donnees/archives/base-illisible-<date>/`, Lutin le dit au démarrage, dans `lutin doctor` et dans Machines › État et santé, et repart d'une base vide ; remets une sauvegarde avec `lutin restore`. Garde `donnees/` sur un disque de la machine : sur un partage réseau, SQLite ne verrouille pas sûrement la base, et Lutin t'en avertit.
- **Un fichier de données abîmé ou modifié à la main** (coupé par une panne de courant, un JSON qui n'est plus un objet…) n'arrête pas Lutin : il reprend les valeurs par défaut pour ce fichier au lieu de planter. Restaure une sauvegarde pour retrouver tes réglages.

## Où sont les sauvegardes automatiques

| Système | Dossier |
|---|---|
| Windows | `%LOCALAPPDATA%\Lutin\cache\avant-mise-a-jour\` |
| Linux | `~/.cache/lutin/avant-mise-a-jour/` |
| macOS | `~/Library/Caches/Lutin/avant-mise-a-jour/` |

Le nom du fichier dit de quelle version il vient : `lutin-0.22.0-20261107-101500.zip`.

## Revenir à une version précédente

1. Arrête Lutin (ferme son serveur, ou `Ctrl+C` dans sa fenêtre).
2. Réinstalle la version publiée voulue :

   ```
   lutin update --rollback-to 0.22.0
   ```

   Cela réinstalle cette publication depuis GitHub (seul un numéro `X.Y.Z` simple est accepté), après avoir de nouveau sauvegardé tes données. Cela marche pour une installation faite par le script d'installation (source GitHub) ; pour un `pip install` manuel d'un fichier, installe toi-même la roue voulue avec `python -m pip install <fichier>.whl`.
3. Si la version précédente ne comprend plus tes données (rare : les fichiers ne font que gagner des champs), remets tes données :

   ```
   lutin restore <sauvegarde>.zip
   ```

   Lutin garde d'abord l'état actuel dans une archive « avant-restauration ».
4. Relance Lutin.

> Un `lutin update` normal ne **revient jamais** en arrière : il n'installe qu'une publication strictement plus récente.

### De la 3.0 à la 2.2

La 2.2 ouvre les données de la 3.0 : la base n'a fait que gagner des colonnes et des tables (les créations, leurs versions et les recherches), qu'elle ignore : elles sont de nouveau là quand tu reviens à la 3.0. Deux choses **avant** de revenir :

- **Si tu as mis tes clés dans le coffre chiffré** (Réglages › Sécurité), lance d'abord `lutin secrets undo` : la 2.2 ne sait pas lire ce coffre. Sans cela rien n'est perdu, mais tu retapes les clés.
- La 3.0 demande Python 3.12 ou plus récent ; la 2.2 tourne aussi dessus, il n'y a donc rien à réinstaller.

Puis `lutin update --rollback-to 2.2.0`, comme ci-dessus. Une archive faite par la 3.0 contient aussi la mémoire des projets, donc la 2.2 la refuse : pour y remettre des données, prends-en une faite avant la mise à jour.

## Docker

Les images sont publiées avec une étiquette de version. Pour revenir en arrière, nomme l'étiquette dans ton fichier compose et recrée le conteneur :

```
image: ghcr.io/slater-proj/lutin:0.22.0
docker compose up -d
```

Tes données vivent dans le volume `lutin-data` (et les modèles dans `lutin-models`) : elles survivent au changement d'image, comme la CI le vérifie en détruisant et recréant le conteneur. Ne lance **pas** `docker compose down -v` : `-v` supprime les volumes.

## Ce que ça ne couvre pas

- Les modèles et les moteurs (Ollama, llama.cpp) se mettent à jour et se rétablissent avec leurs propres outils ; Lutin n'y touche pas quand il revient en arrière.
- Les clés et les fichiers faits par Lutin ne sont pas non plus dans une sauvegarde : ils restent dans le dossier de données.
- Depuis la 3.0, une sauvegarde contient les tâches planifiées, les missions, les objectifs, les battements et les recettes. Ils reviennent **en pause** : rien ne démarre tout seul. Ce qui est encore sur cette machine reste comme il est. Un Lutin plus ancien refuse une telle archive en entier : pour revenir à la 2.x, prends la sauvegarde faite avant la mise à jour.
- Les jetons d'appairage des machines (onglet Machines) ne sont **pas** dans les sauvegardes : ce sont des secrets. Après une restauration sur un autre ordinateur, appaire de nouveau les machines.
- La commande de retour arrière a été testée avec un installateur simulé, pas avec une vraie publication sur une vraie installation. Essaie-la une fois de ton côté avant d'en avoir besoin.
