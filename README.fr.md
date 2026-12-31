<p align="center">
  <img src="assets/banner.fr.svg" alt="Lutin : ton assistant IA, chez toi" width="100%">
</p>

<p align="center"><a href="README.md">English</a> · <b>Français</b></p>

<h3 align="center">Une vraie IA sur ton ordinateur. Gratuite, privée, prête en un clic.</h3>

<p align="center">
  Tu lui parles comme à quelqu'un. Lutin écrit, cherche, résume, crée des pages et range tes fichiers.<br>
  Tes conversations et tes documents restent chez toi. Pas de compte, pas d'abonnement.
</p>

<p align="center">
  <a href="https://github.com/Slater-proj/lutin/releases/latest"><img alt="Télécharger pour Windows" src="https://img.shields.io/badge/T%C3%A9l%C3%A9charger-pour%20Windows-2fc08f?style=for-the-badge"></a>
  <a href="#installer"><img alt="Linux, macOS ou Docker" src="https://img.shields.io/badge/Linux%20%C2%B7%20macOS%20%C2%B7%20Docker-voir%20ici-15433a?style=for-the-badge"></a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-reduced-motion: reduce)" srcset="assets/capture-app-creation.fr.png">
    <img src="assets/demo.fr.png" alt="On demande à Lutin une page qui montre les photos prises chaque mois ; il la crée à côté de la conversation, et les boutons d'année changent le graphique" width="100%">
  </picture>
</p>

## Pourquoi Lutin ?

| 🏠 Chez toi | ✨ Sans rien régler | 🤝 C'est toi qui décides |
|---|---|---|
| L'IA tourne sur ton ordinateur. Tes conversations et tes documents y restent, et Lutin marche aussi sans Internet. | Lutin regarde ta machine, choisit l'IA qui lui convient, l'installe, et te dit quand il en existe une meilleure. Tu n'as pas à savoir ce qu'est un « modèle ». | Avant de modifier un fichier ou de lancer une commande, il te montre ce qu'il va faire et attend ton accord. Et tu peux revenir en arrière. |

## Que lui demander ?

- 💌 « Aide-moi à répondre à ce courriel, poliment mais fermement. »
- 📄 « Résume ce PDF de 40 pages en cinq points. »
- 🔎 « Quelle pompe à chaleur pour une maison de 100 m² ? Cherche et donne tes sources. »
- 🎨 « Fais-moi une page avec un minuteur pour réviser. »
- 🗂️ « Regarde ce dossier et propose-moi un rangement. »
- ⏰ « Tous les lundis à 8 h, prépare le menu de la semaine et la liste de courses. »
- 💻 « Trouve pourquoi ce script plante, et corrige-le. »

En français ou en anglais, au clavier ou à la voix, sur l'ordinateur ou sur ton téléphone.

## Installer

