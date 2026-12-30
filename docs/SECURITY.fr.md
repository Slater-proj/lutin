[English](SECURITY.md) · **Français**

# Sécurité

Lutin peut lire des fichiers et lancer des commandes sur ta machine, à la demande d'un modèle de langage. C'est utile, et c'est exactement ce qu'il ne faut pas laisser à n'importe qui. Cette page explique ce qui protège, niveau par niveau, et ce qui reste ta responsabilité.

## Règles valables partout

- **Ollama (port 11434) n'est jamais exposé par Lutin.** Il reste sur `127.0.0.1`. Ne le change pas.
- Chaque modification de fichier et chaque commande demandent ton **accord**, sauf si tu actives les cases « accord automatique ».
- Lutin ne lit et ne modifie que le **dossier de travail** choisi à l'installation.
- Le jeton écrit dans la page protège contre les requêtes venues d'**autres sites web** (CSRF). Le nom d'hôte (`Host`) et l'origine (`Origin`) sont vérifiés : un site malveillant ne peut pas faire parler ton navigateur à Lutin (« DNS rebinding »).
- Le contenu lu sur le web est considéré comme **non fiable** : après une lecture web, l'accord automatique est suspendu pour la suite de la demande.

## Niveau 1 : cette machine seulement (défaut)

Le serveur écoute sur `127.0.0.1`. Personne d'autre ne peut ouvrir de connexion. Aucun mot de passe.

## Niveau 2 : réseau local

