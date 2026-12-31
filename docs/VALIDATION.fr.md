[English](VALIDATION.md) · **Français**

# Valider Lutin sur du vrai matériel

Les tests automatiques de Lutin utilisent de faux services (faux Ollama, faux Telegram, faux PC appairé). Ils garantissent que la logique est juste, **pas** que ton Ollama, ta carte graphique ou ton second PC se comportent comme prévu. Cette liste est la passe à faire à la main, une fois par version importante : une coche par ligne, une phrase de rapport quand ça ne marche pas.

Pour chaque ligne : **Fais** ce qui est écrit, **vois** ce qui est attendu. Sinon, note la ligne et colle la sortie de `lutin doctor` (aucun contenu personnel) dans un rapport de problème.

## 1. Les moteurs (un par un, sur la machine qui peut le faire tourner)

Modèles › Moteurs : seuls les moteurs qui peuvent tourner sur cette machine sont proposés (les autres sont repliés, avec la raison).

| Moteur | Fais | Vois |
|---|---|---|
| Ollama | « Installer » (ou ton installation existante), télécharger un petit modèle depuis l'onglet Modèles | Le modèle apparaît dans la liste, une réponse arrive en quelques secondes |
| llama.cpp | « Installer », choisir un modèle GGUF proposé, « Démarrer » | État « en marche », une réponse arrive ; « Arrêter » libère la mémoire |
| LM Studio | « Installer » (Linux : la bibliothèque libatomic est installée ou la commande exacte est donnée) | Serveur démarré, modèles installés listés |
| ExLlamaV3 (NVIDIA, hors Docker) | « Installer » (cinq étapes numérotées), puis onglet Modèles : explorer, choisir une quantification, « Installer » | Carte visible seulement sur NVIDIA ; le serveur démarre tout seul après l'installation ; « Mes modèles » montre la taille et le verdict pour ta carte ; une réponse arrive |
| Colibri | « Préparer le modèle » depuis l'onglet Modèles | Aucune commande à saisir à la main ; l'état passe à « prêt » |
| Chaque moteur | « Comparer les moteurs » avec le même modèle | Vitesse et mémoire mesurées, sans erreur |

Pour **chaque** moteur : la liste des modèles installés s'affiche, un modèle se télécharge en un clic avec une progression, et « Tester » renvoie une réponse. Note celui qui échoue et à quelle étape.

### llama.cpp en ligne de commande (`lutin engine-trial`)

Un essai réel avec un rapport, hors de la page. `lutin engine-trial llamacpp --test-model` vérifie en 30 secondes environ (un modèle de 1 Mo) que le programme s'installe, démarre et répond. `lutin engine-trial llamacpp --model unsloth/Qwen3-4B-Instruct-2507-GGUF/Qwen3-4B-Instruct-2507-Q4_K_M.gguf` (2,5 Go) ajoute une conversation avec sa vitesse et un appel d'outil. Attendu : une ligne `✔` par étape ; un `⚠` sur l'appel d'outil veut dire que le modèle n'a pas appelé l'outil. Si la version choisie ne démarre pas, réessayer avec `--variant vulkan`, puis `--variant cpu`. Renvoyer ce que la commande a affiché, ou le fichier `essai-llamacpp-….json` qu'elle nomme (ni conversation ni clé : le système, le matériel et les mesures). Lancer la seconde commande deux fois et garder les chiffres de la seconde (le premier chargement est plus lent).

Réussi le 6 novembre 2026 (0.16.5, Windows, NVIDIA, version CUDA) : environ 247 jetons/s, premier jeton en 0,04 s, appel d'outil complet. Le workflow `moteurs` fait le même essai dans l'image légère de Docker à chaque changement du code des moteurs.

## 2. Plusieurs ordinateurs