**Windows** : [télécharge l'installateur](https://github.com/Slater-proj/lutin/releases/latest) (`lutin-setup-….exe`) et ouvre-le. Aucun droit administrateur n'est demandé.

**Linux et macOS** (avec Python 3.12 ou plus), dans un terminal :

```bash
curl -fsSL https://raw.githubusercontent.com/Slater-proj/lutin/main/installateur/install.sh | bash
```

Ton navigateur s'ouvre. Clique sur **Prépare Lutin pour moi** : il annonce ce qu'il va télécharger et la place que ça prend, puis s'occupe de tout. C'est prêt, parle-lui.

<details>
<summary><b>Autres façons : une commande sous Windows, Docker, un serveur ou un NAS</b></summary>

Dans PowerShell :

```powershell
irm https://raw.githubusercontent.com/Slater-proj/lutin/main/installateur/install.ps1 | iex
```

Avec Docker ([le guide](docs/DOCKER.fr.md)) :

```bash
docker run -d --name lutin -p 127.0.0.1:8777:8777 -v lutin-data:/data -v lutin-models:/models -v lutin-engines:/engines -v "$PWD/workspace":/workspace ghcr.io/slater-proj/lutin:latest
```

Relancer l'installation met Lutin à jour sans toucher à tes réglages, tes conversations ni tes modèles. Sur un serveur sans écran, `lutin` pose les mêmes questions dans le terminal, puis y ouvre sa console.

</details>

## Ce qui fait la différence

### Il cherche, et il prouve

Lutin lit les pages une à une, écrit un rapport et vérifie chaque affirmation avec le passage qu'elle cite. Clique sur un numéro : le passage s'ouvre. Ce qui n'a pas de source est signalé, pas caché.

<p align="center">
  <img src="assets/capture-app-research.fr.png" alt="Un rapport de recherche ouvert à côté de la conversation, chaque phrase suivie du numéro de sa source" width="94%">
</p>

### Il touche à tes fichiers, jamais dans ton dos

Tu vois l'avant et l'après de chaque modification. Garde-la ou annule-la, fichier par fichier.

<p align="center">
  <img src="assets/capture-app-compare.fr.png" alt="Un fichier modifié, avant à gauche et maintenant à droite, les lettres changées marquées, avec les boutons Garder et Annuler ce fichier" width="94%">
</p>

### Il sait ce que ton ordinateur peut faire

Avant tout téléchargement, Lutin dit si l'IA tiendra sur ta machine et à quelle vitesse elle répondra. Une petite carte graphique suffit ; sans carte, c'est possible aussi, en plus lent.

<p align="center">
  <img src="assets/capture-app-models.fr.png" alt="Les modèles recommandés : Qwen 4 avec les précisions au choix, la place qu'il prend sur la carte graphique, en mémoire et sur le disque, et la vitesse à attendre" width="94%">
</p>

### Le terminal aussi y a droit

Tape `lutin` : le même assistant, les mêmes conversations, les mêmes accords, sur un serveur ou par SSH aussi. `/` montre les commandes.

<p align="center">
  <img src="assets/capture-console.fr.png" alt="Lutin dans un terminal : une demande, le fichier qu'il lit, le changement montré avant d'être écrit, puis sa réponse avec un tableau" width="80%">
</p>

### Et quand tu voudras aller plus loin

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

Tout le détail, avec ce qui a été essayé et ce qui ne l'a pas été : [FEATURES](docs/FEATURES.fr.md).

## Questions fréquentes

<details>
<summary><b>C'est vraiment gratuit ?</b></summary>

Oui. Lutin est un logiciel libre (licence MIT) et les IA qu'il installe se téléchargent gratuitement. Chacune garde sa propre licence, affichée avant de l'installer.
</details>

<details>
<summary><b>Est-ce que mes données partent quelque part ?</b></summary>

Tes conversations et tes documents restent sur ton ordinateur. Il n'y a ni compte ni télémétrie. Quand Lutin cherche sur le web, les mots cherchés partent, comme dans un navigateur ; un clic coupe le web. Tu peux aussi brancher une IA en ligne avec ta propre clé : Lutin te montre alors le texte exact avant qu'il parte. Un mode hors ligne strict coupe tout. La liste complète : [ce que Lutin peut contacter](docs/PRIVACY.fr.md).
</details>

<details>
<summary><b>Il me faut un ordinateur puissant ?</b></summary>

Non, mais ça aide. Les petites IA tournent sur un ordinateur ordinaire et suffisent pour discuter, résumer ou écrire un courriel. Les plus grandes sont plus fines et demandent une carte graphique avec plus de mémoire.

| IA | Pour quoi |
|---|---|
| `qwen3:1.7b` | les réponses courtes, tout de suite |
| `granite4:tiny-h` | tous les jours sur une petite carte : fichiers, web, recherche approfondie |
| `qwen3:8b` | des textes et du code plus soignés, en patientant sur une petite carte |

Une petite IA se trompe plus qu'une grande. Lutin rattrape une partie de ses erreurs, pas toutes : [ce qu'on a observé](docs/VALIDATION.fr.md#essayé-avec-de-vrais-modèles).
</details>

<details>
<summary><b>Est-ce aussi bon que ChatGPT ou Claude ?</b></summary>

Pas sur les questions les plus difficiles : ces services utilisent des machines énormes. Pour le quotidien, une IA locale rend de vrais services, gratuitement, sans limite de messages et sans rien envoyer. Et si une question la dépasse, tu peux la poser à une IA en ligne depuis Lutin, avec ta clé.
</details>

<details>
<summary><b>Peut-il casser quelque chose sur mon ordinateur ?</b></summary>

Il travaille dans le dossier que tu choisis et demande ton accord avant d'écrire ou de lancer une commande. Une copie de chaque fichier modifié est gardée. Par défaut, personne d'autre que toi ne peut le joindre : [la sécurité en détail](docs/SECURITY.fr.md).
</details>

<details>
<summary><b>Sur quels systèmes a-t-il été essayé ?</b></summary>

Windows, avec et sans carte NVIDIA. Sous Linux, toute la suite de tests tourne à chaque changement, mais une carte NVIDIA n'y a pas encore été essayée. macOS et les cartes AMD et Intel sont prévus, pas vérifiés sur du vrai matériel : [ce qui l'est et ce qui ne l'est pas](docs/DECISIONS.fr.md#connu-mais-pas-vérifié).
</details>

<details>
<summary><b>Comment l'enlever ?</b></summary>

Sous Windows, dans les applications installées, comme n'importe quel programme. Tes conversations et tes réglages restent dans leur dossier, que tu peux garder ou supprimer : [où sont mes fichiers](docs/REFERENCE.fr.md#où-sont-mes-fichiers-).
</details>

## Pour les curieux

[Toute la documentation](docs/README.fr.md) · [les commandes du terminal](docs/REFERENCE.fr.md#dans-le-terminal) · [utiliser Lutin depuis un script ou un éditeur](docs/SCRIPTING.fr.md) · [la sécurité](docs/SECURITY.fr.md) · [ce qui change à chaque version](CHANGELOG.md)

Une idée, un problème ? [Ouvre un ticket](https://github.com/Slater-proj/lutin/issues), en français ou en anglais. Pour proposer du code : [CONTRIBUTING](CONTRIBUTING.fr.md).

<p align="center">
  <a href="https://github.com/Slater-proj/lutin/actions/workflows/release.yml?query=branch%3Amain"><img alt="Tests" src="https://github.com/Slater-proj/lutin/actions/workflows/release.yml/badge.svg?branch=main"></a>
  <a href="https://github.com/Slater-proj/lutin/releases/latest"><img alt="Dernière version" src="https://img.shields.io/github/v/release/Slater-proj/lutin?label=version&color=2fc08f"></a>
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-2fc08f">
  <img alt="Dépendances : peu, versions figées avec empreintes" src="https://img.shields.io/badge/d%C3%A9pendances-peu%2C%20fig%C3%A9es-2fc08f">
  <a href="LICENSE"><img alt="Licence MIT" src="https://img.shields.io/badge/licence-MIT-2fc08f"></a>
</p>

<p align="center">Si Lutin te rend service, une ⭐ aide les autres à le trouver.</p>
