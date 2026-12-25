[English](FEATURES.md) · **Français**

# Fonctions du quotidien

Ce que Lutin fait en plus de discuter. Tout se passe sur ta machine, sauf si tu en décides autrement ; ce qui sort (une recherche web, un téléchargement, un modèle en ligne) est dit dans sa partie.

## Tout trouver : Ctrl+K

**Ctrl+K** (ou **⌘K** sur Mac, ou le bouton 🔎 en haut) ouvre une recherche sur tout : onglets, **conversations** (par titre), **modèles installés** (pour changer), groupes de réglages et actions courantes (nouvelle conversation, libérer la mémoire vidéo, fiche de suivi, tester mon PC, vérifier que tout marche…). Elle trouve aussi **ce que Lutin sait faire** avec les mots que tu connais d'un autre outil : « incognito », « température », « prompt système », « téléphone », « API OpenAI ». Tape quelques lettres (accents et majuscules inutiles), **↑ ↓** pour choisir, **Entrée** pour y aller, **Échap** pour fermer. Le lien `/#palette` l'ouvre directement.

Une **conversation vide** propose des départs (expliquer un projet, corriger du code, rédiger, créer une page, résumer un document, faire une recherche) : un clic remplit la zone de message, **rien n'est envoyé** tant que tu n'as pas appuyé sur Entrée. Dans une conversation, un appel d'outil se lit comme une phrase (« Lit README.md », « Lance … ») ; survole-le pour voir l'appel exact.

## Tester mon PC

Modèles › **Mesures** (ou `/speed`, aussi `/pc`, dans la conversation). Lutin mesure la vitesse du modèle actif sur cette machine (environ 20 secondes), puis explique simplement ce que ça veut dire : combien de mots par seconde, combien de temps prend une réponse de 300 mots, si le modèle tient sur la carte graphique, et quoi changer si c'est lent (un modèle plus léger déjà installé ou conseillé pour ta machine, une fenêtre de contexte plus petite, le profil de charge « Discret »). Rien n'est modifié à ta place.

## Essai à blanc

Coche **Essai à blanc** sous la zone de message (ou `/essai on`). Lutin travaille normalement mais **n'écrit rien et ne lance rien** : chaque fichier qu'il écrirait et chaque commande qu'il lancerait est montré (avec la différence pour les fichiers) au lieu de demander un accord, et le modèle sait qu'il s'agit d'une simulation. La lecture et la recherche fonctionnent pour de vrai, donc la proposition s'appuie sur tes vrais fichiers. Sert à voir ce que Lutin compte faire avant de le laisser faire : tu décoches, tu redemandes, cette fois pour de bon.

**Essai à blanc ou plan d'abord ?** L'essai à blanc montre **quoi** : le texte exact des fichiers et les commandes, puis s'arrête ; rien n'est fait. Le plan d'abord montre **comment** : une liste d'étapes que tu approuves, modifies ou refuses, puis Lutin les exécute pour de vrai, avec les accords habituels.

## Notes de l'assistant

**Mémoire** : ce que Lutin a décidé de retenir, à lire, corriger ou supprimer. Une note fausse ou dépassée ne demande plus de modifier le fichier à la main (ce qui reste possible sous « Modifier le fichier à la main »).

## Centre de la mémoire, bilan et recherche

**Mémoire** (dans la colonne de gauche) est un centre : dire **pour qui** est une note (toi, dans tous les projets, ou le projet ouvert seulement) et la passer de l'un à l'autre, chercher par mots, modifier une note sur place, voir son **historique** (qui a écrit chaque version et d'où), revenir à une version, **oublier** une note (elle se remet) ou la **supprimer pour de bon** après une confirmation qui dit que c'est irréversible. Le **bilan** cherche, sans modèle, doublons, contradictions, références cassées et notes sans provenance, montre un plan et une différence à blanc, et ne l'applique qu'au second clic ; un retour arrière est gardé. **Exporter** écrit la mémoire d'un projet (ou la tienne) en un fichier avec une empreinte ; **importer** commence à blanc et montre les conflits. La **recherche de messages** retrouve un ancien message par mots, date, projet ou type, tel qu'il a été enregistré. À chaque requête, Lutin lit un petit **noyau** de la mémoire (une part de la fenêtre) et trouve le reste avec l'outil de rappel.

## Annuler un tour, plan d'abord, et ce qui survit à un plantage

**Comparer deux modèles (3.0).** Sous la dernière réponse, **Comparer** fait répondre un autre modèle de cette machine à la même demande, à côté de la première réponse : les deux textes, le temps et la vitesse. L'autre modèle ne lit que la conversation, sans outils ni mémoire. Rien ne change tant que tu ne gardes pas sa réponse, et tu peux reprendre la première tant que la comparaison est ouverte.

**Voir ce qui a changé (3.0).** Sous la réponse, la carte des changements nomme chaque fichier. **Comparer** l'ouvre avec ce qu'il était à côté de ce qu'il est, la partie changée de chaque ligne marquée ; **Garder** le marque comme vu et ouvre le suivant, **Annuler ce fichier** le remet comme avant. Avec un seul fichier, ses différences se lisent dans la carte. La marque « gardé » est pour toi, dans ce navigateur : un fichier gardé peut encore être annulé.

**Des panneaux à ta largeur (3.0).** Le bord de la liste des conversations, de la liste des projets, de la fiche de la carte et des panneaux latéraux se glisse à la souris, ou se déplace avec les flèches une fois qu'il a le focus ; un double-clic (ou Début) rend la largeur habituelle. Lutin retient ces largeurs de son côté, pour chaque appareil.

Les dix derniers tours d'une conversation peuvent être annulés (réglage `undo_turns`) : la carte des changements a un sélecteur de requête ; un fichier modifié depuis est laissé tel quel sauf si tu forces ; les commandes lancées sont nommées **non annulées**. L'option **plan d'abord** (dans les réglages ou par conversation ; désactivée par défaut) fait lire et proposer un plan sur une carte avant de toucher à quoi que ce soit : tu l'approuves, le modifies ou le refuses. Une **garde contre le surplace** (`loop_guard` : strict, normal, souple) arrête un modèle qui se répète. Missions, tâches planifiées et jobs partagent un modèle de tâche avec des budgets (heures, tours, erreurs de suite) ; après un plantage, un appel commencé est montré « interrompu » et n'est jamais relancé tout seul. Les **recettes** sont des tâches enregistrées avec paramètres typés et vérifications ; une tâche planifiée accepte des règles cron ou un intervalle (jamais moins de 5 minutes) et dit une fois ce qu'elle a manqué pendant que Lutin était éteint. Depuis le terminal : `lutin run "tâche"`.

## Commandes longues, copies de travail, instantanés et Docker

Une commande longue peut être **suivie** : elle tourne en arrière-plan après la même approbation que toute commande, et Réglages > Diagnostic montre son état et la fin de sa sortie, avec un bouton d'arrêt. Un projet peut être travaillé dans une **copie éphémère** (un worktree git, ou une simple copie) : tu vois ce qui a été ajouté, changé et supprimé, et la fusion écrit les fichiers que tu choisis, jamais un fichier que l'original a changé entre-temps. Un **instantané** d'un dossier de travail se compare et se restaure en entier ou en partie (ce qui est remplacé va d'abord à la corbeille) ; l'un et l'autre sont dans Réglages > Sécurité. La **corbeille** (1 Go et 30 jours par défaut) et les **instantanés** (1 Go chacun, 20 par dossier, 5 Go au total) ont des bornes que tu règles dans Réglages > Sécurité, avec une page chacun (les maxima sont 100 Go, 50 Go et 500 Go). Un **espace Docker** facultatif lance les commandes d'un dossier dans un conteneur sans réseau, sans privilège et à mémoire et processus bornés ; il faut Docker, et un vrai démon Docker n'est testé que sur la CI Linux. Chaque commande reçoit une limite de processus et (si tu en fixes une) de mémoire. Si Lutin lui-même plante, une commande suivie est rattachée de nouveau au démarrage suivant seulement quand c'est vérifiablement le même processus (sinon elle est marquée perdue et son journal est gardé) ; un arrêt propre de Lutin arrête toujours toutes les commandes suivies, donc rien ne reste en marche sur ta machine. Pas fait : le code de sortie et les limites d'une commande rattachée ; macOS ne rattache rien.

## Carte de projet et décisions (2.2)

Un projet peut garder une **carte** : des résumés de ses conversations, regroupés par sujet, que le modèle ouvre avec
l'outil `carte` au lieu de tout relire, puis qu'il suit jusqu'aux sources dont il a besoin (`lire_source`). Elle est
**désactivée par défaut**, projet par projet : **Carte** (ou Projets › un projet › **Carte**), puis *Carte : Active*. Les
résumés s'écrivent quand Lutin est au repos (deux minutes sans réponse, un à la fois, jamais pendant une réponse et
sans jamais décharger un modèle), par le modèle auxiliaire si tu en as réglé un, sinon par le modèle de discussion déjà
chargé ; *Lancer maintenant* démarre tout de suite. La carte s'affiche en **constellation** (le projet au centre, ses
sujets autour, ses conversations au bord ; glisser, molette ou `+` `−` pour zoomer, `0` pour la carte entière) ou en
**liste** ; chaque résumé dit s'il est à jour, ouvre sa conversation et peut être réécrit. Les décisions du projet y sont
aussi et, quand tu le demandes, les **fichiers** que ses conversations ont modifiés, chacun relié à toutes celles qui l'ont
modifié (3.0). *En pause* garde la carte et
arrête le travail ; *Désactivée* la garde et ne propose plus l'outil.

**Mémoire › Documents et recherche › Chercher dans les fichiers du projet** ajoute les fichiers texte du dossier du projet à ce
que le modèle peut trouver (lecture seule ; fichiers de clés, secrets et gros fichiers exclus).

La section **Décisions** d'un projet liste ce qui a été décidé dans ses conversations, avec la conversation d'où cela
vient. Une nouvelle décision est tirée quand Lutin est au repos et attend sous **Mémoire › À valider**
que tu l'acceptes (l'écran de conversation dit combien attendent) ; une décision qui en remplace une autre ne prend sa place que si tu le dis.

**Réglages › Général › Affichage** choisit le thème et les **animations** (comme le système, complètes, réduites ou aucune) ;
**Ctrl+K** mène partout.

**Premier lancement.** **Prépare Lutin pour moi** montre ce qui sera fait sur cette machine et combien ça pèse : le moteur, le modèle
qui lui convient, les réglages. Un seul oui, et tout s'enchaîne, même page fermée ; un arrêt ou une panne garde ce qui est déjà fait.
**Je choisis moi-même** mène au guide pas à pas. Dans un terminal, le premier `lutin` pose une seule question : continuer dans le
navigateur, ou tout régler là (`lutin setup` plus tard ; une machine sans écran passe directement au terminal). Quand deux modèles tiennent, tu prends le plus capable, le plus léger, ou les deux :
Lutin choisit alors le bon à chaque question. C'est l'entrée **Automatique** du menu des modèles, sous le champ. Un modèle que tu
choisis toi-même, dans ce menu ou pour un projet, n'est jamais remplacé.

**Ce que fait la carte depuis la 3.0.** Les décisions en cours sont dessinées à côté de la conversation d'où elles viennent.
Un **clic** ouvre un élément : le texte que le modèle en lit et d'où il vient, ses **liens** en toutes lettres (fait partie
de, décidée dans, remplace…), ses infos, et pour une décision son historique. Un **clic droit** (un appui long, `Maj+F10`,
ou le bouton `…`) ouvre son **menu** : ouvrir, centrer, ne montrer que ses liens, copier le texte, récrire le résumé ;
renommer ou supprimer une conversation ; modifier une décision, la révoquer ou la rétablir. Le champ et les boutons
au-dessus de la carte y cherchent et choisissent ce qu'elle montre, les décisions passées aussi ; la liste trie les mêmes
éléments par nom, type, liens ou date. Une conversation supprimée emporte ses résumés tout de suite, même si la carte est
désactivée.

## Une page par projet (3.0)

**Projets** montre tes projets à gauche et en ouvre un à droite, avec ses parties : aperçu, consignes, décisions,
skills et connecteurs, permissions, Git, dossier. Regarder un projet ne change pas celui dans lequel Lutin travaille :
c'est **Utiliser ce projet** qui le fait.

Dans **Projets › un projet › Skills et connecteurs**, tu choisis ce que ce projet utilise, parmi les skills de son
dossier et les connecteurs de cette machine. Tout est utilisé sauf ce que tu mets de côté, y compris ce que tu ajouteras
plus tard. Une skill mise de côté n'est plus montrée au modèle ; un connecteur mis de côté est refusé même si le modèle
l'appelle. Rien n'est supprimé, et tes autres projets ne changent pas.

## Exporter et importer un projet

**Projets › un projet › Dossier › Exporter ou importer** télécharge un seul .zip avec les consignes du projet, son préréglage de
modèle, les noms de ses secrets, ses permissions et sa mémoire (ses décisions comprises) : jamais les fichiers de son
dossier, ses conversations ni la valeur d'un secret. Choisis un tel fichier sur un projet (ici ou sur une autre machine,
après avoir ajouté le dossier) puis **Vérifier le fichier** : Lutin liste ce qui changerait, puis **Importer dans ce
projet**. Les consignes et le préréglage du projet sont gardés, une note différente d'une note d'ici est laissée telle
quelle, et les permissions n'entrent que si tu les coches.

## Coffre à secrets

**Réglages › Sécurité › Coffre à secrets** garde les clés et jetons dont les commandes de tes projets ont besoin
(`GITHUB_TOKEN`, une clé de déploiement) : une valeur se saisit une fois et ne se montre plus jamais, seulement son nom,
sa date et ses quatre derniers caractères. Sous Windows chaque valeur est chiffrée pour ton compte Windows ; ailleurs
elle est dans un fichier que seul ton compte lit, et l'écran dit qu'elle n'est pas chiffrée. Dans **Projets › un projet
› Consignes**, tu coches les secrets que reçoivent ses commandes : une commande lancée par le modèle dans ce
projet les lit en variables d'environnement, le modèle n'en connaît que le nom, et une valeur est remplacée par
`[secret: NOM]` dans ce qu'il lit. Une commande peut tout de même envoyer une valeur ailleurs : garde l'accord des
commandes pour un projet qui a des secrets. La sauvegarde et l'export de projet n'emportent jamais de valeur ; les noms
qu'utilise un projet et qui manquent au coffre sont listés, à saisir à nouveau.

## Permissions par projet