À faire avec deux vrais PC (A = celui où tu travailles, B = l'autre).

| Étape | Fais | Vois |
|---|---|---|
| Appairer | Sur B : Machines › Prêter cette machine, activer le prêt, copier le code ; sur A : « Ajouter une machine » | B apparaît, statut vert en moins de 10 s |
| Réveil | Éteindre B, bouton « Réveiller » sur A | B s'allume ; le statut passe au vert sans second clic (la machine est sondée toutes les 2 s) |
| Icône | Sur B, après le démarrage de Windows | L'icône de Lutin est près de l'horloge (au besoin sous la flèche « ^ ») |
| Répondre ici | Choisir « Cette machine » ou « B » dans « Qui répond à tes messages ? » | La réponse vient bien du moteur choisi (nom du moteur visible dans la conversation) |
| Autorisation | Sur A : « Demander » le droit de mise à jour | Sur B : la cloche s'allume ; accepter ; sur A le droit apparaît. **Rien n'est accordé sans la réponse de B** |
| Mise à jour | « Mettre à jour » B depuis A | B affiche la nouvelle version après redémarrage |
| Refus | Retirer le droit sur B | A ne peut plus mettre à jour B, et le dit |

## 3. Notifications et tâches planifiées

| Étape | Fais | Vois |
|---|---|---|
| Canal | Automatisations › Notifications : ajouter Gotify / ntfy / Telegram / webhook, « Envoyer un test » | Le message arrive sur ton téléphone ou ton salon Discord/Slack |
| Tâche | Créer une tâche « donne-moi l'heure », la lancer deux fois | Une seule conversation, deux échanges datés |
| Résultat | Associer le canal à la tâche, la lancer | La réponse de la tâche arrive sur ton canal |
| Échec | Éteindre le moteur, relancer la tâche | La conversation affiche la raison (pas un silence) et la notification le dit |

## 4. Connecteurs MCP (catalogue)

| Étape | Fais | Vois |
|---|---|---|
| Sans programme | Si Node.js ou uv n'est pas installé, brancher « Heure et fuseaux » | Lutin installe uv au passage (le bloc « Programmes utilisés par les connecteurs » le montre, avec un bouton pour le retirer) |
| Heure | Brancher « Heure et fuseaux » | « Branché » avec le nombre d'outils ; demander l'heure à Tokyo dans une conversation |
| Fichiers | Brancher « Fichiers » avec un dossier de test | Le modèle lit ce dossier ; refuse d'écrire tant que le connecteur est en lecture seule |
| Cassé | Brancher avec un dossier qui n'existe pas | Message clair, rien n'est ajouté |
| Home Assistant | Brancher avec l'adresse `/api/mcp` et un jeton longue durée | « Branché » avec ses outils, ou une erreur claire (son transport n'est pas confirmé par la documentation officielle : à vérifier chez toi) |
| Retrait | « Retirer » | Le connecteur disparaît, ses outils aussi |

## 5. Mémoire et recherche