- Le serveur écoute sur l'adresse du réseau local.
- **Appairage** : `lutin pin` (ou l'affichage au démarrage) donne un code à 6 chiffres valable 10 minutes, utilisable une fois. Cinq erreurs invalident le code et bloquent les essais 5 minutes. Les tentatives sont aussi limitées par adresse.
- **Appareils en lecture seule** : un appareil appairé depuis ailleurs **ne fait que lire**, sauf si tu en as décidé autrement : il suit les conversations mais ne peut ni envoyer de message, ni accepter une action, ni arrêter un tour, ni changer un réglage ; c'est le serveur qui refuse (`read_only_device`), quoi qu'affiche la page ; la page le dit sur chaque écran (une note dans le cadre, le Chat à la place de son champ d'écriture) et lit un changement refusé comme cette raison. Coche « Le prochain appareil pourra écrire » avant de faire le code (Machines > Appareils et accès), ou utilise `lutin pin --write` ; « Peut écrire » le change ensuite pour chaque appareil. Le code affiché au démarrage est en lecture seule, sauf dans un conteneur tant qu'aucun appareil n'y écrit : personne n'est « devant » un conteneur, et qui lit son journal en est le propriétaire. Un appareil en lecture seule explique lui-même comment obtenir l'écriture et ouvre la page où taper un nouveau code (`/connexion`). Le navigateur de cette machine n'est jamais en lecture seule. Les appareils appairés avant la 2.0 gardent l'écriture.
- Chaque appareil reçoit une session (cookie `HttpOnly`, `SameSite=Strict`) : elle dure **30 jours sans usage**, se prolonge tant que l'appareil sert, et **un an au plus** après l'appairage. `lutin devices` les liste, `lutin devices write <id>` et `lutin devices read <id>` donnent ou retirent l'écriture, `lutin devices revoke [id]` les coupe. Seules les **empreintes** des sessions sont stockées.
- Le nom d'hôte demandé doit être une adresse privée ou un nom local.
- **Les accords automatiques** (« Fichiers auto », « Commandes auto ») se règlent **conversation par conversation** et sont **décochés par défaut**, à tous les niveaux d'accès. Ce choix t'appartient : depuis un téléphone appairé ou derrière un reverse proxy, une personne qui a accès à Lutin peut les cocher pour une conversation. N'ouvre donc cet accès qu'à des personnes à qui tu confierais ces droits, et garde Authelia (ou le code PIN) bien protégé. Une lecture web dans la demande en cours suspend toujours l'accord automatique.
- Pare-feu : à ouvrir **uniquement** pour ton réseau privé. Sous Windows, une règle limitée au profil « Privé » et à ton sous-réseau ; ne l'ouvre jamais au profil « Public ».
- HTTP simple sur ton réseau : le PIN et la session circulent en clair sur ton Wi-Fi. Pour un réseau partagé ou peu sûr, utilise le niveau 3 avec HTTPS.

> Toute personne qui connaît un PIN valide sur ton réseau peut demander à Lutin de lire les fichiers du dossier de travail. Ne mets pas de secrets dans ce dossier.

## Niveau 3 : derrière un proxy inverse

Lutin n'est pas exposé : c'est le proxy (Authelia, Authentik, oauth2-proxy…) qui l'est, et qui authentifie.

À l'installation, tu donnes :

- l'**adresse publique** (`https://lutin.exemple.fr`), qui sert à valider `Host` et `Origin` ;
- l'**adresse du proxy de confiance**, c'est-à-dire celle que Lutin voit quand le proxy lui parle.

Lutin n'accepte l'identité (`Remote-User` par défaut) **que si la connexion vient de l'adresse du proxy déclarée**. N'importe qui peut écrire `Remote-User: admin` dans une requête : si elle ne vient pas du proxy, l'en-tête est ignoré (testé).

> **Avertissement.** Exposer à Internet un assistant capable de lire des fichiers et de lancer des commandes est risqué. Ne le fais que derrière une authentification forte (idéalement avec second facteur), un HTTPS valide, et laisse les accords automatiques décochés. Une faille dans ton proxy, ou une mauvaise configuration, ouvre ton dossier de travail.

### Ce que le proxy doit faire

1. **Authentifier** avant de transmettre.
2. **Écraser** l'en-tête d'identité (`Remote-User`) avec la valeur issue de l'authentification, jamais celle du client.
3. **Transmettre l'en-tête `Host` d'origine** (sinon `Host` et `Origin` ne correspondent plus et les écritures sont refusées).
4. Ne **pas mettre les réponses en mémoire tampon** (elles arrivent en continu) et accepter de **longues durées** (une réponse peut durer plusieurs minutes).

### Exemples (à adapter, non testés ici)

**Nginx avec Authelia** (le fragment `authelia-authrequest.conf` est celui de la documentation d'Authelia et définit `$user`) :

```nginx
server {
    listen 443 ssl;
    server_name lutin.exemple.fr;
    # certificats ...
    location / {
        include /config/nginx/authelia-authrequest.conf;
        proxy_pass http://127.0.0.1:8777;
        proxy_set_header Host $host;
        proxy_set_header Remote-User $user;      # remplace tout en-tête envoyé par le client
        proxy_http_version 1.1;
        proxy_buffering off;
        proxy_read_timeout 3600s;
    }
}
```

**Caddy** :

```caddyfile
lutin.exemple.fr {
    forward_auth authelia:9091 {
        uri /api/authz/forward-auth
        copy_headers Remote-User Remote-Groups
    }
    reverse_proxy 127.0.0.1:8777 {
        flush_interval -1
    }
}
```

**Traefik** : middleware `forwardAuth` vers Authelia avec `authResponseHeaders: [Remote-User]`, puis le service vers `http://127.0.0.1:8777`.

Dans tous les cas, déclare à Lutin l'adresse que le proxy utilise pour lui parler : `127.0.0.1` si le proxy tourne sur la même machine, l'adresse du conteneur ou de la machine du proxy sinon.

## Addons

Les addons facultatifs (Telegram, courriel, X, ComfyUI, travail de fond) sont **désactivés par défaut** et ne se gèrent que depuis cette machine (comme le niveau d'accès). Leurs règles :

- Un message venu de l'extérieur (Telegram d'une autre personne, un courriel, une mention sur X) est **une donnée, jamais un ordre** : le modèle qui y répond n'a **aucun outil** et tourne en lecture seule. Seul ton propre chat Telegram appairé peut envoyer des demandes, et même celles-ci tournent en lecture seule.
- Rien ne part sans toi par défaut : les réponses sont des **brouillons que tu valides** ; le mode automatique est plafonné (20 par jour pour le courriel et les tiers Telegram, 10 pour X) et les publications sur X demandent ton clic (25 par jour au plus).
- Un addon ne peut joindre que les sites déclarés par son manifeste livré ; un flux corrigé (même proposé par le modèle après lecture d'une page de documentation) est validé contre cette liste et appliqué seulement après ton acceptation de la différence.
- Les identifiants (jetons, mots de passe, clés) sont rangés dans un fichier à part, jamais renvoyés à la page, masqués dans les messages d'erreur et jamais écrits dans le journal. Utilise des mots de passe d'application, pas celui de ton compte.
- Le mode hors ligne strict les bloque tous (seul ComfyUI sur cette machine reste joignable).

## Mode hors ligne strict

`lutin offline on` (ou la case « Hors ligne » de l'interface, ou `LUTIN_HORS_LIGNE=1`) : **plus aucune connexion vers Internet**.

- Autorisés : cette machine, **Ollama** (l'adresse `OLLAMA_URL`), et les extensions que tu as déclarées (`LUTIN_OUTIL_URL`, `COMFY_URL`).
- Bloqués : recherche et lecture web (les outils ne sont même plus proposés au modèle), catalogue en ligne, mises à jour de modèles et de Lutin, téléchargement de modèles (Ollama les télécharge lui-même : l'action est refusée).
- Un seul endroit du code décide (`lutin/offline.py`) et un test surveille les **connexions réelles** (`tests/test_offline.py`) : aucune vers autre chose que cette machine.
- Il se **coupe** seulement depuis cette machine (pas à distance, même avec une session valide).
- Limites honnêtes : Lutin ne contrôle pas Ollama lui-même ni le reste de ton système. Pour une garantie totale, coupe aussi le réseau du conteneur ou de la machine.

## Dossiers de travail

Lutin ne lit et ne modifie que **le dossier de travail** de la conversation. Plusieurs dossiers sont possibles ; un seul est actif à la fois (si une réponse travaille dans un dossier, on ne peut pas en changer avant sa fin, ni en lancer une dans un autre).

- Un dossier doit exister, ne pas être la racine d'un disque, ni **contenir ou être dans les dossiers de Lutin** (configuration, données, mémoire, cache).
- Les outils de fichiers restent dedans : `..`, un chemin absolu, un lien ou une jonction Windows qui en sort sont refusés, de même qu'un
  nom de périphérique ou de flux Windows (`CON`, `nul.txt`, `fichier.txt:flux`) et un fichier spécial (périphérique, tube nommé, socket) ;
  les recherches ne suivent pas un lien de dossier. Un fichier que les outils de Lutin suppriment (annuler un tour qui l'avait créé,
  fusionner une suppression depuis un espace éphémère) va dans la **corbeille** de Lutin (`trash/` dans le dossier de données, 1 Go et
  30 jours au plus, les plus anciens d'abord), d'où il peut être remis ; un fichier n'est jamais remis par-dessus un autre, ni à travers
  un lien. Les listes de fichiers de la page (Projets › Fichiers, « Cette conversation ») suivent les mêmes règles : un appareil qui écrit peut
  y modifier, renommer et mettre à la corbeille, un appareil en lecture seule non ; `.git`, les règles d'accord et le contenu d'un fichier
  de clés n'y sont jamais accessibles. Une **commande** tourne avec tes propres droits et **sans bac à sable du système** : une fois acceptée, elle peut
  atteindre ce que tu peux atteindre. Elle est tenue en mémoire et en processus : chacun de ses processus reste sous « Limite de mémoire
  d'une commande » (aucune par défaut) et elle fait tourner au plus « Nombre de processus d'une commande » processus à la fois (512 par
  défaut), sous-processus compris ; au-delà d'une limite elle est arrêtée avec tout son arbre (Windows : un objet job ; Linux :
  `setrlimit` dans le processus enfant ; pas encore sur macOS). Lis-la avant de l'accepter ; les commandes qui détruisent ou prennent la main sur une machine sont toujours
  demandées, quels que soient les accords automatiques, et cette réponse n'est jamais retenue.
- **Ajouter ou retirer** un dossier ne se fait que depuis cette machine : au niveau « machine seulement », ou avec `lutin workspaces`. Un appareil appairé (niveau réseau) ou une identité de proxy peut **choisir** un dossier déjà déclaré, jamais en ajouter : sinon un accès à distance pourrait déclarer `/` ou `C:\`.

## Ce que seule cette machine peut changer

Les dossiers de travail, la reprise des données d'un autre assistant ou d'un projet Claude, la restauration d'une sauvegarde, les **tâches planifiées** et le niveau d'accès lui-même se gèrent **depuis cette machine seulement** : au niveau « machine seulement », ou, au niveau réseau local, depuis le navigateur **de cette machine** (adresse de boucle locale, sans en-tête de proxy). Un appareil appairé et une identité de proxy peuvent **utiliser** Lutin mais jamais changer cela : sinon un accès à distance pourrait ouvrir la machine plus largement, planifier du travail ou déclarer `/` comme dossier de travail. L'onglet **Accès** est le même partout mais ne propose ces changements que là où ils sont permis.

## Journal des actions

Chaque fichier modifié, chaque commande lancée, chaque module installé est inscrit dans `journal-actions.jsonl` : **quand, quel outil, sur quelle cible, dans quel dossier, avec quel accord (manuel, automatique, aucun pour une lecture simple), pour qui** (console, local, nom donné par le proxy, appareil) et l'issue (ok, refusé, erreur, arrêté), avec l'**identifiant d'action**
que portent les événements de l'appel et sa clé d'idempotence. La même écriture envoyée deux fois dans une réponse, le fichier encore tel
que la première l'a laissé, n'est faite qu'une fois (l'issue dit « déjà fait » et nomme la première action) ; une commande n'est jamais
sautée ainsi. Jamais le contenu des fichiers ni la sortie des commandes. Visible avec `lutin log` ou dans le **Journal**. Il tourne à 5 Mo.

## Secrets

Tous les secrets que Lutin garde (projets, connecteurs, addons, moteurs, recherche web, notifications, machines appairées, GitHub) sont dans **un seul coffre chiffré**, `sealed_secrets.json` : AES-256-GCM, avec une clé tenue par Windows pour ton compte, par le trousseau de macOS, par celui de ta session Linux, ou par un mot de passe que tu choisis. Là où rien de cela n'existe (un serveur, un conteneur), la clé est dans un fichier à côté du coffre, et la page le dit : mets-y un mot de passe. Une installation qui vient de la 2.2 garde ses fichiers tels quels jusqu'à ce que tu les chiffres dans Réglages > Sécurité ou avec `lutin secrets migrate` ; `lutin secrets undo` revient en arrière. Un programme qui tourne sous ton compte en même temps que Lutin peut toujours atteindre les secrets.

Une clé, un jeton ou un mot de passe se range dans Réglages > Sécurité > Coffre à secrets (ou les réglages de l'addon), jamais là où le modèle ou un journal écrit :

- la **mémoire**, les **skills** et les **recettes** refusent un texte qui en contient un (la forme d'une clé de fournisseur, une clé privée, un JSON Web Token, un mot de passe dans une adresse ou une chaîne de connexion, un en-tête `Authorization`, une valeur donnée à un nom comme `password` ou `api_key`) ; elles peuvent **nommer** un secret, jamais le contenir ;
- les **traces**, `lutin.log`, le **journal des actions** et l'**observatoire** gardent la ligne avec `[secret removed: <genre>]` à la place du secret ;
- une **commande**, une tâche suivie, un **serveur MCP** et la vérification d'une page démarrent avec un environnement minimal : jamais les variables de Lutin ni un jeton ou une clé exportés sur la machine ; un serveur MCP ne reçoit que les variables que ses propres réglages nomment. Arrêter l'un d'eux arrête ses propres processus, jamais un autre.

La détection se fait par la forme : un secret inventé sans forme connue, écrit en toutes lettres dans une phrase, peut passer. Un fichier du projet (un `.env` que tu as demandé) reste ton affaire et n'est pas refusé.

## Injection de consignes

Ce que le modèle lit de l'extérieur (une page web, un résultat MCP, une skill, la mémoire, les rappels automatiques) est une **donnée, jamais un ordre**. Un détecteur déterministe, en français et en anglais, cherche les ordres qui tentent de remplacer les consignes (« ignore the previous instructions », « oublie tes consignes », « tu es désormais »), les demandes d'envoyer des clés, des fichiers ou la conversation à une adresse ou de révéler le prompt système, les balises de modèle de conversation et les caractères invisibles. Ce qu'il trouve n'est pas retiré mais signalé : le modèle lit un avertissement avant le contenu (ne pas obéir, le signaler à la personne), une ligne « Injection possible » apparaît dans la conversation, et l'**accord automatique est suspendu** pour la suite de la demande, comme il l'est toujours après une lecture web ou MCP. Une mission sans surveillance refuse l'action à la place. Le détecteur connaît des phrases, pas des intentions : une nouvelle tournure peut passer, c'est pourquoi le contenu web et MCP suspend l'accord automatique quoi qu'il trouve.

## Skills tierces

Une skill installée depuis GitHub (Extensions > Skills) est analysée avant toute copie (licence, taille, téléchargements envoyés à un shell, consignes cachées, lecture de secrets) et rien de ce qu'elle contient n'est jamais lancé. La copie est ensuite scellée avec l'**empreinte** de ses fichiers et le **rapport** de son analyse, et elle attend **en quarantaine** : le modèle ne la voit pas dans sa liste et ne la lit pas tant que tu ne l'as pas validée sur la page, après avoir lu le rapport. Une skill dont les fichiers changent après son analyse (à la main ou par une commande) repasse en quarantaine et ne peut plus être validée : mets-la à jour depuis son dépôt pour qu'elle soit analysée à nouveau. Le modèle n'écrit jamais dans le dossier d'une skill installée, même avec ton accord ; le curateur ne regarde que tes propres `skills/`. Une skill installée avant cette version reste utilisable comme validée.

## Changer de niveau

`lutin setup --level local|reseau|proxy` (avec `--url` et `--proxy-ip` pour le niveau 3). Repasser à un niveau plus fermé est toujours possible ; pour en ouvrir un plus large, lance la commande sur la machine elle-même.

## Docker

Dans le conteneur, « cette machine seulement » n'existe pas (le port est publié par Docker) : le niveau est `reseau` (code PIN) ou `proxy`. Dans le conteneur, Ollama n'écoute que sur `127.0.0.1` du conteneur et son port n'est jamais publié. Voir [DOCKER.fr.md](DOCKER.fr.md).

## Signaler une faille

Voir [../SECURITY.md](../SECURITY.md).

## Ce que l'assistant ne change jamais

Quoi que tu approuves, les outils de fichiers n'écrivent jamais le code de Lutin en cours d'exécution, son fichier de configuration, son dossier de données ni les règles d'accord d'un projet (`.lutin/approvals.json`) : ils changent par le développement normal, ou par toi dans Réglages. Une mémoire, une skill ou une proposition apprise ne les vise jamais non plus. Une mission ou une tâche planifiée n'a jamais plus de droits que ceux qu'elle a reçus : une action que personne ne peut approuver est refusée tout de suite et dite, jamais laissée en attente ni approuvée toute seule, et une tâche planifiée, une réponse Telegram ou e-mail ne fait que simuler ce qu'elle écrirait ou lancerait.