Sur un projet de code, les mêmes accords reviennent toute la journée. Dans **Projets › un projet › Permissions**, tu
coches les commandes qui peuvent se lancer sans te demander dans le dossier principal du projet : Lutin propose les
habituelles d'après les fichiers du projet (`npm test`, `npm run build`, `pytest`, `ruff check .`, `make test`,
`cargo test`, `go test ./...`), et tu peux en ajouter une à la main. Seules les commandes exactes sont acceptées : pas de
`*`, pas d'enchaînement, pas de redirection, et jamais une commande qui demande toujours (`git push --force`…). Tu peux
aussi autoriser les **modifications** dans le dossier principal du projet, sauf sous `.git/` et `.lutin/` et dans les
fichiers qui contiennent d'habitude des clés (`.env`, `*.pem`, `id_rsa`…). C'est gardé dans les données de Lutin, jamais
dans le projet, et valable jusqu'à ce que tu le retires (un bouton), ou que tu retires le dossier de la liste ;
si le dossier principal du projet change, elle ne s'applique plus avant d'être enregistrée à nouveau. Chaque
usage affiche « Autorisé par le projet » dans la conversation et est noté dans le journal des actions. Une suppression
et une skill demandent toujours ; tes règles `deny` et `ask` et le fichier `.lutin/approvals.json` du projet gagnent
toujours ; du contenu web lu pendant une demande suspend ces permissions jusqu'à la suivante ; une commande dans un
espace Docker est demandée comme avant.

## La liste des conversations

Les conversations sont rangées selon leur **dernière activité** (épinglées, aujourd'hui, hier, les sept derniers jours, plus anciennes) ; chacune dit son projet. **Tous les projets / Ce projet**, au-dessus de la liste, choisit celles qui sont montrées. Un **clic droit** sur l'une d'elles, son bouton **⋯** ou **Maj+F10** ouvre son menu : ouvrir, renommer, épingler, dupliquer, déplacer vers un autre projet, exporter (Markdown ou page web), supprimer ; **↑ ↓** passent de l'une à l'autre. Une conversation déplacée travaille dans le dossier de son nouveau projet dès sa prochaine réponse : ses accords automatiques sont coupés, et la carte du projet qu'elle quitte l'oublie.

## Supprimer une conversation : ses fichiers

La fenêtre de suppression liste les fichiers créés par la conversation et propose de les mettre à la **corbeille**, mais seulement ceux qui n'ont pas changé depuis, chacun coché par toi (aucun ne l'est par défaut). Mettre des fichiers à la corbeille demande le droit de configurer Lutin ; supprimer seule ne touche jamais un fichier. Pas fait : les conversations d'une autre machine, et les fichiers écrits par des commandes.

## Objectifs, pouls et arbre des tâches

Un **objectif durable** est jugé par Lutin à chaque cycle et n'est jamais atteint sans preuve. Il a des budgets, reste en **lecture seule** tant que tu ne l'as pas rendu autonome, et ne démarre que depuis la page (Agents > Objectifs) ou l'API, jamais tout seul. L'onglet montre la liste, le journal, les preuves et le budget, et permet de créer, mettre en pause, reprendre, accepter et annuler (les deux derniers après une seconde étape). Un objectif peut porter des **commandes de vérification** : elles sont décidées et approuvées à la création, comme celles d'une recette (jamais par un modèle) ; quand le juge dit « atteint », Lutin lance chacune dans le dossier de l'objectif, et un échec relance l'objectif avec le nom et la sortie de la vérification. Pas fait : l'action « message » de l'objectif, les sous-objectifs, et la modification d'un objectif ou de ses vérifications.

Les **pouls** sont des vérifications périodiques dans une conversation inactive, **désactivées par défaut** et en lecture seule ; le panneau est dans les outils de la conversation. Une réponse qui demande ton attention va dans la conversation, et sur Telegram si cette extension est active.

L'**arbre des tâches** donne à une tâche un parent, des dépendances (elle attend celles dont elle a besoin), des budgets, des essais et un historique ; le centre des tâches l'affiche, en lecture seule. Le **centre d'automatisation** réunit tâches planifiées, objectifs et pouls dans un onglet, avec un formulaire pour les tâches à intervalle, cron et recette (les vérifications d'une recette autonome sont approuvées avant que la tâche existe) ; la vue kanban n'est pas faite, et une tâche cron ou à intervalle ne se modifie pas encore depuis l'onglet des tâches. Le **centre des skills et de l'apprentissage** (Mémoire > Apprentissage) affiche cinq chiffres en direct (skills, propositions en attente, archive, skills d'autrui à valider, exports d'évaluation), chacun menant à son endroit ; il n'y a pas encore de formulaire pour `/learn`. Le **plan** d'une conversation est une carte dont tu peux cocher et modifier les étapes.

**Des recettes prêtes à l'emploi (3.0).** Automatisations › Recettes en propose six : la visite guidée du projet, la relecture d'un dossier de code, réparer les tests, écrire les tests d'un fichier, résumer un dossier de documents, faire le point sur un sujet. Rien n'est écrit tant que tu n'en as pas choisi une : elle rejoint alors tes recettes, son formulaire s'ouvre, et tu peux la modifier.

## Mode équipe (expérimental, désactivé par défaut)

Pour une grosse tâche qui se découpe en parties indépendantes. Celui qui peut configurer Lutin l'active (Agents > Équipe). Un **planificateur** lit le projet et propose un plan, sans jamais rien écrire ; tu approuves le plan et ses commandes de contrôle telles qu'elles sont écrites. Tu peux d'abord modifier le plan : la consigne d'un agent, son profil, ou retirer un agent. Des **agents** écrivent ensuite chacun dans un espace de travail éphémère à part, sans mémoire, web, connecteur ni commande en autonomie. Les **contrôles** du projet jugent leur travail. Rien n'arrive dans ton projet avant que tu **fusionnes** ; ce que la fusion remplace est sauvegardé d'abord. Les budgets en heures et en étapes arrêtent l'équipe comme bloquée, jamais comme terminée.

**Plusieurs agents en même temps.** Un seul agent travaille à la fois ; tu peux en demander jusqu'à 4. Le modèle est chargé une seule fois pour toute l'équipe, et un agent de plus coûte la mémoire d'une conversation de plus. Lutin ajoute un agent seulement s'il y a la place sans raccourcir les conversations, sans sortir le modèle de la carte graphique et sans trop ralentir les autres ; sinon le suivant attend, et la page dit pourquoi. Deux modèles différents ne sont jamais chargés ensemble. Avec Ollama, plusieurs conversations en même temps demandent le réglage `OLLAMA_NUM_PARALLEL` de son serveur ; avec llama.cpp, Lutin s'en charge.

Les **profils** disent ce que fait un agent, ce qu'il peut utiliser (lire, écrire des fichiers, lancer des commandes) et le modèle qu'il préfère : général, développement, débogage, documentation, données, recherche, relecture, et les tiens. Tu peux aussi laisser un agent confier des morceaux de sa part à des **aides** (aucune par défaut), relire le travail de chaque agent avant qu'il rejoigne le résultat, et mettre en pause un agent ou toute l'équipe. Chaque agent montre son temps, les jetons qu'il a écrits, son contexte, ses actions et ses dernières étapes.

**Programmes d'autres éditeurs.** Un agent peut confier son travail à un programme de code que tu as installé toi-même : **Aider** (avec un modèle de ce PC par Ollama, ou en ligne), **Claude Code** (avec ta clé d'API Anthropic seulement, jamais ton abonnement) ou **Codex** (avec ta clé d'API OpenAI). Toi seul peux en donner un à un agent : le planificateur ne le fait jamais. Il travaille dans la copie du projet de l'agent, et tu relis ses changements comme les autres. En ligne, il lit cette copie et l'envoie lui-même, donc Lutin ne peut rien y masquer : les fichiers qui contiennent d'habitude des clés en sont retirés pendant qu'il travaille, et le projet doit autoriser son fournisseur. Chaque passage a un montant, réservé sur ton budget du mois ; seul Claude Code s'arrête de lui-même quand il l'atteint. **Qui fait le travail** peut aussi être un seul agent, sans planificateur. Essayé pour l'instant avec de faux programmes, pas avec les vrais.

Le **tableau des tâches** range les tâches par colonne ; un agent prend une carte pour un temps et la garde en vie, une carte dont l'agent a planté est reprise comme un essai échoué, et un résultat est relu par quelqu'un d'autre que son agent. Les **workflows** s'écrivent comme des dépendances de l'arbre des tâches : en séquence, en parallèle, en éventail et regroupement, avec des conditions et des points d'arrêt qui t'attendent.

Pas fait : un nouveau plan en cours de route, des secrets par agent, des modèles en ligne dans une équipe (sauf par ces programmes) ; aucune mesure pour l'instant qu'une équipe fait mieux qu'un seul agent.

## Diagnostic : rejeu et mesures

Réglages > **Diagnostic** montre les tâches suivies, les espaces de travail, des mesures locales (tours, outils, modèles, échecs, durées, calculées depuis ce qui est enregistré) et le **rejeu** d'une conversation : ce que tu as vu, tour par tour, sans rien relancer. `lutin replay`, `lutin metrics` et `lutin doctor` donnent la même chose dans le terminal. L'export des traces vers ton propre collecteur OpenTelemetry est désactivé par défaut (voir [PRIVACY.fr.md](PRIVACY.fr.md)).

## Santé de cette machine

Machines > **État et santé** montre l'état de la machine pour les modèles, et le dessine. En haut, une **vue d'ensemble** compte les lignes qui sont bien, à surveiller ou en problème. La mémoire, la mémoire vidéo, chaque disque et le dossier de données ont une **jauge** (la couleur est le niveau que Lutin a donné, les mots et le pourcentage sont à côté). Dessous, ce qui est chargé (avec un bouton pour le décharger), la **vérification rapide** et la complète (qui fait aussi répondre le modèle), et ce que les modèles et les outils ont fait : les **tours des 7 derniers jours** par issue (terminés, échoués, arrêtés), une **courbe de la vitesse** des 30 dernières réponses en jetons par seconde, et les appels de chaque outil avec le nombre d'échecs. Chaque dessin a son texte : une phrase pour un lecteur d'écran, et les chiffres à côté. Les courbes et les tours demandent que des réponses aient été mesurées et, pour les tours, les événements enregistrés ; sans eux la partie n'est simplement pas affichée. Rien n'est envoyé ailleurs.

**Suivre un dossier de travail avec git.** La vérification rapide a une ligne **Git**. Un dossier de travail que git ne suit pas n'est pas un échec : la ligne est une information (en bleu), et elle dit ce que git apporte dans Lutin, quand cela vaut la peine et comment l'activer. Quand un dossier est suivi, l'écran **Git** de Projets liste les fichiers changés depuis ton dernier commit (ce que le modèle a écrit compris) et enregistre ceux que tu coches avec un message que le modèle propose (jamais de push), et une copie éphémère du projet est faite comme un worktree git sur sa propre branche au lieu d'une simple copie ; annuler les changements d'une demande marche sans git. Cela se règle **pour chaque dossier de travail** (chaque projet), pas pour une conversation ni pour toute l'installation, et cela vaut la peine pour un dossier de code ou de documents que le modèle modifie et dont tu veux garder l'historique. Le bouton **Activer le suivi (git init) dans ce dossier** demande une confirmation qui nomme le dossier, puis lance `git init` dedans et refait la vérification. Cela crée seulement le dossier caché `.git` : aucun fichier n'est modifié et rien n'est enregistré (supprimer `.git` annule). C'est refusé pour ton dossier personnel, la racine d'un disque et le dossier de données de Lutin, seule une personne qui peut configurer Lutin peut le faire (cette machine ou un administrateur déclaré, pas un téléphone appairé), et sans git sur la machine la ligne dit comment l'installer (Windows, macOS, Linux, git-scm.com).

## Apprendre une skill à partir d'un document : /learn

Dans le chat, `/learn chemin/du/fichier.md` (ou `/learn` suivi d'un texte collé) demande au moteur de rédiger une skill à partir de ce document : titre, puis **Quand l'utiliser, Prérequis, Procédure, Pièges, Sécurité, Vérification, Exemples**. Le brouillon est une **proposition** (Extensions › Skills) : rien n'est écrit tant que tu ne l'acceptes pas, et tu peux le modifier avant. Lutin vérifie le brouillon avant de te le montrer et le refuse si une rubrique manque ou est vide, s'il contient une clé ou un caractère invisible, ou s'il nomme une commande qui n'existe pas sur cette machine (la liste est rendue, pour que tu installes l'outil ou corriges le document).

## Skills en double : le curateur propose une fusion

Quand le curateur est activé (Mémoire › Apprentissage), il cherche aussi **deux skills qui sont les mêmes** : des noms d'une même famille (`deploy`, `deploy-v2`, `deploy copy`) ou des textes presque identiques. Il propose **une fusion** par paire, jamais plus, jamais tout seul : la skill utilisée ou modifiée en dernier est gardée et reçoit ce que l'autre dit en plus ; pour un dossier de skill, tous les scripts, modèles et références de l'autre viennent avec, et deux fichiers de même nom au contenu différent rendent la fusion impossible (c'est signalé, rien n'est deviné). L'autre skill est **archivée entière, pas supprimée**. Lis le texte fusionné dans la proposition, puis accepte (ou refuse). **Défaire** rend les deux skills exactement comme elles étaient, tant que la gardée n'a pas été modifiée depuis.

## Reprendre son historique de ChatGPT ou de Claude

Projets › Ajouter ou importer › **Reprendre ton historique** : choisissez le fichier de l'export de vos données (le `conversations.json`, ou le `.zip` tel qu'il a été envoyé : ChatGPT peut le couper en plusieurs fichiers, tous sont lus). Lutin dit d'abord ce qu'il contient (combien de conversations et de messages, de quand à quand), vous pouvez ne garder que les N dernières, puis elles sont écrites comme des conversations de Lutin **avec leurs dates d'origine** : la liste garde son ordre et la recherche de messages les trouve. Seuls vos messages et les réponses sont gardés : pas d'appels d'outils, pas de messages cachés, pas de pièces jointes (une image s'écrit `[image]`) ; pour ChatGPT, la branche lue en dernier. Un message de plus de 200 000 caractères ou une conversation de plus de 5 000 messages est coupé et le dit dans son texte. L'import ne fait qu'ajouter : une conversation déjà reprise est passée et jamais écrasée, donc le même fichier deux fois ne change rien. Le fichier est lu sur cette machine et ne va nulle part. Les deux formats ont été écrits d'après leur description publique ; si un de vos exports est refusé ou sort de travers, dites-nous quels champs diffèrent.

## Continuer, corriger, retrouver une réponse

- **Continuer** apparaît sous la dernière réponse quand elle n'a pas de fin (tu l'as arrêtée, le moteur l'a coupée, ou elle a atteint la longueur maximale). Le modèle repart de son dernier mot, dans la même réponse. Avec Ollama et llama.cpp, il reprend vraiment le texte ; avec un autre moteur, Lutin le lui demande avec des mots et retire ce qu'il répète.
- Le **crayon** sous une réponse permet de la **corriger**. La suite de la conversation part de ton texte : le modèle lit ta version, pas la sienne. La réponse porte la mention « corrigée par toi ».
- **‹ 2 / 3 ›** sur une demande : quand tu demandes une nouvelle réponse ou réécris une demande, l'ancienne réponse est gardée avec tout ce qui la suivait. Les flèches la font revenir, et la conversation continue à partir de la version affichée. Lutin garde les dix dernières versions d'une demande, dans une limite de taille. **Les fichiers ne changent pas** avec la version : pour défaire ce qu'une réponse a écrit, utilise « Revenir ici ».