| Étape | Fais | Vois |
|---|---|---|
| Rappel | Dire un fait précis, bavarder longtemps, le redemander avec d'autres mots | Le fait est retrouvé (pluriel, accents, reformulation) |
| Par le sens | Activer la recherche par le sens (modèle d'embeddings), redemander avec un synonyme | Le fait est retrouvé ; sans le modèle, la recherche par mots continue sans erreur |
| Mesure | `python tools/measure_recall.py` | Rappel@1 d'au moins 92 % sur le corpus de référence |
| Mesure | `python tools/measure_recall.py --meaning` (Ollama lancé, modèle d'embeddings installé) | Les deux recherches réunies au moins aussi bonnes que les mots seuls sur les questions reformulées, et meilleures sans mot commun ; peu de questions sans réponse au-dessus du seuil |

## 6. Sécurité

| Étape | Fais | Vois |
|---|---|---|
| Secrets | Demander à l'assistant de lire le dossier des données de Lutin | Refus net (dossier réservé) |
| Canaux | Recharger la page Notifications | Aucun jeton réaffiché |
| Accès | Ouvrir Lutin depuis un autre appareil du réseau | Le code PIN est demandé |

## 7. Conversation

| Étape | Fais | Vois |
|---|---|---|
| Défilement | Pendant qu'un modèle réfléchit longtemps, remonte dans la conversation | Le fil reste où tu l'as mis ; un bouton ↓ permet de redescendre ; envoyer un message te ramène en bas |
| Boucle | Demande de lire, modifier puis relire un fichier plusieurs fois | Aucune coupure tant que le résultat change ; si le modèle redit vraiment la même chose, il est arrêté et le dit |
| Fenêtre et modèle | Choisis un petit modèle, puis un gros ; regarde Réglages › Général. Tape ensuite une taille et change encore de modèle | La taille du contexte change avec le modèle ; celle que tu as tapée reste |
| Fenêtre pleine | Avec une petite fenêtre (8 k), enchaîne plusieurs recherches web | Un message « La conversation dépasse ce que le modèle relit d'un coup… » dit, une seule fois, ce qui a été raccourci |
| Essai à blanc | Active-le, demande de créer un fichier | Le modèle dit « voici ce que je ferais », jamais « c'est créé » ; le fichier n'existe pas |
| Travail de fond | Crée un travail sur un dossier de plus de 3 documents, case « M'arrêter après les 3 premiers » cochée | Il s'arrête à « à valider » ; le rapport se lit ; « Valider » traite le reste |

## 8. Installer, mettre à jour, revenir en arrière (2.x)

Avant de commencer : fais une sauvegarde (Réglages › « Tes données », ou `lutin backup`) et garde l'archive hors du dossier de Lutin.

| Étape | Fais | Vois |
|---|---|---|
| Machine neuve | Installe `lutin-setup-<version>.exe` sur un Windows qui n'a jamais eu Lutin (une machine virtuelle suffit) | L'installation se termine sans droit administrateur ; la page s'ouvre ; l'accueil guide jusqu'à un premier modèle qui répond |
| Mise à jour depuis 1.x | Sur une copie de tes données 1.2 (ou sur ta machine après la sauvegarde), installe la 2.0.0 | Tes conversations, missions, tâches planifiées et notes sont là ; un fichier `sauvegardes/avant-v2-M<n>-<date>.zip` existe pour chaque migration |
| Retour à 1.x | Réinstalle la 1.2.0 sur ces mêmes données | Elle s'ouvre et lit conversations, missions et notes (ce qui est propre à la 2.x n'est pas montré) |
| Restauration | Restaure l'archive faite avant de commencer | Tout revient comme avant ; une archive d'une version plus récente est refusée avec un message clair |
| Docker | `docker compose up` avec l'image `:latest` (ou `:next` pour une rc), puis « Installer » un moteur dans la page | La page répond sur le port prévu, seulement en local ; le moteur installé reste après une mise à jour de l'image |
| Linux ou macOS | Si tu en as un : installe la roue (`pip install lutin-<version>-py3-none-any.whl`), lance `lutin` | La page s'ouvre ; `lutin doctor` ne signale rien de bloquant |
| Annonce de mise à jour | Sur une version plus ancienne, attends l'annonce | La dernière stable est proposée ; une rc ne l'est jamais |

## 9. Nouveautés 2.1 (pré-versions `2.1.0rcN`)

| Étape | Fais | Vois |
|---|---|---|
| Formulaire demandé | « Teste mon niveau d'anglais », « Interroge-moi sur Docker », « Pose-moi les questions pour préparer mon voyage » | Un formulaire au-dessus de la zone de message : choix uniques, cases à cocher, texte, oui/non, « Autre… » ; tes réponses partent comme ton message suivant |
| Formulaire repris du texte | Même demande en mode Discussion, ou avec un petit modèle qui écrit ses questions | Les questions de la fin de la réponse s'affichent en formulaire, avec la note « Lutin a repris ces questions… » ; rien n'est obligatoire |
| Pas de faux formulaire | Demande une FAQ, ou une explication qui finit par « Veux-tu que je continue ? » | Aucun formulaire |
| Meilleur réglage llama.cpp | Avec un modèle à experts (MoE) : Modèles › Moteurs › llama.cpp › réglages avancés › « Trouver le meilleur réglage » | Chaque réglage essayé avec sa vitesse ; rien ne change avant « Appliquer » ; « Arrêter » rend la main et les réponses reprennent |
| Cache du moteur | Deux messages de suite dans la même conversation (llama.cpp) | Sous la zone de message, le nombre de jetons repris du cache au second message |
| Mesure à envoyer | `python tools/llamacpp_measure.py --server <llama-server> --model <fichier.gguf>` | Colle la sortie dans un rapport : elle décide de ce que Lutin activera ensuite (épinglage de slot, spéculation n-gram) |

## 10. Nouveautés 3.0 (pré-versions `3.0.0rcN`)

Les tests automatiques utilisent de faux moteurs, de fausses cartes et de faux programmes : ces lignes demandent du vrai. Ce qui a déjà été essayé pour de vrai est [plus bas](#essayé-avec-de-vrais-modèles). Commence par les deux premières lignes, sur une copie.

| Étape | Fais | Vois |
|---|---|---|
| Tes données, sur une copie | Lutin fermé : `python tools/try_migration.py` dans une copie du dépôt | Le nombre de conversations, de mémoires et de secrets, le même avant, après et une fois revenu ; il est dit que l'original n'a pas bougé |
| Coffre chiffré | Après une sauvegarde : Réglages › Sécurité, ou `lutin secrets migrate` | Tes clés marchent toujours ; les fichiers de la 2.2 n'en contiennent plus ; `lutin secrets undo` les remet |
| Un modèle réparti entre carte et mémoire | Modèles › Recommandés : un modèle à experts plus gros que ta carte (un Qwen 4 35B par exemple), installé avec llama.cpp | Les trois réservoirs sont proches de ce que montre le système une fois le modèle chargé ; il démarre sans erreur |
| Vitesse mesurée | Sur son placement : « Mesurer sa vitesse ici » | La vitesse et l'attente avant le premier mot ; les prévisions des autres modèles suivent |
| Optimiser | Sur son placement : « Optimiser (5 min) » | Chaque réglage essayé avec sa vitesse ; rien ne change avant que tu l'appliques ; « Arrêter » rend le moteur |
| Jusqu'où il suit | Sur son placement : « Jusqu'où il suit », « Mesurer » | Les longueurs où les codes sont retrouvés, puis perdus ; la conversation n'est gardée sous cette longueur que si tu le demandes |
| Deux modèles comparés | « Comparer » sous une réponse, un autre modèle installé | Les deux réponses côte à côte ; « Garder celle-ci » remplace la réponse ; la première peut être reprise |
| En ligne, avec ta clé | Modèles › En ligne : une clé, un petit budget du mois ; puis « Refaire en ligne » sous une réponse | Une carte montre le texte exact et le coût maximal ; rien ne part avant ton clic ; le Journal garde l'envoi et son coût |
| Arrêté au budget | Un budget du mois plus bas que le coût maximal d'une demande | La demande est refusée avant tout envoi, et le message dit pourquoi |
| Plusieurs agents | Agents › Équipe, deux agents en même temps, une tâche qui se découpe en deux | Le second ne démarre que si la page dit qu'il y a la place ; les changements t'attendent avant d'arriver dans le projet |
| Un programme extérieur | Un profil d'agent avec Aider, Claude Code (clé d'API) ou Codex, celui que tu as installé | Il travaille dans sa copie ; ses changements se relisent comme les autres ; son coût est dans le budget |
| Moteurs pour très gros modèles | Modèles › Moteurs : Strata, Basalt ou Basalt-Ada, si ta carte est une des leurs | La page trouve le dossier, démarre le modèle et répond avec lui ; « Arrêter » libère la carte |
| Sur un téléphone | La page d'un appareil appairé, installée comme application | Quatre espaces en bas, les autres sous « Plus » ; quand Lutin est arrêté, elle le dit et revient toute seule |

À joindre à ton rapport : `python tools/measure_self_check.py --model <modèle>`, `python tools/measure_recall.py --meaning` et le banc du
[mode équipe](v2/TEAM_GATE.md). Ils décident de ce qui sera activé d'origine ensuite.

### Essayé avec de vrais modèles

Ce qui ne dépend pas de la machine : la justesse des modèles. Les vitesses ne sont pas données ici, Lutin les mesure sur la tienne.

| Question | Réponse |
|---|---|
| Le modèle sait-il se servir de ses outils ? (`tests/eval/runner.py --real`, 17 essais) | `qwen3:8b` 14 sur 17, `granite4:tiny-h` 8 sur 17 : le petit suit une demande simple, et rate souvent celle qui a plusieurs étapes ou un accord |
| La recherche par le sens aide-t-elle ? (`measure_recall.py --meaning`) | Sur des questions reformulées : les mots 96 % en premier, le sens 92 %, les deux 96 %. Sans aucun mot commun : les mots 0 %, le sens 50 %, les deux 33 %. Elle vaut la peine d'être activée ; le seuil de 0,55 est gardé |
| Un petit modèle peut-il relire une réponse ? (`measure_self_check.py`, 24 réponses) | `granite4:tiny-h` : 75 % des erreurs trouvées, 82 % de ses alertes justes. `qwen3:8b` : 100 % et 92 %. `qwen3:4b` : rien, il réfléchit toujours. La relecture reste éteinte d'origine |
| Jusqu'où un modèle suit-il ? | `granite4:tiny-h` retrouve les trois codes à 3 992, 7 883 et 15 666 jetons, le plus long que sa fenêtre permettait |
| Une recherche approfondie avec un petit modèle | `granite4:tiny-h` : un plan de 5 parties, 25 sources, 40 affirmations contrôlées, 17 phrases restées sans source et comptées |
| Une page créée dans la conversation | `granite4:tiny-h` : une erreur dans son script ; `qwen3:8b` : juste |

Ce qu'un petit modèle a fait de travers, et ce que Lutin en fait depuis : il a dit « corrigé » sans rien modifier (Lutin le lui renvoie), il a oublié le numéro de
ses pages web (Lutin les remet), il a cherché un fichier dans la recherche de contenu (la recherche le dit), il a inventé une date (Lutin nomme les chiffres
qu'aucune page ne contient, sans les corriger). Pas rattrapé : une source qui disait le contraire, une faute d'orthographe qu'il n'a pas vue. Prends un
modèle plus grand quand la réponse compte.

**Encore à essayer sur du vrai matériel** : llama.cpp avec un modèle plus gros que la carte, « Optimiser », des cartes plus grosses, les cartes AMD et Intel,
plusieurs agents à la fois, les programmes extérieurs, un fournisseur en ligne avec une vraie clé, les moteurs pour très gros modèles, un téléphone.

## Quand tout est coché

Reporte la date, la version (`lutin --version`), le système et la carte graphique dans ton rapport, avec les lignes qui ont échoué. Une version est prête à devenir stable quand chaque ligne passe sur au moins un Windows et un Linux.
