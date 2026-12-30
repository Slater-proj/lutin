[English](CODING_STYLE.md) · **Français**

# Charte d'écriture du code

Comment le code de Lutin s'écrit. Elle vaut pour chaque changement ; un changement dans un ancien fichier met à niveau les lignes qu'il
touche. `ruff` vérifie ce qu'un outil peut vérifier, la relecture fait le reste.

## Langue

- **Anglais** pour tout le dépôt : identifiants, commentaires, docstrings, messages de commit, ADR, documentation technique, noms des tests.
- Le **français** reste la langue d'écriture des **textes affichés** : ils passent par `t("…")` (`lutin.i18n`) et sont traduits dans
  `src/lutin/langues/*.json`. Ne jamais traduire une chaîne passée à `t()` : c'est la clé de sa traduction.
- **Les données enregistrées gardent leurs clés** (`nom`, `reglages`, `etat`…) : réglages, conversations, manifestes d'add-ons et contrat
  HTTP sont des formats dont dépendent les fichiers des utilisateurs. Une clé ne change que par une migration versionnée, avec sauvegarde
  (voir `docs/adr/0017-conversations-in-sqlite.md`).

## Mise en forme

- `ruff format` met en forme (lignes de 120 caractères, guillemets doubles). Ne pas mettre en forme à la main ce que le formateur décide.
- Imports en tête de module. Un import dans une fonction n'est permis que pour casser un cycle d'imports ou garder un module lourd hors du
  démarrage ; un commentaire dit lequel.
- Une instruction par ligne. Pas de `;`.

## Modules et fonctions

- Un module, une responsabilité, nommé par ce qu'il contient (`approval_rules.py`, pas `utils2.py`).
- Viser moins de **600 lignes** par module ; au-delà de **1 000**, le module devient un paquet découpé par domaine (`lutin/api_v1/` sert
  de modèle).
- Viser des fonctions de moins de **60 lignes** et **5 paramètres**. Une fonction plus longue se découpe là où elle a des étapes.
- Un nom de module sans `_` initial est public : d'autres modules et les tests peuvent l'utiliser. Le renommer impose une recherche dans
  `src`, `tests` et `tools`, chaînes comprises (`mock.patch.object(module, "nom")`).
- Pas de nouvel état mutable au niveau d'un module. L'état partagé passe par le contexte d'application (ADR 0014).

## Noms

- PEP 8 : fonctions et variables en `snake_case`, classes en `CamelCase`, constantes en `MAJUSCULES`, `_` initial pour ce qui reste interne
  au module.
- Une fonction dit ce qu'elle fait (`read_settings`, `is_allowed`) ; un booléen se lit comme une question (`is_running`, `has_tools`).
- Pas de nom d'une lettre, sauf indices de boucle et compréhensions courtes ; jamais `l`, `O` ni `I`.
- Importer un module sous son propre nom (`from . import approval_rules`). Un alias seulement en cas de vrai conflit, et en anglais.

## Commentaires et docstrings

- Chaque module commence par une docstring : à quoi il sert, et les règles qu'il garantit (sécurité, robustesse).
- Chaque fonction et classe publique a une docstring : une ligne qui dit ce qu'elle fait, puis, si utile, ce qu'elle renvoie, ce qu'elle
  lève et pourquoi elle est écrite ainsi.
- Un commentaire dit **pourquoi**, pas ce que la ligne suivante dit déjà. Il se place sur sa propre ligne au-dessus du code. Un court
  commentaire en fin de ligne est permis s'il tient dans la longueur de ligne.
- Les références sont précises : numéro d'ADR, identifiant d'exigence, ticket amont. Pas de dates ni de noms de personnes dans le code.

## Erreurs

- Attraper les exceptions attendues (`OSError`, `ValueError`, `json.JSONDecodeError`), jamais un `except:` nu. `except Exception`
  seulement à une frontière (une requête, un thread, une tâche de fond), et il journalise ce qui s'est passé.
- Une erreur ignorée exprès porte un commentaire qui dit pourquoi.
- Relancer avec `raise NouvelleErreur(...) from erreur` (ou `from None` quand la cause n'apporte rien).
- Les erreurs destinées à l'utilisateur utilisent les types du projet (`ToolError`, `ApiError`) et un message traduit.

## Règles de sécurité (non négociables)

- Chaque route `/api/v1` déclare son droit dans la table des routes (`api_v1.route(...)`) ; le corps ne vérifie jamais un droit à la main.
- Le corps d'une requête est lu (ou jeté) avant de répondre, même en cas d'erreur.
- Les programmes se lancent sans shell, avec une liste d'arguments, et passent par `security`/`approval_rules` quand le modèle les
  demande.
- Un chemin venu d'une requête ou d'un modèle est résolu et vérifié par rapport à sa racine permise avant usage.
- Rien n'écoute sur le réseau par défaut ; rien ne sort sur le réseau en mode hors ligne strict.

## Tests

- `unittest`, un fichier par module ou fonction : `tests/test_<sujet>.py`, noms en anglais. Chaque fichier tourne dans son propre
  processus (`tests/run_tests.py`). Un fichier qui ne pose rien à l'import (aucune variable d'environnement, aucun serveur, aucun
  dossier) peut déclarer `GROUPED = True` : `run_tests.py --group` le lance alors avec les autres dans un seul processus
  (`tests/group_runner.py`, ADR 0014), et `test_test_groups.py` vérifie qu'il y donne les mêmes résultats que seul.
- Le nom d'un test est une phrase sur un comportement : `test_a_refused_turn_never_deletes_an_existing_conversation`.
- Une docstring dit ce que le test protège quand le nom ne suffit pas (exigence, ADR, défaut passé).
- Les tests sont hermétiques : `LUTIN_HOME` temporaire, faux moteur, pas de réseau, aucun chemin de la machine du développeur, pas
  d'Ollama installé.
- Une correction de bug commence par un test qui échoue sur l'ancien code. Un test en échec se corrige ou se signale, jamais on ne le
  supprime ni ne l'assouplit pour qu'il passe.
- Les aides partagées vivent dans `tests/context.py` et les modules d'aide, pas copiées de fichier en fichier.

## Avant un commit

```
ruff format src tests tools
ruff check src tests tools
python -B tests/run_tests.py        # les fichiers concernés, puis toute la suite avant un passage de relais
```

Interface : `npm run check` et `npm test` dans `frontend/`.