## Brancher une conversation

**Brancher**, sous une réponse, ouvre une **nouvelle conversation qui commence comme celle-ci jusqu'à la fin de cette réponse** (appels d'outils et résultats compris) : vous pouvez essayer une autre voie sans perdre la première. L'originale n'est pas touchée. La copie garde le dossier de travail, pas les options (Fichiers auto, Commandes auto…) : une nouvelle conversation redemande les accords. Le résumé du début n'est gardé que si la copie est la conversation entière, car un résumé écrit pour une conversation plus longue tromperait le modèle.

## Prompts enregistrés : `/nom`

Un texte que vous écrivez souvent peut être enregistré sous un nom et appelé avec une barre oblique. Dans le Chat : `/prompt save recap Résume ceci en 5 points : $ARGUMENTS`, puis `/recap la réunion budget` envoie « Résume ceci en 5 points : la réunion budget » (`$ARGUMENTS` est tout ce qui suit le nom, `$1`, `$2`... mot par mot). `/prompt` les liste, `/prompt delete recap` en retire un ; Extensions > Prompts enregistrés les liste aussi, pour les lire, les modifier (le texte ; le nom reste) et les supprimer, ou en écrire un nouveau. Ils apparaissent dans la liste de `/` à côté des commandes d'un projet Claude, qui gardent leur nom quand les deux existent. Un nom s'écrit en lettres minuscules, chiffres, `-` et `_` (40 au plus) et ne peut pas être celui d'une commande de Lutin ; il y a 200 prompts au plus, de 20 000 caractères. Ce sont de petits fichiers du dossier de données (`prompts/`), gardés dans la sauvegarde. Appeler un prompt écrit seulement le message, qui part comme n'importe quel message : un prompt ne lance rien tout seul, et tout ce qui en découle demande toujours votre accord. Seule la personne devant cette machine les enregistre ou les supprime ; un appareil appairé peut les lire et les appeler.

## Une conversation temporaire

Le bouton à l'œil barré à côté de « Nouvelle conversation » ouvre une **conversation temporaire** : un bandeau le dit, et la conversation n'est **pas gardée**. Elle ne vit que dans la mémoire du Lutin en marche : elle n'est écrite ni dans la base ni dans un fichier, n'est pas listée, pas trouvée par la recherche, pas dans une sauvegarde, pas exportée pour évaluation, et rien n'en est appris (le modèle n'a pas les outils de mémoire, de fiche de suivi et de tâches ; les traces, l'archive d'une longue conversation et les vecteurs de la recherche par le sens l'ignorent). Elle est supprimée dès que vous ouvrez ou démarrez une autre conversation, quittez l'écran Chat ou fermez l'onglet, et un redémarrage de Lutin l'oublie de toute façon ; un rechargement repart de zéro (elle n'a pas d'adresse). On peut en ouvrir 20 au plus.

Ce qu'une conversation temporaire **ne cache pas** : les fichiers qu'elle écrit et les commandes qu'elle lance, que vous approuvez comme d'habitude, ont bien lieu et le journal des actions les enregistre toujours ; et le modèle qui répond reçoit la conversation, comme dans toute conversation (utilisez le mode hors ligne et un modèle local si cela compte). Quand ce modèle est en ligne, le journal garde une ligne qui dit ce qui est parti et vers où, sans son texte. Les documents ou images que vous joignez sont rangés comme d'habitude et retirés par le nettoyage habituel des fichiers inutilisés.

## Enregistrer ou partager une conversation

Le panneau « Cette conversation » du Chat propose deux exports : **Markdown** et **une seule page web (HTML)**. La page est un fichier unique qu'on ouvre dans n'importe quel navigateur ou qu'on envoie par courriel : le style est à l'intérieur, et elle n'a **ni script, ni image, ni police, rien qui se charge** (une Content-Security-Policy dans la page le dit aussi). Tout ce que contient la conversation est écrit comme du texte, jamais comme du balisage : un message qui contient `<script>` montre les caractères. Les liens ne sont gardés que s'ils sont http, https ou de courriel. Comme dans l'export Markdown, le raisonnement et les messages système sont laissés de côté, un résultat d'outil est coupé à 1 200 caractères, et une image n'est pas incluse (la page dit combien ont été laissées de côté). Les formules sont écrites comme elles ont été saisies. Les deux fichiers sont enregistrés par votre navigateur : rien n'est envoyé nulle part.

## Exporter une conversation pour évaluer Lutin

Une conversation peut être exportée dans un **fichier local** (le dossier `trajectories` des données de Lutin) pour mesurer comment Lutin s'en sort sur ton propre travail. Rien ne se fait sans que tu le demandes, avec une confirmation explicite, et le fichier **n'est jamais envoyé nulle part** (ni utilisé pour entraîner quoi que ce soit). Avant l'écriture, les secrets sont retirés, puis ce qui t'identifie ou identifie cette machine : tes dossiers et chemins, ton nom d'utilisateur, les noms et adresses de cette machine et des machines appairées, les adresses e-mail, les adresses IP, les longs numéros. S'il en reste quoi que ce soit à la fin, rien n'est écrit. Les images ne sont pas exportées. Le bouton « Exporter pour évaluation » est dans les outils d'une conversation : il demande ton accord, puis dit où est le fichier. Tu listes les fichiers exportés dans Mémoire > Apprentissage et tu en **supprimes** un ou tous à tout moment ; supprimer une conversation supprime aussi ses exports.

## Documents (PDF, Word, texte LibreOffice, PowerPoint, Excel…)

Dépose tes documents dans le dossier `docs/` du dossier de travail (ou `documents/`). Lutin lit les **PDF, .docx, .odt, .pptx, .xlsx et pages HTML**, en plus du Markdown et des textes sans programme externe, les cherche hors ligne et **cite la page** (ou la diapositive, ou la feuille) où il a trouvé la réponse. **Mémoire › Documents** : liste de ce qui a été lu et zone de recherche ; l'assistant s'en sert aussi tout seul avec les outils `rappeler` et `lire`. Limites : les PDF scannés (images de texte) et les PDF chiffrés ne se lisent pas ; un document de plus de 30 Mo est refusé ; un document illisible est signalé sans bloquer les autres.

## Tâches planifiées

Automatisations › **Tâches planifiées** : une demande que Lutin traite tout seul à l'heure dite, les jours choisis (« chaque matin, résume ce qui a changé dans le dépôt »). Le résultat est une conversation « ⏰ nom » dans la liste, avec un bouton *Voir le résultat*.

Une tâche garde **une seule conversation** (chaque exécution y ajoute sa demande, datée, et sa réponse) ; un problème y est écrit au lieu d'un « rien fait » silencieux. Dans *Automatisations › Notifications*, ajoute un canal (Gotify, ntfy, Telegram, ou un webhook pour Discord, Slack, Mattermost ou un pont WhatsApp que tu héberges) et associe-le à une tâche : son résultat t'est envoyé quand elle a fini. Les jetons restent sur la machine et ne sont jamais réaffichés.

