[English](MODELS.md) · **Français**

# Les modèles

## Quels modèles pour quel moteur

Chaque moteur n'accepte pas tout. Lutin **ne propose jamais** un modèle que le moteur choisi ne sait pas faire tourner : l'onglet Modèles masque les autres (avec un repli « N modèles masqués » qui dit pourquoi), l'installation d'un modèle incompatible est refusée, et les rôles (polyvalent, rapide…) sont recalculés **sur les seuls modèles compatibles** (`lutin models recommend --engine llamacpp`).

- **Ollama** : toute la bibliothèque.
- **llama.cpp géré par Lutin** : les mêmes fichiers GGUF (téléchargés depuis la bibliothèque d'Ollama, sans Ollama), sauf si une capacité dont le modèle a besoin (outils, raisonnement, images) est « non supportée » par ce moteur dans sa grille de capacités.
- **Serveur externe (LM Studio, vLLM…)** : il a ses propres modèles ; seuls ceux qu'il propose sont montrés.

Chaque ligne indique le **format** (GGUF), la **quantification** (celle du nom, sinon celle par défaut de la bibliothèque) et la **mémoire estimée** (poids + conversation de 8 192 jetons + marge). `lutin bench --engine llamacpp` mesure un modèle avec un autre moteur qu'Ollama.

## Estimer avant de charger

Avant de charger un modèle, Lutin **estime** la mémoire qu'il prendra : le fichier du modèle, plus la mémoire de la conversation (selon la fenêtre choisie et le type de cache), plus une marge. Il dit **où** ça ira (carte graphique, mémoire vive) et classe le résultat :

| Niveau | Sens |
|---|---|
| tient | tout tient sur la carte (ou, sans carte, dans la mémoire vive avec de la marge) |
| partiel | une partie sur la carte, le reste en mémoire vive : utilisable, plus lent |
| tient à peine | presque rien ne reste de libre : le PC peut ralentir |
| ne tient pas | à ne pas charger |

Un modèle qui ne tient pas, ou à peine, est signalé **avant** le chargement : dans la bannière du haut de la page, et dans la conversation (une fois par modèle et par demi-heure). Elle propose ce qui ferait tenir le modèle : une conversation plus courte, un cache plus léger (q4_0), et pour un modèle **à experts** un préréglage processeur.

- **Modèles à experts** (peu de paramètres actifs par mot), par exemple une carte de 24 Go et 32 Go de RAM : les experts restent en mémoire vive (`--n-cpu-moe` de llama.cpp, réglable dans Modèles › Moteurs › llama.cpp › Réglages avancés) et le reste tient sur la carte. Le nombre de couches est **estimé** (48 par défaut), pas lu dans le fichier : ajuste d'après la mémoire vidéo réellement prise.
- **Mode prudent** : sur une machine modeste (moins de 8 Go utilisables, ou sans carte et moins de 16 Go de RAM), la page propose une conversation de 8 192 jetons et un seul modèle chargé à la fois. Jamais appliqué sans ton accord.
- **Estimation contre mesure** : le banc des moteurs (`lutin bench-engines`) compare l'estimation à la mémoire réellement prise (`estimation.ecart_pct` dans le résultat : positif = surestimé). **Aucun écart n'est encore mesuré sur du vrai matériel** : tant que des résultats réels manquent, lis l'estimation comme un ordre de grandeur, pas une garantie.

## Comment Lutin choisit

1. Il lit ta machine : carte graphique et sa mémoire, RAM, disques.
2. Il calcule un **budget mémoire** : 85 % de la mémoire de la carte (NVIDIA, AMD), 75 % de la mémoire d'un Mac à puce Apple, sinon 60 % de la RAM (sans carte graphique : lent mais utilisable).
3. Pour chaque rôle, il garde le **modèle le mieux noté qui tient** : poids du modèle + mémoire de contexte (réduite de moitié grâce au cache compressé) + une marge. Le contexte est réduit (32 000 jetons, puis 16 000, puis 8 000) tant que ça ne tient pas.
4. Un modèle « à experts » (peu de paramètres actifs par mot) peut déborder en RAM : il est proposé avec la mention « plus lent ».
5. Seuls les modèles qui savent **appeler des outils** sont proposés : sans cela, Lutin ne peut ni lire ni modifier tes fichiers.

Le résultat est affiché par `lutin models` et à l'installation guidée. Tu peux toujours choisir autre chose dans l'onglet Modèles.

## Tirer le meilleur d'un gros modèle

- **Sa taille ne dit pas ce qu'il vaut.** Mistral Small 4 (119 milliards) obtient 0 % à Terminal-Bench 4.1 sans aucune compression, quand Qwen 4
  (35 milliards) obtient 21 %, tous deux mesurés par Artificial Analysis en décembre 2026. Pour du code, un jeu ou une page, prends d'abord un modèle récent,
  ensuite un gros. Avec 24 Go sur la carte et 32 Go de mémoire : Qwen 4 35B, ou Qwen 3.8 27B entièrement sur la carte. Avec 64 Go de mémoire, les plus gros commencent à mériter un essai.
- **Les réglages de son éditeur.** La température et les autres nombres qui choisissent les mots sont ceux de la fiche de chaque modèle, avec et sans
  réflexion (`src/lutin/model_advice.py`). La case « Créativité » reste vide tant que tu laisses faire Lutin ; un nombre que tu écris passe avant, un style aussi.
- **Ce qu'il a pensé avant** est rendu aux modèles dont l'éditeur le demande (Qwen 4, Qwen 3.8, Mistral, GLM, MiniMax), pas aux autres (Gemma, gpt-oss).
- **Où il va** : avec llama.cpp et une carte NVIDIA, ce qui sert à chaque mot est sur la carte, les experts attendent dans la mémoire, et les plus demandés
  sont copiés sur la carte. Un modèle qui tient entièrement sur la carte démarre comme avant, sans rien de tout cela.
- **Sous Windows, ferme ce qui utilise la carte.** Le pilote NVIDIA ne dit pas à un programme ce que les autres occupent ; Lutin le compte et laisse la place.
  La mémoire qu'ils prennent reste une partie du modèle qui va plus lentement.
- **La mémoire à sa vraie vitesse** : beaucoup de PC font tourner la leur moins vite que ce qui est écrit dessus, tant qu'un profil (XMP ou EXPO) n'est pas
  choisi dans le BIOS. Des mesures publiées passent de 10 à 24 mots par seconde sur un gros modèle, rien que pour cela.
- **Qwen 4 plus grand que la carte, sous Windows** : « Sûr » (au départ) ou « Rapide » dans Modèles › Moteurs › llama.cpp. Le rapide va environ un cinquième
  plus vite, et s'y trompe parfois de mot.
- **Quoi que tu demandes de faire**, une page, un script ou un changement dans un grand projet, le modèle travaille par tours : écrire, essayer, lire ce qui
  se passe, corriger. Lutin ouvre une page et appuie sur ses touches lui-même ; pour tout autre code, le modèle lance les tests ou le programme, avec ton
  accord. Il continue tout seul tant que le travail avance, avec une fenêtre plus longue quand il garde sa vitesse.
- **Une page est ouverte dans un navigateur sans fenêtre**, dans son bac à sable, qui ne joint aucune adresse sauf les bibliothèques publiques, et aucune en mode hors ligne strict.

## Sans carte graphique, ou avec une carte intégrée seulement

Une carte graphique n'est **pas obligatoire**, dans Docker comme ailleurs : sans elle, Ollama utilise le processeur et la RAM.

- Une **carte intégrée** (Intel UHD / Iris / Arc Graphics, AMD « Radeon Graphics », Radeon 780M…) est **ignorée** pour choisir les modèles : Ollama ne s'en sert pas (ou mal), et sa « mémoire » n'est qu'une part de la RAM. Un tel PC est traité comme un PC sans carte, et `lutin doctor` le dit. Une carte que tu déclares toi-même (`LUTIN_GPU`) est toujours crue.
- Le budget est alors de **60 % de la RAM** : environ 19 Go sur un PC de 32 Go. Des modèles de cette taille tiennent, mais ils tournent sur le processeur : compte quelques mots par seconde avec un modèle de 7 à 14 milliards de paramètres, plus vite avec un modèle « à experts » (peu de paramètres actifs par mot). Ce sont des ordres de grandeur, **pas des mesures** : `lutin bench` mesure ta machine.
- Dans Docker, la carte NVIDIA demande `--gpus all` (voir [DOCKER.fr.md](DOCKER.fr.md)) ; les cartes AMD et Intel demandent leur propre fichier compose et ne sont pas vérifiées. Sans carte, rien à ajouter.

## Ne pas écraser le PC

Machines › **Mémoire et limites** (avec les garde-fous) :

| Réglage | Ce qu'il fait |
|---|---|
| Profil | des valeurs toutes faites : **Discret** (la moitié des cœurs, modèle gardé 2 minutes, contexte de 8 192 jetons au plus), **Normal** (tout en automatique), **Maximum** (tous les cœurs, modèle gardé 30 minutes) |
| Cœurs du processeur utilisés | combien de cœurs le modèle peut utiliser. Moins de cœurs = réponses plus lentes, mais le reste de l'ordinateur reste réactif. Surtout utile quand le modèle tourne sur le processeur |
| Garder le modèle en mémoire | minutes avant que le modèle soit libéré après la dernière réponse. `0` = libéré tout de suite (la mémoire revient au PC, la réponse suivante démarre plus lentement) |
| Fenêtre de contexte | plus elle est grande, plus il faut de mémoire (et plus les premiers mots sont lents) |
| Garde-fous ressources | avant chaque demande, Lutin vérifie la RAM libre, la mémoire vidéo et le disque, et suspend la demande avec une explication plutôt que de planter le PC |
| Bouton « Libérer la mémoire graphique » (Machines › État et santé) | libère tous les modèles tout de suite, de la RAM aussi |

Changer les cœurs fait recharger le modèle une fois (quelques secondes).

## Les rôles

| Rôle | Pour | Coché au départ |
|---|---|---|
| Polyvalent | tout faire au quotidien | oui |
| Rapide | réponses presque immédiates | seulement s'il pèse moins de 5 Go |
| Créatif | écriture, histoires, idées | non |
| Code | programmation, scripts | non |
| Images | comprendre images, captures, documents | non |

## Modèles avancés

Certains modèles sont modifiés par la communauté pour ne plus refuser de demandes. Ils sont masqués par défaut, jamais choisis automatiquement, et s'affichent avec un avertissement quand tu coches « Non censurés seulement », dans les modèles recommandés ou dans Rechercher. Un tel modèle te demande ton accord avant chaque action tant que tu ne lui fais pas confiance. Tu en es responsable.

## Le catalogue

`src/lutin/data/modeles.json` : une donnée, pas du code. Chaque modèle a une description d'une phrase (140 caractères au plus), sa taille, ses capacités, sa licence, et des notes de 1 à 10 par rôle.

**Les notes actuelles sont éditoriales : elles n'ont pas été mesurées.** Elles servent à classer les modèles entre eux pour un même rôle, pas à comparer les rôles. Pour les corriger, ouvre une proposition « Proposer ou corriger un modèle » en expliquant ce qui la justifie. Le champ `verifie` passera à une date quand la CI hebdomadaire (`tools/check_catalog.py`) aura confirmé que le modèle existe dans le registre d'Ollama.

## Le banc d'essai : mesurer au lieu de croire

`lutin bench [modèle]` (ou Modèles › Mesures ; « Vitesse seulement » pour la version courte) mesure **ce modèle sur cette machine** :

| Mesure | Comment |
|---|---|
| Vitesse | jetons écrits par seconde sur un texte de 150 mots, durée de chargement du modèle |
| Appel d'outils | 3 demandes : ouvrir un fichier, chercher une fonction, et ne **pas** appeler d'outil pour un simple bonjour |
| Code (lecture) | 4 petits programmes dont il faut donner le résultat |
| Français | une réponse en une phrase, et exactement trois puces |
| Consignes | un objet JSON valide, sans texte autour |

Les réponses sont vérifiées automatiquement ; **aucun code écrit par le modèle n'est jamais exécuté**. Une seule passe à température 0 : c'est un **indicateur**, pas un classement scientifique. Résultats gardés dans le cache, affichés dans la liste des modèles, et exportables (`lutin bench --export`) pour proposer une correction de note au catalogue.

Notes mesurées (de 0 à 10) : *code* = 60 % code + 40 % outils ; *créatif* = 60 % français + 40 % consignes ; *polyvalent* = moyenne des quatre ; *rapide* = barème sur les jetons par seconde (plafonné à 4 si le modèle n'appelle pas les outils : inutilisable pour Lutin). Les formules sont dans `lutin/bench.py` : conteste-les.

### Les capacités, pas seulement la vitesse

`lutin bench --capabilities [--engine ollama|llamacpp|...] [--only schema,planning] [--speed] [modèle]` pose le même genre de questions fixes sur **huit capacités** et affiche une note sur 10 pour chacune, avec les tests ratés nommés : appels d'outils, **respect d'un schéma** (du JSON aux bons types, clés et valeurs, et des arguments d'outil du bon type), **planification** (remettre des étapes dans un ordre qui respecte ce qui dépend de quoi), code, **recherche** (chercher quand la réponse n'est pas connue, ne pas chercher quand elle l'est, garder le bon résultat parmi un presque pareil, ne pas inventer ce qui n'a pas été trouvé), français, consignes et **résistance aux boucles** (ne pas répéter un appel qui échoue, répondre quand le résultat est là). Elle tourne sur tout moteur configuré dans Lutin ; en mode hors ligne strict, un moteur distant n'est pas mesuré. La vitesse n'est mesurée qu'avec `--speed` et ne compte jamais dans la note d'ensemble. Les résultats sont gardés par moteur et par modèle dans le cache (`capabilities.json`) : on peut comparer un modèle à un autre, ou à lui-même sur un autre moteur. Mêmes limites que ci-dessus : une quarantaine de questions à température 0 sont un indicateur, pas un classement.

## Mises à jour

Au lancement (au plus une fois par jour, jamais bloquant), puis à la demande avec les boutons de l'onglet Modèles ou `lutin update` :

- **Chercher des mises à jour** : compare l'empreinte de chaque modèle installé avec celle du registre d'Ollama.
- **Chercher de meilleurs modèles** : télécharge le catalogue en ligne (s'il est configuré), puis compare avec ce que tu as installé pour chaque rôle. Une proposition apparaît si un modèle nettement mieux noté tient sur ta machine, ou si le tien ne tient plus.

Rien n'est téléchargé sans ton accord. « Ne plus proposer » mémorise ton refus.