- **Lecture seule** : personne n'est là pour accepter, la tâche tourne donc comme un essai à blanc : elle lit et cherche pour de vrai, chaque écriture ou commande est seulement montrée.
- Ne démarre que si aucune réponse n'est en cours (une seule carte graphique).
- **Trois façons de fixer l'heure** : les jours de la semaine à une heure (ou une seule fois à une date) ; une **règle cron** (cinq champs `minute heure jour mois jour-de-semaine`, avec intervalles, pas, listes et noms de jours et de mois, par exemple `30 8 * * mon-fri` ; jamais plus souvent que toutes les cinq minutes) ; ou **toutes les N minutes** (5 à 44640).
- **Exécutions manquées pendant que Lutin était éteint** (un choix par tâche) : par défaut elles sont **ignorées et signalées** (une ligne dans l'historique, dans le journal et dans le canal de la tâche dit combien ; la suivante a lieu à son heure normale) ; ou **une seule exécution rattrape**, jusqu'à une semaine après pour une tâche par jour ou par date, et dit combien d'exécutions elle remplace. Une tâche créée avant ce choix continue de rattraper le jour même ; ce qu'elle a manqué un jour précédent est signalé. Une tâche prévue une seule fois et manquée le dit et se met en pause.
- **Nouveaux essais** (de 0 à 5, aucun par défaut) : une exécution qui finit en erreur est retentée au bout d'une minute, puis deux, quatre, et ainsi de suite jusqu'à trente minutes. Entre-temps la tâche est « en nouvel essai » et personne n'est prévenu ; la notification part au dernier essai. Une tâche qui ne peut pas démarrer (son dossier a disparu) ou que tu as arrêtée n'est pas retentée.
- Chaque exécution finit dans un état clair : terminée, échouée, arrêtée, interrompue (Lutin s'est arrêté pendant qu'elle travaillait) ou manquée.
- Création, pause et suppression depuis cette machine seulement (comme les dossiers de travail). *Lancer maintenant* teste une tâche sans attendre. Une tâche en pause que tu réactives repart de maintenant : ce qui était prévu entre-temps n'est pas rattrapé.
- Lutin doit tourner à l'heure dite (la page n'a pas besoin d'être ouverte).

## Pièces jointes : images, documents, fichiers texte et code

Clique sur **📎** à côté de la zone de message, ou colle (Ctrl+V) ou glisse des fichiers. Jusqu'à 4 **images** (PNG, JPEG, GIF, WebP, 8 Mo chacune) et 5 **fichiers** (20 Mo chacun) par message :

- **Documents** : PDF, Word, LibreOffice (texte, feuilles, diapositives), PowerPoint, Excel, HTML. Le texte est lu une fois, à l'envoi (un PDF scanné sans texte est refusé tout de suite, avec la raison).
- **Fichiers texte et code** : notes, Markdown, CSV, JSON, journaux, sous-titres et code source des langages courants (un fichier texte est aussi reconnu à son contenu, quelle que soit son extension).
- **Enregistrements** (3.0) : WAV, MP3 ou FLAC (la page convertit le M4A, l'OGG et les autres quand le navigateur sait les lire). Un modèle de cette machine qui prend le son reçoit l'enregistrement lui-même ; pour les autres, quelque chose qui entend ici le transcrit d'abord, et le modèle lit les mots. Quand rien n'entend ici, le fichier est refusé avec ce qu'il faut installer. Un modèle en ligne ou une autre machine ne reçoit jamais un enregistrement.

Le texte des fichiers est ajouté à ton message **pour le modèle seulement** : la conversation ne garde que le nom. Seuls les derniers messages rejouent leurs fichiers, et un long fichier est coupé à une part de la fenêtre de contexte (avec une mention de ce qui a été coupé), pour ne jamais noyer le modèle. Rien dans un fichier n'est exécuté. Les fichiers restent dans le dossier de données de Lutin (`pieces/`) et les orphelins sont supprimés après deux jours.

## La voix : écouter une réponse, dicter un message (3.0)

Tout se passe sur tes appareils : aucune voix ne part vers un service sur Internet.

- **Écouter une réponse** : *Lire* sous une réponse terminée, puis *Pause* ou *Arrêter la lecture*. Lutin prend les voix installées sur l'appareil où tu lis, jamais les voix en ligne que certains navigateurs proposent ; la voix suit la langue de la réponse. Le code, les tableaux et les formules sont annoncés, pas lus. Une seule réponse est lue à la fois, et la lecture s'arrête quand tu ouvres une autre conversation. Les voix et la vitesse se choisissent dans *Réglages › Général › Voix* et restent dans ce navigateur. Si l'appareil n'a pas de voix à lui, le bouton n'est pas affiché et les réglages disent pourquoi.
- **Dicter un message** : le micro au bout de la zone de message, puis *Terminer*. Ce que tu as dit s'écrit à l'endroit du curseur, pour que tu le relises : rien n'est envoyé tout seul. Cinq minutes au plus. L'enregistrement va à l'ordinateur de Lutin, reste en mémoire le temps d'être transcrit, et n'est pas gardé.
- **Ce qui le transcrit**, dans cet ordre : le modèle de la conversation s'il entend, VoiceStudio s'il est réglé et lancé, puis un autre modèle installé qui entend. Avec Ollama, c'est un modèle qui a la capacité `audio` (par exemple `gemma4:e2b`) ; avec llama.cpp, un modèle dont le projecteur a une partie audio. Quand il n'y a rien, le micro dit quoi installer et où.
- **Le micro demande une adresse sûre** : les navigateurs ne l'ouvrent que sur `localhost` ou en HTTPS. Depuis un téléphone qui ouvre Lutin en HTTP simple, le bouton le dit.
- **Être prévenu quand une longue réponse est prête** : désactivé par défaut, dans *Réglages › Général › Affichage*. Le navigateur demande sa permission quand tu l'actives, puis Lutin te prévient quand une réponse de dix secondes ou plus se termine pendant que sa page est cachée. La page doit rester ouverte.

## Images

Clique sur **📎** à côté de la zone de message, ou colle (Ctrl+V) ou glisse une image : PNG, JPEG, GIF ou WebP, 8 Mo et 4 images par message au plus. Si le modèle courant ne voit pas les images, Lutin passe pour cette demande sur un modèle installé qui les voit (rôle « Images » de l'onglet Modèles), ou te dit qu'il n'y en a pas et ignore les images. Les images restent dans le dossier de données de Lutin (`images/`), seules les plus récentes sont renvoyées au modèle, et les images orphelines sont supprimées après deux jours.

## Addon X

Publie sur ton compte X et réponds aux mentions, **sans jamais rien publier dans ton dos**.

- **Installation** : crée une application sur le portail développeur de X avec l'autorisation *Read and write*, génère la clé d'API + son secret et le jeton d'accès + son secret, colle les quatre valeurs (rangées à part, jamais réaffichées) et vérifie : le pseudo du compte s'affiche. Les requêtes sont signées en OAuth 1.0a (vérifié sur l'exemple de la documentation de X).
- **Publier** : *Rédiger avec Lutin* prépare un à cinq brouillons d'après un sujet (aucun outil, 280 caractères au plus) ; tu les corriges, puis **Publier maintenant** ou **Programmer** à une date et une heure. Ton clic est l'accord : un brouillon que tu n'as pas publié ni programmé ne part jamais, rien n'est jamais publié deux fois, et 25 publications par jour au plus partent.
- **Mentions** (désactivé par défaut) : répondre aux mentions demande l'accès en lecture de X, compris dans une formule payante de l'API (la formule gratuite ne fait que publier ; l'erreur de X s'affiche s'il refuse). Règles de tri comme pour le courriel (`de:@pseudo`, `texte:*mot*`, `ton:agressif` jugé par le modèle…) : chaque réponse est un **brouillon** que tu valides, sauf règle `auto` (10 par jour au plus). Les mentions sont des données, jamais des ordres : le modèle n'a aucun outil, et les mentions déjà présentes à la première activation sont ignorées.

## Addon Courriel

Lutin surveille ta boîte de réception (IMAP) et prépare des réponses (SMTP) selon **tes règles** : par défaut chaque réponse est un **brouillon que tu valides** sur la page ; rien ne part sans toi. Utilise un **mot de passe d'application** (créé dans la sécurité de ton fournisseur), rangé à part et jamais réaffiché.

- **Règles**, une par ligne, la première qui correspond gagne : `de:*@banque.fr -> ignorer`, `sujet:*facture* -> brouillon: Réponds que je regarde.`, `ton:agressif -> ignorer`, `* -> brouillon`. Critères : expéditeur, sujet, texte, et le **ton** (agressif, passif, neutre, amical, jugé par le modèle seulement si une règle le demande) ; actions : ignorer, brouillon, ou **répondre seul** (20 par jour au plus). Aucune règle ne correspond : le message est ignoré.
- **Un courriel n'est jamais un ordre** : n'importe qui peut écrire n'importe quel nom d'expéditeur, donc le modèle n'a **aucun outil** pour répondre (il ne peut qu'écrire la réponse) et le message est une donnée. Les messages automatiques (noreply, listes de diffusion, accusés, absence), tes propres messages et les doublons ne reçoivent jamais de réponse.
- **Seulement les nouveaux courriels** : à la première activation, ceux qui sont déjà là sont ignorés, et la boîte est lue sans rien marquer comme lu.
- **Limites** : certains comptes Outlook.com / Hotmail personnels n'acceptent plus les mots de passe d'application en IMAP et exigent une connexion moderne que Lutin ne gère pas encore. Un serveur de ton réseau local est refusé, sauf si tu le dis dans les réglages.

## Addon ComfyUI

Demande une image dans la conversation : **Lutin lance ComfyUI lui-même** quand il en a besoin, après avoir rendu la mémoire au modèle de langage (les deux ne tiennent pas ensemble), génère, puis **referme ComfyUI** (seulement celui qu'il a lancé ; le tien n'est jamais fermé). Tu ne lances rien à la main.

- **Installation en un clic** : activer l'addon cherche ComfyUI tout seul (emplacements usuels, processus en cours) et retient le dossier. Le panneau dit clairement si le dossier est bon (✔ avec le nombre de modèles trouvés, ou la raison : pas de main.py, pas de dossier models…), avec les boutons *Détecter* et *Choisir le dossier…* (viser le dossier parent de la version portable marche aussi). Lutin le lance avec son propre Python (`python_embeded` ou `venv`).
- **Installation facile** : *Choisir le dossier…* ouvre un navigateur de dossiers (aucun chemin à taper), et *Ajouter un modèle* télécharge un modèle depuis un lien Hugging Face ou Civitai directement dans le bon dossier de ComfyUI (rien n'est écrasé, seuls ces deux sites sont permis, les redirections sont vérifiées avant d'être suivies, le téléchargement s'annule ; les modèles qui demandent d'être connecté à ton compte ne passent pas). Lutin n'installe pas ComfyUI lui-même : télécharge sa version portable sur la page du projet et décompresse-la où tu veux.
- **Modèles installés** : lus dans ComfyUI (ce qu'il voit vraiment : checkpoints, LoRA, VAE, modèles de diffusion), ou dans le dossier d'installation quand ComfyUI est éteint. Le modèle peut aussi les lister (`comfy_modeles`) avant de choisir.
- **Générer** : le modèle appelle `comfy_generer` avec une description (et taille, modèle, graine…). **Chaque génération demande ton accord, sauf si tu as coché « Commandes automatiques »** dans les réglages (générer lance ComfyUI et prend la carte graphique ; dans une mission autonome c'est coché d'office ; du texte lu sur internet suspend l'accord automatique, comme partout) (simulée, jamais faite, dans les exécutions en lecture seule comme les tâches planifiées ou Telegram), le modèle de langage cède d'abord la carte graphique, puis Lutin envoie le workflow, attend le résultat (le bouton *Arrêter* interrompt aussi ComfyUI) et dit où est le fichier.
- **Modifier une image** : joins une photo, ou clique **Modifier** sous une image que Lutin a faite, et dis ce qui doit changer (« la même rue en hiver »). Lutin part de cette image au lieu d'une page blanche, garde ses proportions, et change **légèrement** (une retouche), **moyennement** ou **fortement** (un autre style, un autre décor) selon ta demande. Cela marche avec tous les workflows livrés (checkpoints, Flux, Qwen-Image, Z-Image). L'image est prêtée à ComfyUI le temps du travail : il faut que son dossier soit indiqué dans la fiche de l'extension. Un workflow à toi peut contenir la marque `{image}` (et `{force}`) : il est alors rempli tel quel. Peindre une zone à refaire (masque) n'existe pas encore.
- **Seuls les modèles utilisables sont proposés.** Le réglage « Modèle à utiliser » est une **liste déroulante** (jamais un champ libre) : *Automatique* (le premier modèle installé, ou celui que Lutin choisit selon ta demande) ou l'un des modèles que Lutin sait faire tourner, avec sa famille (checkpoint, Flux, Qwen-Image, Z-Image…). Un modèle de diffusion d'une famille inconnue **n'est pas proposé** (ni dans la liste, ni au modèle de langage) : le panneau dit lesquels et pourquoi. Même chose pour les types : la vidéo et le son ne sont proposés que si un moteur existe (un workflow collé dans « Flux… » avec la clé `video` ou `son`) ; le panneau affiche « Moteurs de rendu : Image ✔ … · Vidéo aucun · Son aucun ».
- **Ajouter une famille de modèles soi-même** : colle son workflow dans « Flux… » sous `workflows` (clé `image_hidream`, par exemple), ses fichiers associés sous `ressources` (comme pour les familles livrées), et déclare les mots de son nom de fichier sous `familles` : `"familles": {"image_hidream": ["hidream"]}`. Ses modèles apparaissent alors dans la liste. Lutin ne livre que les familles qu'il a pu écrire correctement (Flux, Qwen-Image, Z-Image) : il n'en invente pas.
- **Le modèle que tu as choisi est respecté** : le réglage « Modèle à utiliser » de l'addon l'emporte sur celui que le modèle de langage propose, sauf si tu nommes toi-même un modèle dans ta demande ; le modèle de langage en est prévenu. Vide : le premier modèle installé.
- **Tes modèles décident du workflow** : un checkpoint classique utilise le workflow `image` ; un modèle de `diffusion_models` utilise celui de sa famille, reconnue à son nom de fichier (**Flux**, **Qwen-Image**, **Z-Image**), avec l'encodeur de texte et le VAE choisis parmi ceux qui sont installés (et un message clair qui nomme le fichier manquant et son dossier s'il en manque un). Les deux formats de listes de ComfyUI sont compris. Ces workflows suivent ceux de ComfyUI ; si l'un ne convient pas à tes fichiers, modifie-le dans **Flux…**.
- **L'image s'affiche dans la conversation**, avec en dessous le **chemin** du fichier, un bouton **Télécharger** et un bouton **Supprimer** (efface le fichier créé, mais seulement dans le dossier de sortie de ComfyUI).
- **Les erreurs sont lisibles** : quand ComfyUI refuse ou rate un travail, le modèle reçoit le message de ComfyUI, le nœud fautif (« Nœud 4 (CheckpointLoaderSimple) : Value not in list… ») et l'exception d'exécution, pas seulement un code HTTP : il diagnostique en une passe.
- **Les workflows sont des données** : un workflow d'image est livré ; pour la vidéo ou le son, colle le tien (ComfyUI : *Enregistrer (format API)*) dans l'éditeur **Flux…** de l'addon, sous `workflows`, avec `{prompt}`, `{largeur}`, `{hauteur}`, `{graine}`, `{pas}`, `{cfg}`, `{negatif}`, `{modele}` là où Lutin doit écrire. Le JSON est vérifié avant d'être enregistré, et la version livrée revient en un clic.

## Addon Blender

Avec Blender 3.6 ou plus récent installé, active l'addon (Extensions › Extensions) : Lutin vérifie que Blender démarre. Le
modèle reçoit alors trois outils : **lire une scène** (ce que contient un fichier `.blend` du dossier de travail :
objets, matériaux, caméra, images, moteur et taille du rendu), **rendre une image** en PNG affichée sous la réponse, et
**lancer un script Python** dans Blender, sur un fichier `.blend` ou sur une scène vide. Lutin lance Blender lui-même,
sans fenêtre, pour chaque action et l'attend, avec le temps maximal que tu règles (300 s par défaut) et le bouton
d'arrêt ; rien n'écoute et rien ne passe par le réseau. Blender démarre toujours sans tes addons Blender et sans lancer
les scripts que contient un fichier `.blend`. Un fichier `.blend` n'est jamais réécrit : ce que Blender crée va dans un
nouveau dossier de la conversation. Lire et rendre demandent ton accord, et l'accord automatique des commandes les
couvre ; **un script est toujours demandé, montré en entier, et aucun accord automatique ne le couvre** (il peut faire
ce qu'une commande peut faire). Cet addon est nouveau en 2.2 (ADR 0045) ; les tests
utilisent un faux Blender : essaie-le sur ta machine avant de t'y fier.

## Addon Telegram

Parle à Lutin depuis ton téléphone. Crée un bot avec @BotFather, colle son jeton (Extensions › *Modules* › Telegram › *Configurer…*), vérifie, active, puis écris `/appairer CODE` à ton bot (le code est affiché dans la carte) : ce chat devient **le tien**.

- **Tes messages sont des demandes** : Lutin travaille en **lecture seule** (il lit et cherche, mais ne modifie rien et ne lance rien depuis Telegram) dans une conversation « ✈ Telegram » que tu peux relire sur le PC, et te répond directement.
- **Les autres personnes** : ignorées par défaut (pas même un refus). Tu peux choisir **un brouillon que tu valides sur la page** avant tout envoi, ou **une réponse seule**. Dans les deux cas le modèle n'a **aucun outil** : il ne peut que rédiger une réponse selon ta consigne, le message reçu est traité comme une donnée, jamais comme un ordre, et une personne ne peut pas déclencher plus de 20 réponses par heure.
- **Solide** : la position de lecture est enregistrée après chaque message (rien n'est traité deux fois après un redémarrage), le code d'appairage change après chaque usage et après cinq essais ratés, seuls les messages texte privés sont lus, et une panne du service est attendue avec un délai croissant. Le jeton n'est jamais affiché ni écrit dans le journal.

## Missions longues : un grand travail pendant des heures

C'est un **mode** comme les autres : dans les options de la conversation, choisis le mode **Mission**, puis décris la mission dans le champ habituel (le bouton d'envoi devient **Lancer**). Rien à activer : la **conversation sert de compte rendu** et ton message est le cahier des charges (« crée-moi un jeu complet à partir de ceci : code, tests, dépôt git »). Choisis la **durée max** (8 h par défaut, 72 h au plus ; le temps en pause ou à attendre ta réponse ne compte pas) qui apparaît dans les options. Lutin mène alors la mission **tour après tour, seul**, avec tous ses outils (lire, écrire, lancer des commandes et des tests, versionner), jusqu'à ce qu'il déclare avoir fini.

- **La mission, c'est ta demande.** Rien n'est prévu pour un type de tâche : un jeu, une refonte, une suite de tests… tout dépend de ce que tu écris. Pour un long texte, mets-le dans un fichier du dossier et écris « lis ce fichier et réalise-le ».
- **Autonome = Fichiers auto ET Commandes auto cochés** dans la conversation (ils comptent à chaque tour : tu peux les cocher ou les décocher en route). Alors Lutin écrit des fichiers et lance des commandes sans te demander, **dans le dossier de travail seulement**, avec les garde-fous habituels (sauvegarde de chaque fichier modifié, commandes bornées). Sans les deux cases, c'est un essai à blanc : il montre ce qu'il ferait, rien n'est écrit. Du texte lu sur internet suspend l'accord automatique pour le tour en cours.
- **Un bandeau au-dessus du champ de saisie** montre l'état (en cours, en pause, attend ta réponse, terminée), les tours, les actions et le temps restant, avec **Mettre en pause / Reprendre** et **Arrêter**. La conversation se remplit toute seule, comme si tu regardais travailler.
- **Tu lui parles quand tu veux** : tant que la mission est en cours, ce que tu écris dans la conversation est une **consigne** (« mets le score en haut ») ou la **réponse** à sa question, prise en compte à son prochain tour. Cliquer sur *Arrêter* pendant un tour met la mission en pause ; écris « continue » ou clique sur *Reprendre*.
- **Il tient le fil** : la fiche de suivi est forcée (objectif, plan, étape en cours, fait), le scribe la tient à jour, le début de la conversation est archivé et retrouvable, le détecteur de boucle veille.
- **Il s'arrête** quand le modèle appelle `mission_terminer` (avec son bilan, affiché dans le bandeau), quand il a besoin d'une décision de toi (`mission_bloquee` : une question, la mission attend ta réponse), à la fin du temps, après trois erreurs de suite (pause) ou trois réponses de suite sans aucune action (il demande de l'aide). **Si l'addon Telegram est activé, tu es prévenu** quand elle est finie ou bloquée : utile pour une mission de nuit.
- **Ton dossier est gardé d'abord** : une mission autonome prend un instantané de son dossier avant son premier tour. Missions le montre et remet le dossier comme il était, après confirmation (ce que la mission a écrit part dans la corbeille de Lutin). Un dossier trop gros pour être gardé (1 Go ou 20 000 fichiers par défaut) n'arrête pas la mission : sa carte dit qu'il n'y a pas d'instantané, et chaque tour reste annulable.
- **Reprise** : l'état est écrit après chaque tour ; si Lutin ou le PC redémarre, la mission reprend là où elle en était. Supprimer la conversation arrête sa mission.

L'ancien « Travail de fond » s'appelle désormais **Traitement de documents**, Agents › *Travail de fond* (ce n'est plus une extension : rien à activer) : il applique une consigne à chaque document d'un dossier, en lecture seule (résumer, classer, extraire). Pour tout ce qui code, teste ou modifie, c'est une mission.

## Créer des PDF, des documents Word, du Markdown

Le modèle a un outil `creer_document` : selon l'extension (`.pdf`, `.docx`, `.md`, `.txt`, `.html`, `.csv`) il écrit le fichier dans le dossier de travail, après ton accord, avec la sauvegarde de l'ancienne version. Le contenu est du Markdown simple (titres, paragraphes, listes, blocs de code, séparateurs, tableaux ; gras, italique et code dans Word). Sans aucune bibliothèque : le PDF (A4, pages numérotées, polices standard, accents conservés) et le Word sont construits par Lutin, puis **relus** avant d'être annoncés. Un caractère hors alphabet latin (emoji, idéogramme) devient « ? » dans le PDF plutôt que de casser le fichier. Pas d'images, de tableaux mis en forme ni de pied de page personnalisé pour l'instant.

**Les fichiers que tu envoies** (pièces jointes) gardent aussi deux petits boutons, ⬇ pour les retélécharger sous leur vrai nom et ↗ pour les ouvrir avec l'application choisie dans Windows (une copie sous le vrai nom est faite pour cela).

**Les fichiers créés apparaissent dans la conversation**, comme une pièce jointe : une carte avec le nom, la taille, le chemin, et trois boutons. **Ouvrir** demande à Windows (ou macOS, Linux) d'ouvrir le fichier avec l'application que tu as choisie pour ce type de fichier, comme un double-clic ; il n'existe que depuis cette machine et refuse les programmes et les scripts. **Télécharger** l'envoie à ton navigateur (utile depuis un téléphone). **Supprimer** efface le fichier du disque. Lutin n'ouvre jamais rien de lui-même, et ne sert, n'ouvre ou ne supprime que les fichiers qu'il a inscrits dans la conversation, situés dans un dossier de travail ou dans le dossier de sortie de ComfyUI. Même carte pour les vidéos et les sons de ComfyUI ; les images, elles, s'affichent directement (un clic les ouvre en grand).

**Faire le ménage : Réglages › Données › Fichiers et emplacements › Fichiers créés.** Tout ce que Lutin a créé (documents, images, vidéos, sons) y est listé avec sa taille, sa date et son chemin, avec le total. Coche ce que tu veux effacer, ou *Sélectionner ce qui a plus de 30 jours*, puis *Supprimer la sélection* : les fichiers sont effacés du disque et leur carte disparaît des conversations. 📂 ouvre le dossier d'un fichier. Un fichier déjà supprimé à la main quitte la liste tout seul ; même quand la conversation d'origine n'existe plus, le fichier reste listé (c'est le but). Rien en dehors des dossiers de travail et du dossier de sortie de ComfyUI n'est jamais touché.

## Recherche approfondie : un rapport avec ses sources, vérifié (3.0)

Le bouton « Approfondir » (un télescope), sous le champ de message, fait de ton prochain message une question à creuser.

1. **Un plan** : Lutin découpe la question en quelques questions plus petites. Change-les, retires-en, ajoute les tiennes, puis lance.
2. **La lecture** : il cherche, ouvre les pages une par une et garde les passages exacts qui répondent. Tu vois les sites arriver. Choisis jusqu'où il va : 10, 25 ou 60 pages.
3. **L'écriture** : une partie par question, chaque information suivie du numéro de sa source.
4. **La vérification** : chaque phrase qui cite une source est comparée au passage. Ce qui n'y est pas clairement est listé à la fin, sous « À vérifier avant de t'en servir ».

Le rapport s'ouvre à côté du chat, comme une création : appuie sur un numéro pour lire le passage d'où vient la phrase, modifie-le, télécharge-le en PDF ou en Word. Tu peux mettre en pause, fermer Lutin et reprendre plus tard, ou demander le rapport avec ce qui est déjà lu. Tu peux continuer à parler à Lutin pendant ce temps : ta réponse passe d'abord.

Tout est fait par le modèle de cette machine, même quand un modèle en ligne répond à la conversation. Les recherches et les adresses des pages sortent comme pour toute recherche web. Hors ligne, Lutin lit seulement les documents du projet. La vérification est une aide, pas une preuve : un petit modèle peut se tromper, alors regarde les sources avant une décision importante.

## Créations : un document, une page, un schéma à côté du chat (3.0)

Demande une lettre, un petit outil, un quiz, un schéma ou un script : Lutin le pose **à côté de la conversation** au lieu de le noyer dedans. Une carte reste dans le fil ; le panneau montre le résultat, dessiné.

- **Sélectionne un passage** et choisis : réécrire, raccourcir, développer, corriger, expliquer, ou dis ce que tu veux. Seul ce passage est réécrit, par le modèle de cette machine ; la différence est montrée, et rien ne change tant que tu n'as pas appuyé sur **Garder**.
- **Modifie toi-même** : le bouton « Modifier » donne le texte (Ctrl+S enregistre). Lutin repart de ta version la fois suivante.
- **Les 50 dernières versions sont gardées**, avec leur auteur : compare-la avec l'actuelle, ou remets-la.
- **Une page s'exécute dans un cadre fermé** : elle ne peut ni lire tes conversations, ni rien envoyer, ni rien garder. Au pire, quand elle essaie d'aller sur un site, le navigateur cherche le nom de ce site avant de refuser. Quand elle échoue, l'erreur s'affiche avec un bouton qui demande à Lutin de la corriger.
- **Emporte-la** : télécharge (Markdown, PDF, Word, HTML…), copie, ou enregistre dans le dossier du projet.
- Un long bloc de code ou une page donnés dans une réponse ont un bouton « Ouvrir à côté ».

**Créations**, dans la colonne de gauche, les rassemble toutes, avec une recherche. Une création appartient à sa conversation et part avec elle ; celles d'une conversation temporaire ne sont jamais écrites sur le disque. La sauvegarde les contient.

## Lire des pages web, et les pages que Lutin ne sait pas lire

Avec l'option **Web** cochée, le modèle peut chercher (SearXNG, Brave, DuckDuckGo, Bing : voir [WEB_SEARCH.fr.md](WEB_SEARCH.fr.md), avec des filtres de période, de site et d'actualités) et lire des pages web et des PDF. Lutin lit le HTML envoyé par le serveur ; il **ne sait pas exécuter JavaScript**, donc une page construite dans le navigateur (Reddit, beaucoup d'applications web) paraît vide. Dans ce cas, Lutin lit maintenant ce que le serveur annonce sans JavaScript (titre, description, données structurées), dit franchement au modèle ce qui manque, et lui fait proposer de **copier-coller le texte** ou d'**enregistrer la page (Ctrl+S, ou imprimer en PDF) et de la joindre avec le trombone** : une pièce jointe se lit en entier. Les sites qui refusent les lectures automatiques (Reddit en fait partie) ne sont pas contournés.

**Chaque source web a son numéro (3.0).** Une recherche lit les premières pages et garde les passages qui répondent à la question, pas leurs premières lignes. La réponse les cite ainsi : **[1]**. Le numéro est un bouton qui ouvre, à côté du chat, mot pour mot ce que Lutin a lu, avec la phrase la plus proche surlignée. Si aucune phrase ne ressemble à ce que dit la réponse, ou si la page n'a jamais été ouverte, le panneau le dit. Sous la réponse, une carte par page ; quand la réponse n'en cite aucune, les pages lues sont listées comme telles. Le surlignage se fonde sur les mots communs aux deux phrases : il t'aide à comparer, il ne prouve rien. Rien n'est téléchargé de nouveau quand tu ouvres une source.

## Aperçu d'une page

L'outil `apercu_page` ouvre un fichier HTML du dossier de travail (ou une adresse de cette machine, `http://127.0.0.1:port/`) dans **Chrome, Edge ou Chromium déjà installé**, sans fenêtre, et le photographie (2 secondes environ). Tu vois la **capture dans la conversation** ; le modèle reçoit le **texte réellement affiché**, le titre et les **erreurs de la console JavaScript** (« Uncaught ReferenceError: demarrer is not defined (page.html:12) ») : il vérifie le rendu d'une page ou d'un script avant de dire « c'est bon ». Il ne voit pas l'image elle-même. Demande ton accord (accord automatique des commandes en mission) ; profil de navigateur temporaire jeté après ; aucune page distante.

## Addons : des fonctions facultatives, une par une

Les nouvelles fonctions arrivent sous forme d'**addons** : des modules facultatifs livrés avec Lutin, **désactivés tant que tu ne les actives pas** (Extensions › *Modules* > *Extensions facultatives*). Chacun a un guide d'installation (les étapes à suivre, les champs à remplir), une **vérification** qui doit réussir avant l'activation (les réglages sont bons, le service répond comme prévu) et un **flux** (`flux.json`) : la liste des appels que l'addon fait à un service (adresse, méthode, champs, réponse attendue). Le flux est de la donnée, pas du code : il peut changer sans toucher à Lutin.

- **Revérifié chaque jour.** Si un service change (nouvelle adresse, nouveau format), la vérification échoue et l'addon passe en *à réparer* au lieu de casser en silence.
- **Réparer avec l'aide de Lutin.** Le modèle lit la documentation du service et propose un flux corrigé ; tu vois la différence et tu acceptes (ou non). L'ancienne version est gardée et la version livrée revient en un clic. Rien n'est jamais appliqué tout seul.
- **Cloisonné.** Un addon ne peut joindre que les sites déclarés par son manifeste livré : un flux corrigé, même inspiré d'une page piégée, ne peut rien envoyer ailleurs. Les secrets (jetons) sont rangés à part, jamais renvoyés à la page ni écrits dans le journal.
- **Premier addon : le travail de fond.** Applique une consigne à tous les documents d'un dossier (PDF, Word, notes), l'un après l'autre, pendant des heures s'il le faut : en lecture seule, reprenable après un redémarrage, avec pause, un rapport, et un mode *régulier* qui ne traite que les nouveautés. Il cède la place aux conversations (le document en cours est refait plus tard), vérifie la mémoire et la place du PC avant chaque document et s'arrête après cinq erreurs de suite. Le dossier doit déjà être un de tes dossiers de travail.

## Longues conversations : la fiche de suivi

Un petit modèle local oublie une longue conversation, ou tourne en boucle (« on passe à l'action ? » - « oui » - il replanifie tout). Lutin garde le fil de toute longue conversation avec une **fiche de suivi** ([ADR 0019](adr/0019-one-memory-for-long-conversations.md)) : une courte fiche par conversation (objectif, décisions, plan, étape en cours, fait, questions ouvertes, fichiers touchés, dernières demandes), relue à chaque réponse. Elle démarre quand la conversation est à mi-chemin du moment où son début doit sortir de la fenêtre du modèle (une conversation courte est envoyée entière et n'en a pas besoin), et une mission en a une dès le départ. Le modèle la met à jour avec l'outil `suivi` et Lutin la remplit aussi tout seul (demandes, fichiers, et le scribe plus bas) : même un modèle qui oublie l'outil laisse une fiche utilisable. Tu peux la lire et la corriger (bouton **🧾 Fiche de suivi**). Un *oui* de ta part veut dire **exécute l'étape en cours** : pas de nouveau plan, pas de nouvelle question.

**Que devient le début de la conversation ?** C'est la fiche qui garde le fil : quand les messages prennent près de la moitié de la fenêtre de contexte (ou, plus tôt, l'essentiel de ce que les outils et les consignes leur laissent), les plus anciens **sortent en bloc**, assez loin pour que plusieurs échanges tiennent avant le retrait suivant (sans appel au modèle, jamais avant que le scribe les ait lus sauf fenêtre pleine), restent retrouvables avec « rappeler », et la jauge redescend. Le début de ce qui est envoyé au modèle ne change donc qu'à ces moments-là : Ollama garde son cache et ne relit pas tout à chaque réponse. **/compact** fait la même chose tout de suite. Les versions précédentes pouvaient aussi faire résumer le début par le modèle ; ce mode est retiré, et une conversation qui a déjà un résumé le garde en tête de ce que lit le modèle.

**Optimiser pour cette machine.** Dans Machines › Mémoire et limites, le réglage des cœurs essaie plusieurs nombres de cœurs avec ton modèle et propose celui qui écrit le plus vite sans monopoliser le processeur. Deux options à côté, désactivées par défaut : un **petit modèle pour les tâches annexes** (fiche de suivi, titres ; il faut la place pour deux modèles en mémoire) et la **réflexion seulement avant la première réponse** quand le modèle travaille avec des outils.

**Choisir la précision d'un modèle.** Un modèle existe en plusieurs précisions (4 bits, 8 bits, 16 bits). Le bouton **Précision** de chaque modèle de l'écran Modèles liste celles qu'Ollama propose, avec leur taille et ce que ta machine en pense. Le 4 bits (défaut) est petit et rapide mais perd en finesse, surtout sur les petits modèles et leurs appels d'outils ; le 8 bits est presque sans perte mais environ deux fois plus gros et plus lent. Sur processeur, la vitesse suit la taille du fichier.

**Comparer des modèles.** Coche ⚖ sur des modèles installés puis **Tester et comparer la sélection** : le banc complet tourne sur chacun, l'un après l'autre, et un tableau met vitesse, outils, code, français et consignes côte à côte. C'est un indicateur sur ta machine, pas un classement.

**Voir, corriger ou supprimer la fiche.** Dans le panneau **Cette conversation** (les outils de la conversation), sous sa fiche de suivi : **Voir ou modifier la fiche…** ouvre la fiche de CETTE conversation (même si ce n'est pas celle qui est ouverte) et te laisse la corriger ligne par ligne, et **Supprimer la fiche** l'efface après confirmation (elle se refait au fil de la conversation).

**Un plan aux étapes cochées.** La fiche garde aussi l'objectif, les contraintes, les livrables, les critères de réussite et les budgets du travail, et chaque étape du plan, chaque critère et chaque livrable se coche un par un : à faire, en cours, fait ou abandonné. Le modèle les coche (`suivi`, mode `cocher`, avec le numéro de la ligne ou un bout de son texte ; cocher une tâche de sa liste de tâches coche la même étape), tu peux les cocher toi-même, et un plan réécrit garde l'état des étapes qui n'ont pas changé. Le plan est gardé dans le fichier de la fiche : il survit à un redémarrage et à une coupure du contexte. Une mission part d'une fiche qui dit déjà son objectif et ses budgets. `GET /api/v1/conversations/{id}/plan` le lit comme une structure (`structure`), `PUT .../plan/structure` et `POST .../plan/check` le changent (droit configurateur). Ce qui est coché, c'est ce que quelqu'un a dit : ce n'est pas un verdict, et les compteurs d'avancement le disent.

**Rien n'est vraiment perdu.** Tous les mots ne restent pas dans la fenêtre du modèle, mais tout reste sur le disque : les messages qui sortent sont archivés (`donnees/archives/<conversation>.jsonl`), et l'outil `rappeler` (avec `ici=true` pour cette seule conversation) retrouve une décision, un nom ou un chiffre par mots-clés. Lutin dit au modèle qu'il peut le faire, et son index ne relit que les fichiers qui ont changé.

**Deux aides pour ne presque jamais perdre le fil.** (1) **Rappel automatique du fil** : avant chaque réponse, Lutin cherche dans *toute* la conversation (messages gardés et début archivé) les passages liés à ta demande et les place devant le modèle, sans qu'il ait à les demander. Un simple « oui » est complété par la dernière réponse et l'étape en cours. (2) **Le scribe** : toutes les trois réponses environ, une fois la réponse donnée (tu ne l'attends pas, et une nouvelle demande de ta part l'annule), un court appel séparé au modèle relit les derniers échanges et met la fiche à jour (nouvelles décisions, étape en cours, ce qui est fait, questions ouvertes). Il est contrôlé (clés connues, lignes courtes, pas de doublon, quatre lignes ajoutées au plus par section, le scribe ne retire jamais une décision) et se coupe dans les Réglages si ta machine est lente. Au-delà de 25 décisions, la fiche garde les cinq premières et les plus récentes ; quand elle est trop longue pour sa part de la fenêtre, l'objectif, l'étape en cours et les questions ouvertes passent en premier (docs/adr/0018).

**La première demande reste.** Quelle que soit la fenêtre, la première demande de la conversation n'est jamais retirée de ce que voit le modèle (raccourcie si elle est très longue), et elle reste mot pour mot en tête de la requête une fois le début de la conversation mis de côté. Le dernier échange garde aussi sa place : sur une petite fenêtre, la requête peut alors prendre jusqu'à 85 % de la fenêtre, le reste allant à la réponse. Dès que l'historique ne tient plus, le rappel automatique du fil se met en route, sans attendre un retrait. Le retrait et la fiche comptent ce que porte vraiment chaque requête (les outils envoyés et les consignes), et le rappel saute ce que le modèle voit encore. Sur une fenêtre de 8 192 jetons ou moins, quatre outils qu'un autre couvre (lire plusieurs fichiers, plusieurs remplacements, la liste des symboles, l'aperçu d'une page) ne sont pas proposés, pour laisser la place à la conversation. Sur 4 096 jetons ou moins, seul un noyau est proposé : lire, écrire, modifier, chercher, lancer une commande, rappeler et mémoriser. Lister un dossier, trouver un fichier ou calculer passe alors par une commande, un document s'écrit en Markdown, HTML ou CSV (ni PDF ni Word), et la liste de tâches et le web ne sont pas disponibles sur une telle fenêtre.

**Messages épinglés.** Le bouton 📌 sous un message le garde **toujours sous les yeux du modèle** : il n'est jamais retiré quand le contexte est réduit, et le retrait du début le laisse tel quel. Huit au plus par conversation, et seulement dans la limite d'un quart de la fenêtre (un énorme message épinglé étoufferait sinon le reste). Pratique pour une règle (« ne jamais toucher à la production »), un nom, une contrainte.

**Recherche par le sens (facultative).** La recherche par mots ne trouve pas « détention » quand tu écris « prison ». Dans Mémoire › Documents et recherche, *Recherche par le sens* utilise un petit modèle d'embeddings d'Ollama (`nomic-embed-text`, environ 270 Mo, installable d'un clic depuis la page) : chaque passage devient un vecteur, et le rappel du fil fusionne les deux classements (mots et sens). Désactivée par défaut ; sans le modèle ou si Ollama ne répond pas, Lutin retombe sur les mots sans erreur. Les vecteurs sont gardés sur le disque (`donnees/embeddings/<conversation>.json`, supprimés avec la conversation) et la vectorisation est bornée en temps à chaque réponse.

**Détecteur de boucle.** Si le modèle refait le *même appel d'outil* (même outil, mêmes arguments), le troisième n'est plus exécuté : on lui dit de passer à autre chose, et au cinquième la réponse s'arrête. S'il répète sa *réponse précédente presque mot pour mot* (le même plan, la même demande de confirmation), Lutin le signale et, à ta demande suivante, ordonne au modèle d'exécuter l'étape en cours au lieu de replanifier.

Garde-fous : la fiche est bornée (lignes par section, longueur des lignes, 10 % au plus de la fenêtre de contexte par défaut, réglable de 5 à 25 % dans Mémoire › Documents et recherche ; la page avertit aux sept dixièmes de ce plafond) : elle ne peut ni grossir ni ralentir chaque réponse ; elle est placée juste avant ta dernière question, donc le début de la conversation reste identique et Ollama le garde en cache ; elle est rangée dans `donnees/suivis/<conversation>.md`, supprimée avec la conversation, et les fiches orphelines sont nettoyées.

## Mettre à jour depuis la page et l'icône

**Mettre à jour maintenant** (la bannière, Réglages › Général › Version de Lutin, ou le menu du clic droit de l'icône) télécharge et installe la nouvelle version, redémarre Lutin et recharge la page. La ligne de commande reste disponible : `lutin update` (avec `--app` pour Lutin seul). Dans Docker, on met à jour en récupérant l'image.

## Où est quoi : douze espaces, des rubriques regroupées

Douze espaces dans la colonne de gauche : **Chat**, **Carte** (le projet en graphe), **Projets** (les dossiers où Lutin travaille), **Créations** (les documents, pages, schémas et codes faits dans le chat), **Mémoire** (mémoires, à valider, consignes, documents et recherche, vérifier et transférer, apprentissage), **Agents** (en cours, objectifs, missions, équipe), **Automatisations** (vue d'ensemble, tâches planifiées, recettes, notifications), **Modèles** (recommandés, installés, recherche, moteurs, mesures), **Machines** (état et santé, mémoire et limites, machines appairées, prêt, appareils et accès, API), **Extensions** (boutique, skills, connecteurs, extensions, prompts enregistrés), **Journal** (ce qui s'est passé, et ce qui est sorti de cette machine) et **Réglages**. La barre du haut dit ce qui sert (le projet, local ou non, hors ligne strict) et rassemble dans une seule file tout ce qui attend ton accord. Sur un téléphone, quatre espaces restent en bas et les autres sont sous « Plus ». Les adresses de la 2.2 ouvrent toujours le bon endroit. Installé comme application (menu du navigateur, « Installer »), Lutin dit quand il est arrêté et se rouvre tout seul, là où tu étais, dès qu'il tourne de nouveau. Les écrans qui ont un menu à gauche regroupent leurs rubriques sous des titres : les Réglages ont *Au quotidien* (Général, Recherche web, Outils), *Sécurité et données* (Sécurité, Données) et *Pour aller plus loin* (Diagnostic, Avancé) ; ce qui parle de la mémoire, de la machine ou des skills se règle dans Mémoire, Machines et Extensions. L'écran et la rubrique sont gardés dans l'adresse ; sur un téléphone, la liste des rubriques vient d'abord. Ctrl+K ouvre une palette pour aller à n'importe laquelle.

**Ce qui s'est passé (3.0).** Le **Journal** commence par une chronologie : les réponses, les agents, les tâches planifiées, les fichiers modifiés et les commandes lancées, et ce qui est sorti de la machine, chacun dans sa voie, sur une heure, six, un jour ou une semaine ; ou la même chose en liste. Un bloc s'ouvre sur ce qu'il contient et mène à sa conversation ou à sa place. Elle lit ce que Lutin garde déjà, jamais le texte d'un message. Viennent ensuite chaque envoi avec le texte exact qui est parti, ce que chaque projet laisse sortir, et le budget des services en ligne.

## Dossier des modèles d'Ollama

Réglages › Données › Fichiers et emplacements › **Changer…** analyse le dossier choisi (réseau ou local, débit d'écriture mesuré, place libre), règle `OLLAMA_MODELS` (variable utilisateur sous Windows) et la configuration de Lutin, peut **copier** les modèles déjà téléchargés (vérifié ; l'ancien dossier n'est jamais supprimé) et **redémarre Ollama** pour appliquer. C'est Ollama seul qui décide où il lit ses modèles : un dossier réseau marche, mais chaque chargement relit le modèle par le réseau (des minutes pour 17 Go en gigabit) et Ollama échoue si le NAS est éteint. Préfère `\\serveur\partage\dossier` à une lettre de lecteur mappée.

## Modèles : adéquation, familles, place disque

Dans l'écran Modèles chaque modèle porte une pastille pour **ta machine** : *Très adapté*, *Adapté*, *Limite* (tient à peine, conversation courte, ou en partie sur le processeur) ou *Trop gros* (survole pour la raison, avec la mémoire demandée). Chaque famille a une phrase d'explication (par exemple pourquoi Qwen 3.8 existe à côté de Qwen 3 : plus récent et meilleur, mais une seule grande taille). Une jauge montre la place libre du disque qui porte les modèles, et un modèle qui n'y tiendrait pas est signalé avant le téléchargement.

## Emplacements : où est tout

Réglages › Données › **Fichiers et emplacements** liste chaque dossier utilisé par Lutin (programme, configuration, données, mémoire, cache, modèles d'Ollama, dossiers de travail) avec sa taille et la place libre de son disque. Le **dossier des modèles d'Ollama** s'y change (les modèles déjà téléchargés ne sont pas déplacés).

## Dossiers de travail : ce que Lutin a trouvé

**Skills tierces** (Extensions › Skills). Cherche des skills publiées sur GitHub (le format ouvert `SKILL.md`, lu aussi par Claude, Codex, Cursor…) dans les dépôts que tu coches — `anthropics/skills`, `alirezarezvani/claude-skills` et `vercel-labs/skills` au départ, plus ceux que tu ajoutes. Chaque fiche montre la licence, un poids estimé en jetons (un petit modèle se perd dans une longue skill), les scripts, et une **analyse de sécurité** des textes et scripts (installation par pipe vers un shell, instructions encodées ou cachées, caractères invisibles, lecture de secrets, envois de données). Une skill dangereuse demande une confirmation explicite, une licence absente aussi. L'installation copie le dossier dans `.claude/skills/` du dossier de travail choisi : rien ne s'exécute, les liens symboliques et chemins douteux ne sont jamais copiés, un dossier existant n'est jamais écrasé, et Lutin ne met à jour ou ne retire que ce qu'il a installé lui-même. Les scripts d'une skill ne tournent jamais sans ton accord, commande par commande. Un **compte GitHub** (Réglages › Général, facultatif) lève la limite de GitHub de 60 à 5 000 requêtes par heure pour toute l'application (versions des moteurs, mise à jour de Lutin, skills) ; le jeton n'est envoyé qu'à api.github.com et n'est jamais réaffiché.

Après l'ajout d'un dossier, Lutin dit ce qu'il y a trouvé et utilise (fichiers, CLAUDE.md, `skills/`, `.claude/`, copies de conversations). Si le dossier est **un ancien assistant** (conversations dans `donnees/`, notes dans `memoire/`), un bouton *Reprendre ses données…* les importe : ajouter un dossier permet seulement à Lutin d'y travailler, il ne copie pas tout seul les anciennes conversations. **Retirer** demande confirmation et peut aussi supprimer les copies de conversations posées par Lutin dans ce dossier ; tes propres fichiers ne sont jamais supprimés.

## Moteurs de modèles

Lutin discute avec un moteur de modèles. Ils se règlent dans **Modèles › Moteurs** : **Ollama** (par défaut), **llama.cpp** et **n'importe quel serveur compatible OpenAI**. Tout ce que Lutin demande à un moteur (discuter en flux avec les outils, répond-il, ce qu'un modèle sait faire, mémoire prise) passe par une interface commune : un autre moteur (llama.cpp server, LM Studio, vLLM… par leur interface compatible OpenAI) peut donc prendre la place d'Ollama sans toucher aux conversations, aux outils, à la mémoire, aux missions ni aux connecteurs MCP. Le choix est dans **Modèles › Moteurs** ; les réglages de la mémoire des longues conversations sont dans l'onglet **Mémoire**.

| Moteur | Forces | Faiblesses |
|---|---|---|
| **Ollama** | Le plus simple : un clic par modèle depuis sa bibliothèque, plusieurs modèles gardés prêts, se décharge tout seul ; Lutin sait le régler et le mesurer. | Un peu moins rapide que llama.cpp (surtout avec les modèles à experts), les nouveaux modèles et optimisations arrivent plus tard, un service de plus en arrière-plan. |
| **llama.cpp** (`llama-server`) | Le moteur sur lequel Ollama est construit, utilisé directement : de quelques % à une vingtaine de % plus rapide à l'écriture d'après des mesures publiques (à vérifier sur ta machine), les nouveaux modèles en premier, tous les réglages accessibles, un seul programme léger. | Un seul modèle à la fois (rechargé quand tu changes), les modèles sont des fichiers GGUF à choisir (quantification), un premier chargement plus long. |
| **Serveur compatible OpenAI** (LM Studio, Colibri, ExLlamaV3, Strata…) | Universel : n'importe quel serveur de ce genre, sur cette machine ou sur le réseau. | Lutin n'installe, ne démarre et ne met à jour que Colibri, LM Studio et ExLlamaV3 (les autres, tu les lances toi-même ; ExLlamaV3 a en plus un explorateur de modèles : catalogue Hugging Face, quantifications, mises à jour) ; selon le serveur, les appels d'outils ou les images peuvent ne pas fonctionner. La liste ne propose que ce qui peut tourner sur cette machine (système, Docker, carte graphique). |

**Ce que la page propose dépend du moteur et de ton installation** : seul ce qui est possible est montré, avec la raison du reste (Docker, système, mode hors ligne…).
- *Installer / désinstaller / réinstaller* : Ollama sous Windows (installateur officiel, signature vérifiée, sans droits administrateur ; tes modèles sont gardés) ; llama.cpp partout sauf sous Docker (Lutin télécharge le programme officiel adapté à la machine : CUDA pour une carte NVIDIA, Vulkan pour les autres cartes, processeur sinon, Metal sur Mac ; il est rangé dans le dossier de données de Lutin, sans droits administrateur, empreinte vérifiée). Sous Linux et Mac, l'installation d'Ollama demande les droits administrateur : la page donne la commande à lancer.
- *Modèles* : Ollama garde sa bibliothèque (l'écran Modèles). Avec llama.cpp, l'écran Modèles liste les modèles GGUF, permet de chercher sur Hugging Face, de choisir un fichier (quantification : Q4_K_M est un bon équilibre) et de le télécharger, de l'utiliser ou de le supprimer. Avec un serveur externe, le serveur gère ses modèles et ils apparaissent simplement dans la liste.
- *Démarrage* : llama.cpp démarre tout seul, avec le modèle et la taille de contexte choisis, quand tu discutes (et redémarre si tu changes de modèle). Donne-lui une adresse pour te connecter à un `llama-server` déjà lancé (par exemple dans un autre conteneur).
- *Trouver le meilleur réglage* (2.1, llama.cpp géré par Lutin, un modèle « à experts » comme Qwen3 30B-A3B) : sous les réglages avancés, Lutin lance le modèle avec quelques placements de ses experts (son placement par défaut, ton réglage actuel, puis les experts de toutes, des trois quarts, de la moitié et du quart des couches sur le processeur), mesure chacun deux fois et propose le plus rapide quand il bat ton réglage d'au moins 5 %. La descente s'arrête au premier placement qui ne démarre pas ou qui est plus lent. Pendant la recherche (quelques minutes, qu'on peut arrêter) les réponses sont refusées avec un message ; rien ne change tant que tu ne cliques pas sur *Appliquer*. Pas pour un modèle dense (llama.cpp le place déjà avec `--fit`), un serveur externe ni le mode routeur.
- *Optimiser (5 min)* (3.0, llama.cpp géré par Lutin ; Modèles › le plan d'un modèle) : Lutin essaie quelques réglages de llama.cpp sur ce modèle (combien il lit à la fois, deviner les mots d'avance quand le modèle le permet), chronomètre la lecture et l'écriture de chacun, et ne propose que ce qui va vraiment plus vite. Les réponses sont refusées avec un message pendant ce temps, et rien ne change tant que tu n'appliques pas. La mémoire libre au plus serré pendant une mesure est affichée aussi.
- *Jusqu'où il suit* (3.0 ; Modèles › un modèle) : Lutin cache trois codes dans des textes de plus en plus longs et regarde si le modèle les retrouve, puis lui pose quelques problèmes avec et sans réflexion. Il peut ensuite garder les conversations de ce modèle sous la longueur qu'il suit vraiment, et allumer ou couper la réflexion par défaut.
- Changer de moteur retient le modèle que tu utilisais avec chacun.
- *Quand le moteur ne répond pas* : une demande refusée avant tout travail (connexion refusée, « trop de demandes », « revenez plus tard ») est renvoyée après une courte pause qui grandit, trois fois au plus en vingt secondes ; la page le dit, et Arrêter coupe l'attente. Une demande que le moteur a pu commencer (délai dépassé, réponse coupée au milieu) n'est jamais renvoyée d'elle-même.
- *Moteurs de repli* (Machines › Mémoire et limites, vide par défaut) : des lignes « moteur:modèle » dans l'ordre. Quand le moteur reste injoignable, le suivant de ta liste répond à cette demande, et la page dit lequel. Un moteur non configuré est écarté, de même qu'un moteur distant en mode hors ligne strict ; un moteur que tu n'as ni choisi ni listé n'est jamais utilisé.

- *Modèles des tâches annexes* (Réglages › Général, vide par défaut) : un modèle plus petit ou local pour la fiche de suivi, les titres et résumés, la requête web, les images, et les travaux qui utiliseront un modèle (consolidation de la mémoire, curation, jugement, classement, extraction). Un nom seul est un modèle du moteur utilisé ; « moteur:modèle » désigne un autre moteur, local quand le moteur principal est distant. Le modèle utilisé répond quand l'autre n'est pas installé, que son moteur n'est pas configuré, que c'est un moteur distant en mode hors ligne strict (aucun appel annexe ne sort de la machine) ou qu'il échoue.
- *Appels d'outils contraints* (Réglages › Outils, expérimental, désactivé par défaut) : avec llama.cpp sur cette machine, les outils sont décrits au modèle dans sa consigne et une grammaire ne lui laisse écrire que l'appel d'un des outils proposés dans cette demande (avec les bons noms et types d'arguments), ou une réponse en texte. C'est pour les petits modèles qui ratent leur gabarit ; la grammaire garantit la forme d'un appel, jamais son sens, et les approbations ne changent pas. Mesure-le avec le banc (Modèles › Mesures, ou `lutin bench --capabilities`) avant de le garder. Si llama.cpp refuse la grammaire, Lutin le dit et répond sans elle.

### Mesurer chaque moteur sur ta machine

**Modèles › Mesures** liste chaque moteur actif (Ollama, llama.cpp, Colibri, LM Studio, tout serveur compatible OpenAI) avec un bouton *Mesurer* et un modèle au choix. Lutin charge le modèle, écrit un court texte et note la vitesse (mots par seconde), le délai du premier mot, le chargement et la mémoire prise. Le tableau classe la dernière mesure réussie de chaque moteur et modèle, la plus rapide d'abord. Il compare des modèles différents : pour départager deux moteurs, mesure-les avec le même modèle (ou un modèle de même taille). Rien n'est démarré à ta place, et rien n'est mesuré pendant une réponse.

## Modèles en ligne, avec ta clé (3.0)

Le modèle de ta machine répond en premier, sauf si tu en décides autrement. Avec une clé à toi (Modèles › En ligne), Lutin peut **proposer** un modèle en ligne sous une réponse, et rien ne part sans ton accord : le projet garde ses textes ici tant que tu n'autorises pas un endroit, le coût maximal d'une demande est affiché avant l'envoi, et rien ne part au-delà du budget du mois ([PRIVACY.fr.md](PRIVACY.fr.md)).

- **Où répondre** se choisit une fois pour toutes les conversations (Modèles › En ligne) : *seulement cette machine* (rien ne part vers un modèle en ligne, quoi qu'un projet autorise, tâches et agents compris), *cette machine d'abord* (d'origine), *en ligne d'abord* (ton modèle local prend le relais quand le modèle en ligne ne peut pas répondre, et Lutin dit pourquoi), ou *seulement en ligne* (aucun modèle n'est chargé ici pour tes conversations). Aucun de ces choix n'ouvre un projet ni ne relève le budget. Les tâches planifiées, les missions et les agents gardent le modèle que tu leur as donné.
- **Pour un seul message** : le bouton nuage à côté du champ envoie le prochain message en ligne, ou le garde ici quand la conversation est en ligne, puis revient au repos. **Sur chaque réponse**, *Refaire en ligne* repose la même demande ; sur une réponse plus ancienne, cela se fait dans une branche, et rien de ce qui a été dit depuis n'est perdu.
- **Quand proposer** se choisit : jamais, seulement si la réponse locale est vide ou redemandée, aussi pour le code et la réflexion, ou pour tout ce qui est difficile. Le modèle ne se note pas lui-même : Lutin regarde la réponse (vide, redemandée), les essais que ton modèle a réussis sur cette machine et, sans mesure, sa taille.
- **Préparer la demande** : un modèle local écrit un texte court qui se suffit à lui-même ; tu le relis, tu le corriges, et seul ce texte part, pas la conversation.
- **Les longs documents restent ici** : le modèle local lit le document en entier et recopie les passages utiles ; un passage n'est gardé que s'il est dans le fichier mot pour mot. Le document lui-même ne part pas.
- **Faire relire les réponses difficiles par le modèle local** (désactivé par défaut) : après du code ou un raisonnement, il dit en un mot, trois fois, si la réponse est juste ; s'il doute, un modèle en ligne est proposé. C'est un indice, pas une preuve : un petit modèle se croit souvent juste.

## Trouver de nouveaux modèles

L'écran Modèles a trois façons de suivre ce qui sort, sans attendre une nouvelle version de Lutin :

- **Chercher des mises à jour** compare tes modèles installés avec leur dernière version dans le registre d'Ollama.
- **Chercher de meilleurs modèles** lit le catalogue que Lutin garde en ligne (vérifié une fois par jour) et propose de meilleurs choix pour ta machine. Ce catalogue est une sélection écrite à la main, avec une note par rôle : il suit les nouveautés seulement quand quelqu'un les y ajoute (une vérification hebdomadaire signale aussi les modèles disparus du registre).
- **Bibliothèque d'Ollama** liste ce que montre ollama.com (récents ou populaires, avec une recherche) : nom, description, capacités (tools, vision, thinking) et tailles disponibles, avec un bouton **Installer** par taille. Rien n'est installé sans ton clic, et si le site change ou ne répond pas, la liste le dit et tu peux toujours installer un modèle par son nom. Tu peux filtrer par usage (agent qui appelle des outils, code, vision, réflexion, recherche dans tes documents), par famille (qwen, llama, gemma…) ou ne garder que les légers (4 milliards ou moins). Chaque taille dit si elle tient sur **ta** machine (🟢 tient · 🟠 limite · 🔴 trop gros : une estimation d'après la taille, en Q4), ce qui est trop gros peut être masqué, et chaque modèle a un lien vers sa page sur ollama.com.
- **Anciens modèles** : quand le catalogue dit qu'un modèle est remplacé par un autre que tu as installé, l'écran Modèles propose de supprimer l'ancien pour libérer la place (jamais sans ton clic).

## Réglages des outils : ce que l'assistant peut utiliser, et ses limites

**Réglages › Outils** (aussi trouvable avec la recherche d'en haut, Ctrl+K) :

- **Couper n'importe quel outil de base** (commandes, écriture, modification, documents, web, calcul, symboles…) : l'assistant n'essaie plus de s'en servir. Moins d'outils, c'est aussi des réponses plus rapides et plus sûres avec un petit modèle. Les accords demandés avant d'écrire ou de lancer une commande ne changent pas.
- **Exécuteur de commandes** : durée maximale d'une commande (de 10 s à 1 h, 240 s par défaut) et quantité de sortie gardée (2 000 à 60 000 caractères).
- **Commandes lancées sans demander** : ajoute des commandes *sûres*, une par ligne (par exemple `git fetch`, `pytest -q`). Elles sont strictement validées : pas d'enchaînement, pas de chemin hors du projet, pas de programme qui efface, installe, télécharge ou ouvre un shell. Les lectures d'origine (`git status`, `ls`…) restent.
- **Lecture et recherche dans les fichiers** : taille d'une lecture, durée d'une recherche, et dossiers que les outils ne parcourent jamais (en plus de `.git`, `node_modules`…).

## La boutique : skills et connecteurs

**Extensions › Boutique** est l'endroit où tu donnes de nouvelles capacités à ton modèle. Deux côtés, gardés dans l'adresse (`#/extensions/store`, `#/extensions/store/connectors`).

- **Skills.** Les thèmes (développement, documents et bureautique, rédaction, données, recherche et web, design, productivité, skills et agents) sont des recherches prêtes : un clic cherche dans les sources que tu as réglées (voir *Skills tierces* plus haut), et une sélection de skills du dépôt d'Anthropic est montrée sans rien lire sur le réseau. Une carte donne le nom, la provenance, la description, la taille et la présence de scripts. *Examiner et installer* ouvre le même examen qu'Extensions › Skills : ce que l'analyse a trouvé, la licence, chaque risque accepté à part, un second appui pour copier, puis la copie attend en quarantaine que tu la valides. Rien n'est lu sur GitHub avant que tu cherches ou ouvres une skill.
- **Connecteurs.** Les serveurs prêts à brancher en cartes : une recherche, une catégorie (fichiers, développement, web et navigateur, données, notes…), une marque *Populaire* sur ceux par lesquels la plupart commencent, une marque *Service en ligne* sur ceux qui parlent à un service sur internet, ce que chacun demande (un dossier, un jeton…) et un lien vers sa publication. Le configurer demande ses valeurs, l'essaie, et n'autorise d'abord que ses outils en lecture seule. Le catalogue compte les serveurs officiels (fichiers, git, pages web, mémoire, heure, raisonnement pas à pas, SQLite) et les plus utilisés avec ton propre jeton ou dossier : GitHub (adresse en lecture seule), Playwright et Chrome DevTools (un navigateur), Context7 (documentation de bibliothèques), Brave Search, Notion, Obsidian, Figma, classeurs Excel, DuckDB, PostgreSQL (mode restreint), Wikipédia et arXiv, en plus de Home Assistant et n8n. Chacun est épinglé à une version exacte du paquet que publie son éditeur ; un jeton est gardé comme variable d'environnement ou en-tête du connecteur, jamais mis sur une ligne de commande, et jamais réaffiché.

**Trouver des skills : l'annuaire.** Le côté skills cherche par défaut dans l'annuaire public [skills.sh](https://skills.sh), qui classe les skills publiées sur GitHub selon le nombre de fois où elles ont été installées (le nombre est affiché sur chaque carte). Un choix au-dessus de la recherche dit où elle va (l'annuaire, ou tes propres sources), et la ligne dessous dit ce qui est envoyé : les mots que tu as tapés, à skills.sh, et rien d'autre (ni ton compte GitHub, ni fichier, ni conversation) ; rien n'est contacté avant que tu cherches (voir [PRIVACY.fr.md](PRIVACY.fr.md)). L'annuaire ne fait que nommer une skill et son dépôt. Rien n'est installé depuis lui : si le dépôt n'est pas une de tes sources, la carte le dit et son bouton indique *Ajouter la source et examiner* ; un clic ajoute le dépôt à tes sources (tu peux le retirer dans Extensions › Skills), Lutin y retrouve la skill et ouvre l'examen habituel, avec la même analyse, les mêmes risques à accepter un par un, la même seconde pression et la même quarantaine. Si la skill n'est plus dans son dépôt, la source ajoutée pour elle est retirée. Choisir *Mes sources* cherche dans les dépôts que tu as réglés, comme avant.

**Le modèle peut te poser ses questions dans un formulaire.** Quand il lui faut plusieurs réponses qu'il ne peut pas trouver seul (valider des propositions, choisir entre des options, quelques précisions), le modèle peut appeler l'outil *Poser des questions* (`demander`) avec jusqu'à 8 questions : un choix, plusieurs choix, une ligne de texte, un texte plus long, ou oui/non. Un choix accepte toujours ta propre réponse (*Autre…*), et la réponse que le modèle recommande est déjà cochée. Le tour s'arrête là, pour que le modèle ne devine pas ; le formulaire s'affiche au-dessus de la zone de message, une question obligatoire laissée vide est signalée, Ctrl+Entrée envoie et Échap le ferme. Tes réponses partent au modèle comme ton prochain message, en texte brut (« Réponses au formulaire … » puis une ligne par question), pour que tous les modèles les lisent de la même façon. Écrire un message à la place, ou fermer le formulaire, l'abandonne. Tout ce que le modèle a écrit s'affiche en texte, jamais comme du balisage. L'outil n'est pas proposé pendant une mission (personne n'est là pour répondre) ni sur une fenêtre de 4 096 jetons, et tu peux le désactiver en écrivant `demander` dans le réglage *Outils coupés*. Par exemple : « pose-moi les questions pour valider les ADR », « teste mon niveau d'anglais », « interroge-moi sur Docker ». Le modèle a pour consigne de demander ainsi dès qu'il a des questions pour toi (préciser, choisir, valider, tester un niveau, un quiz). **Les questions écrites dans la réponse deviennent aussi un formulaire.** Beaucoup de modèles écrivent leurs questions au lieu d'appeler l'outil, et le mode *Discussion* (ou une fenêtre de 4 096 jetons) n'envoie aucun outil : là, le modèle a pour consigne de mettre ses questions à la fin de sa réponse, numérotées, avec les choix sous chacune (a), b), c)). Quand une réponse se termine par un tel bloc (deux questions ou plus, ou une seule avec au moins deux choix), Lutin le montre en formulaire sous la réponse : une question avec des choix devient un choix unique, ou des cases à cocher quand elle dit « plusieurs réponses possibles », une question sans choix une ligne de texte. La réponse reste telle qu'elle est écrite, chaque question peut rester vide, et une note dit que les questions viennent de la réponse. Un texte qui pose des questions et y répond (une FAQ), un « Veux-tu que je continue ? » seul, ou des questions suivies d'un autre texte ne sont pas repris.

**Le modèle peut suggérer un connecteur.** Quand une tâche demande quelque chose que Lutin sait brancher (tes tickets GitHub, une base de données, tes notes…), le modèle peut appeler l'outil *Suggérer un connecteur* (`suggerer_connecteur`) avec l'identifiant d'un connecteur du catalogue et une phrase qui dit pourquoi. Rien n'est installé et rien n'est contacté : le chat montre une carte (nom, ce que c'est, ce qu'il demande, la raison du modèle en texte brut) avec un bouton qui ouvre la mise en place habituelle de ce connecteur dans la boutique, où tu donnes les valeurs, Lutin l'essaie et n'autorise d'abord que ses outils en lecture seule. La carte n'apparaît que pour un connecteur qui existe dans le catalogue et n'est pas encore branché ; le modèle est prévenu que rien n'a été installé et de ne pas dire le contraire ; un même connecteur n'est suggéré qu'une fois par tour. L'outil n'est pas envoyé sur une fenêtre de 8 192 jetons ou moins (sa définition fait environ 130 jetons), ni dans les modes discussion et recherche, et tu peux le désactiver en écrivant `suggerer_connecteur` dans le réglage *Outils coupés*.

**Traduire une description.** La description d'une skill est le plus souvent en anglais. Quand elle n'est pas dans la langue de l'interface, sa carte a un bouton *Traduire*. Si ton navigateur a son propre traducteur (Chrome et Edge 138 ou plus sur ordinateur, sur `localhost` ou en https), le texte est traduit sur ton appareil, tout de suite, et ne part nulle part ; la première fois, le navigateur peut récupérer un pack de langue. Sinon le bouton dit *Traduire avec le modèle* et ne sollicite le modèle des petites tâches que si tu appuies (le texte lui est alors envoyé, et la page le dit). Le texte porte aussi sa langue (`lang`) : un navigateur qui traduit les pages peut le proposer seul. L'original revient en un clic.

La page des skills tierces des Réglages et l'onglet Connecteurs continuent de gérer ce qui est déjà installé et renvoient vers la boutique.

## Connecteurs MCP

Un connecteur branche un serveur d'outils (Home Assistant, GitHub, fichiers…) sur l'assistant, depuis **Extensions › Connecteurs**. C'est un programme que Lutin lance (commande) ou une adresse qu'il appelle (https). Seule la machine elle-même, ou un administrateur déclaré, peut en ajouter : c'est lancer un programme.

Le **catalogue** sous la liste propose des serveurs connus (Fichiers, Pages web, Git, Heure, Mémoire en graphe, Raisonnement pas à pas, SQLite, Home Assistant, n8n) à un clic : chacun est lancé à une version exacte, ses valeurs sont contrôlées, il est essayé tout de suite et retiré s'il ne répond pas, et seuls ses outils de lecture sont autorisés d'emblée.

- **Aucun outil n'est donné au modèle tant que tu ne l'as pas coché**, outil par outil.
- **Lecture seule par défaut** : un outil qui peut modifier quelque chose n'est pas proposé tant que « lecture seule » est cochée, et même alors il demande ton accord à **chaque** appel (jamais automatique) et s'inscrit au journal des actions.
- Ce qui revient des outils est traité comme du contenu web : jamais affiché brut, jamais obéi, et l'accord automatique est suspendu pour la suite de la demande.
- « Essayer le serveur de démonstration » ajoute un petit serveur fourni avec Lutin (l'heure, une addition, et un outil qui écrit une note), pour voir comment ça marche sans rien installer.
- **Clés d'accès** : à l'ajout d'un connecteur (ou plus tard, avec *Remplacer les clés*), on peut donner des jetons sous forme de variables d'environnement (`NOM=valeur`, pour un programme que Lutin lance) ou d'en-têtes HTTP (`Authorization: Bearer …`, pour un serveur joint par adresse). Elles restent sur la machine et ne sont jamais réaffichées ; seuls leurs noms le sont.
- **Modèles** : une liste déroulante préremplit des connecteurs courants (fichiers d'un dossier, pages web, mémoire, git, heure, réflexion pas à pas). Rien ne s'exécute avant le clic sur *Ajouter* ; ils demandent Node.js (`npx`) ou uv (`uvx`) sur la machine, et Lutin ne les a pas testés lui-même.
- **Arrêter** coupe tout de suite un appel de connecteur, même bloqué, et prévient le serveur que la demande est annulée ; un programme lancé par Lutin s'arrête avec ses sous-processus quand le connecteur est fermé ou que Lutin s'arrête.
- **Pas encore géré** : les ressources et prompts MCP (seulement les outils), la connexion OAuth et l'ancien transport SSE.

## Options de la conversation et modèle

Tout se choisit dans la boîte du message : **Joindre**, **« / »** (commandes et prompts enregistrés), le **mode**, les **outils** (web, réflexion, plan d'abord, essai à blanc, et ce que Lutin fait **sans demander** : fichiers, commandes) et le **modèle**, avec la longueur maximale des réponses. Le bouton des outils montre en petits dessins ce qui est activé ; ce qui se fait sans demander est aussi écrit au-dessus du champ. Ces options sont **propres à la conversation ouverte**. Changer de conversation retrouve ses réglages ; une nouvelle conversation repart avec **Fichiers auto** et **Commandes auto décochés** (ils ne sont jamais un réglage général). Une case cochée ou décochée pendant une réponse compte dès l'outil suivant. Les noms : *Fichiers auto* (« Modifier des fichiers ») accepte tout seul les écritures de fichiers ; *Commandes auto* (« Lancer des commandes ») accepte tout seul les commandes lancées et la génération d'images (les lectures simples ne demandaient déjà rien). Une lecture web dans la demande en cours suspend l'accord automatique jusqu'à la fin de cette demande. Dans le terminal de la page : `/fichiers on|off`, `/commandes on|off`.

Le **modèle** est un choix commun à toutes les conversations : il se règle sous le champ de message, à côté du bouton d'envoi. Sa pastille est pleine quand le modèle est en mémoire. Un style (ci-dessous) peut donner à une conversation un modèle à elle.

### Le style des réponses

En bas du menu du **mode**, **Style des réponses** change la façon de répondre d'une conversation, et d'elle seule. Cinq sont prêts (court, pas à pas, rigoureux, créatif, critique) ; tu peux aussi écrire le tien : une **consigne**, un **modèle**, le **temps de réflexion** (pour les modèles qui ont des niveaux) et les **réglages fins** (température, Top P, Top K, Min P, pénalités, DRY et XTC avec llama.cpp, graine, textes qui terminent la réponse). Une case vide veut dire la valeur conseillée pour le modèle. **Garder ce style** lui donne un nom : tu le retrouves dans toutes tes conversations, et il part dans tes sauvegardes. Chaque conversation a sa propre copie : changer ou supprimer un style ne change jamais les réponses d'une conversation plus ancienne. Un style ne donne aucun droit : ni outil, ni accord.

## Modes

Le **mode**, dans les options de la conversation (ou `/mode` dans la conversation), change ce que Lutin peut faire et sa façon de faire. Toute modification de fichier et toute commande demandent ton accord dans tous les modes.

| Mode | Outils | Quand |
|---|---|---|
| **Polyvalent** (par défaut) | lire, chercher, modifier, commandes, web, notes | questions de tous les jours, rédaction, analyse, un peu de code |
| **Travail** | tout, y compris les symboles de code | comprendre, modifier et tester les fichiers d'un dossier |
| **Écriture** | pas de commandes ; tes documents et anciennes conversations sont rappelés automatiquement | rédiger, reformuler, chercher dans tes documents |
| **Recherche** | lecture seule : lire, chercher, web ; rappels activés | lire et recouper fichiers, PDF et notes, répondre avec les sources, ne rien changer |
| **Discussion** | aucun outil | simple conversation, la plus rapide |

## Accès et appareils

Machines › **Appareils et accès** réunit qui peut utiliser Lutin (le niveau), le code PIN avec un **QR code** pour connecter un téléphone en le scannant, et la liste des appareils connectés (avec *Révoquer*). Un changement de niveau qui demande un redémarrage affiche un bandeau avec un bouton *Redémarrer* quand Lutin peut le faire lui-même (commande `lutin` ou Docker), et dit quoi faire sinon. Détails : [SECURITY.fr.md](SECURITY.fr.md).

**Administration à distance.** Par défaut, supprimer un fichier créé ou ajouter un dossier de travail, une extension, un connecteur MCP ou un moteur ne se fait que depuis la machine où Lutin tourne. Si tu te connectes depuis un autre ordinateur ou un téléphone, active **Accès > Administration à distance** (depuis la machine elle-même, ou avec `lutin security --remote-admin on`) : tout appareil déjà admis (appairé avec un code, ou utilisateur du proxy) peut alors configurer depuis la page. Le niveau d'accès lui-même ne se change toujours que depuis la machine. Sous Docker, l'équivalent est la variable `LUTIN_ADMIN_TOUS=1`.

**Centre API et point d'accès compatible OpenAI.** Machines › **API** montre où Lutin écoute (adresse et port), le niveau d'accès, comment un appelant se connecte, les appareils appairés (qui peut écrire, qui lit seulement), les jetons et la santé du moteur ; chaque ligne dit où se change le réglage. On y trouve aussi le *point d'accès compatible OpenAI*, **désactivé par défaut** : une fois activé (depuis une session qui peut configurer Lutin, après avoir confirmé qu'un programme qui a un jeton peut utiliser les modèles de cette machine), les programmes qui parlent le protocole d'OpenAI (éditeurs, scripts) peuvent appeler `POST /v1/chat/completions` et `GET /v1/models` à l'adresse que Lutin a déjà, avec le même niveau d'accès. Ils se connectent avec un **jeton** fait sur cette page (un nom et 1 à 365 jours, montré une fois, révocable aussitôt, valable pour ces deux routes seulement) ou avec une session de la page ; un appareil appairé en lecture seule est refusé. Il répond avec les modèles du moteur utilisé, en texte : pas d'outil, pas de fichier, pas de mémoire, donc rien de ce que protègent les approbations n'est accessible. Les images envoyées dans la requête (adresses `data:`, PNG, JPEG, GIF ou WebP, 8 et 20 Mo au plus) vont à un modèle qui les voit ; un modèle que le moteur dit aveugle est refusé avec la liste des modèles installés qui voient, et aucune adresse n'est jamais téléchargée. Deux réponses à la fois au plus. Désactivé, toute adresse sous `/v1` répond « introuvable ».

## Dossiers de travail et dossier par défaut

Les dossiers réseau (`\\serveur\partage\dossier`, un lecteur réseau, un NAS) marchent comme les autres : s'il est refusé, Lutin dit pourquoi (le compte du service n'y a pas accès, le partage est éteint…). **Parcourir…** choisit un dossier, **Déplacer…** le déplace (avec ses fichiers) ailleurs (la même fenêtre permet de retenir seulement le nouveau chemin quand tu l'as déplacé à la main). Un réglage garde aussi une copie Markdown lisible de chaque conversation dans le dossier de travail (`conversations-lutin/`).

Tout ce qui concerne les dossiers est dans l'écran **Projets** : un projet est un dossier où Lutin travaille. Le dossier utilisé est marqué ★ et c'est aussi celui que Lutin ouvre au démarrage : **Utiliser ce dossier** le change, maintenant et pour les prochains démarrages. **Ajouter un dossier…** en ajoute un et **Retirer** sort n'importe quel dossier de la liste, le principal compris (les fichiers ne sont jamais supprimés). Retirer le dossier en cours passe tout de suite au suivant ; sans dossier restant, Lutin travaille dans son dossier par défaut (`Lutin`, dans ton dossier personnel).

## Vérifier les mises à jour

Réglages › Général › **Version de Lutin** affiche la version installée et un bouton **Vérifier les mises à jour** : il interroge GitHub tout de suite et dit « à jour » ou quelle version est disponible (une bannière propose alors la commande de mise à jour). Si GitHub ne répond pas, la vraie cause est affichée (pare-feu, certificat, mode hors ligne strict…) ; quand l'API de GitHub est bloquée, la page publique des publications sert de repli. Lutin vérifie aussi tout seul au démarrage, au plus une fois par jour. Rien n'est installé sans toi.

## Icône dans la zone de notification (Windows)

Le raccourci **Lutin** ouvre Lutin **sans fenêtre de console** : une icône Lutin dans la zone de notification (en bas à droite). Clic gauche : ouvre l'interface. Clic droit : **Code PIN** (pour connecter un téléphone), **Ouvrir l'interface**, **Redémarrer**, **Quitter**. Au tout premier lancement, la configuration de base se fait sans fenêtre (valeurs conseillées : langue du système, accès depuis cette machine seulement, dossier de travail habituel) et les questions (moteur, usage, modèle, avec la taille avant tout téléchargement) sont posées par le guide, dans le navigateur. Le serveur tourne en arrière-plan ; s'il s'arrête sur une erreur, il est relancé, et sa sortie va dans `donnees/serveur.log` (les erreurs de l'icône elle-même, s'il y en a, dans `donnees/zone.log`). La version terminal reste disponible avec `lutin` (et le raccourci « Lutin (terminal) »). Une seule icône tourne à la fois : la relancer ouvre l'interface.

## Rien n'est coupé en silence

Lutin ne raccourcit jamais ce que le modèle lit sans te le dire, dans la conversation et avec des chiffres :

- **CONTEXTE.md** au-delà de 14 000 caractères, ou **MEMOIRE.md** dont les anciennes notes ne tiennent plus : un marqueur dit au modèle ce qui manque, et un avertissement te le dit.
- **Anciens résultats d'outils** raccourcis pour tenir dans la fenêtre de contexte (et échanges retirés, si cela ne suffit pas) : « Pour tenir dans la fenêtre de contexte (N jetons) : … ». Ce qui a été raccourci se relit avec l'outil « lire » ; une fenêtre plus grande (Réglages › Général) l'évite.
- **Chaque résultat d'outil borné par la fenêtre** : environ un dixième (jamais plus qu'avant sur une grande fenêtre), coupé au milieu avec un en-tête qui dit comment avoir le reste ; « lire » s'arrête à cette taille et dit où reprendre. Le texte complet d'un résultat coupé est gardé avec la conversation, et « rappeler » avec `ici=true` le retrouve. Dans une longue conversation, les résultats des demandes finies ne sont plus qu'une ligne dans les requêtes suivantes (la conversation les garde entiers).
- **Différences montrées avant ton accord** quand elles sont longues : un marqueur dit ce qui n'est pas affiché.
- **Outils MCP** au-delà de 40 : la page dit combien sont écartés.
- **Mémoire importée d'une autre machine** : seul ce qui tient est ajouté, ta mémoire n'est jamais rognée, et le nombre de notes ignorées est affiché.

**Détecteur de boucle.** Un appel d'outil répété n'est une boucle que si son **résultat** est aussi identique (relire un fichier après l'avoir modifié est normal). Un texte qui se répète n'est arrêté que s'il tourne vraiment en rond : au moins 2 500 caractères, la même fin quatre fois, à deux contrôles de suite.

**Essai à blanc.** Le modèle sait qu'une action simulée **n'a pas été faite** et ne doit jamais l'écrire comme faite. Un **travail de fond** peut s'arrêter après ses 3 premiers documents et attendre que tu vérifies les résultats avant de traiter tout le dossier.

## Commandes dans la conversation

Tape `/` pour la liste : `/pc`, `/essai`, `/acces`, `/sante`, `/model`, `/compact`… et les commandes d'un projet Claude (`.claude/commands/*.md`, voir [CLAUDE-PROJECTS.fr.md](CLAUDE-PROJECTS.fr.md)) sont disponibles aussi, avec leurs arguments.
