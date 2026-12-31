[English](README.md) · **Français**

# Documentation : où chercher

Un sujet, une page. Si deux pages semblent dire la même chose, l'une ne fait que renvoyer à l'autre.

Installer : [le README](../README.fr.md#installer). Tout ce qui suit est classé par ce que tu veux faire.

## J'utilise Lutin

| Je veux… | Lire |
|---|---|
| Voir ce que Lutin fait au quotidien | [FEATURES.fr.md](FEATURES.fr.md) |
| Tout vérifier sur du vrai matériel (moteurs, plusieurs PC, notifications) | [VALIDATION.fr.md](VALIDATION.fr.md) |
| Choisir ou comprendre les modèles | [MODELS.fr.md](MODELS.fr.md) |
| Régler ou comprendre la recherche web (SearXNG, Brave) | [WEB_SEARCH.fr.md](WEB_SEARCH.fr.md) |
| Donner une voix à Lutin (addon VoiceStudio) | [VOICESTUDIO.fr.md](VOICESTUDIO.fr.md) |
| Utiliser Lutin depuis un script (point d'accès OpenAI, API, ligne de commande, lots) | [SCRIPTING.fr.md](SCRIPTING.fr.md) |
| Comparer les moteurs (Ollama, llama.cpp) sur mon PC | [BENCH_MOTEURS.fr.md](BENCH_MOTEURS.fr.md) |
| Utiliser le moteur d'une autre machine, la réveiller, l'éteindre | [CLUSTER_ARCHITECTURE.fr.md](CLUSTER_ARCHITECTURE.fr.md) |
| Reprendre un autre assistant ou un projet Claude | [MIGRATION.fr.md](MIGRATION.fr.md) · [CLAUDE-PROJECTS.fr.md](CLAUDE-PROJECTS.fr.md) |
| Retrouver une commande, un dossier, un niveau de sécurité | [REFERENCE.fr.md](REFERENCE.fr.md) |
| Mettre à jour sans risque, ou revenir en arrière | [ROLLBACK.fr.md](ROLLBACK.fr.md) |

## Je l'installe avec Docker

| Je veux… | Lire |
|---|---|
| Lancer l'image (Lutin seul, la page installe le moteur) | [DOCKER.fr.md](DOCKER.fr.md) |
| Mettre le moteur dans son propre conteneur (Ollama, llama.cpp), Docker Desktop / WSL2 | [DOCKER_INSTALLATION.fr.md](DOCKER_INSTALLATION.fr.md) |
| Suivre un tutoriel complet Debian + reverse proxy | [TUTO-DOCKER-DEBIAN.fr.md](TUTO-DOCKER-DEBIAN.fr.md) |

## Sécurité et vie privée

[SECURITY.fr.md](SECURITY.fr.md) (niveaux, proxy) · [SECURITY_AUDIT.fr.md](SECURITY_AUDIT.fr.md) (ce qui a été revu, ce qui reste ouvert) · [PRIVACY.fr.md](PRIVACY.fr.md) (ce que Lutin peut contacter)

## Passer à la 3.0

| Je veux… | Lire |
|---|---|
| Savoir ce qui change, version par version | [../CHANGELOG.md](../CHANGELOG.md) (en anglais) |
| Voir comment mes données passent (sauvegarde d'abord, rien de destructif) et comment revenir | [ROLLBACK.fr.md](ROLLBACK.fr.md) · en anglais, depuis la 2.2 : [v3/MIGRATION_V3.md](v3/MIGRATION_V3.md), depuis la 1.x : [v2/MIGRATION_AND_ROLLBACK.md](v2/MIGRATION_AND_ROLLBACK.md) |
| Vérifier ce qui a été testé sur quel système | [v2/COMPATIBILITY.md](v2/COMPATIBILITY.md) (en anglais) |
| Voir ce qui est fait et ce qui ne l'est pas | en anglais : [v3/ROADMAP_V3.md](v3/ROADMAP_V3.md), pour la 2.x [v2/PROGRESS.md](v2/PROGRESS.md) |

## Je contribue

Les pages ci-dessous sont en anglais (le dépôt l'est depuis la 1.0), sauf mention.

| Je veux… | Lire |
|---|---|
| Installer l'environnement, tester, contribuer | [../CONTRIBUTING.fr.md](../CONTRIBUTING.fr.md) · [CODING_STYLE.fr.md](CODING_STYLE.fr.md) |
| Comprendre la construction | [v3/ARCHITECTURE_V3.md](v3/ARCHITECTURE_V3.md) (ce que la 3.0 change) · [v2/ARCHITECTURE.md](v2/ARCHITECTURE.md) (ce sur quoi elle repose) · [adr/](adr/README.md) (une décision par page) · [DECISIONS.fr.md](DECISIONS.fr.md) (les plus anciennes) |
| Utiliser l'API HTTP ou les variables d'environnement | [modernization/API_V1.md](modernization/API_V1.md) · [modernization/ENVIRONMENT.md](modernization/ENVIRONMENT.md) |
| Ajouter un moteur, modifier le catalogue signé | [ENGINE_DEVELOPMENT.fr.md](ENGINE_DEVELOPMENT.fr.md) · [ENGINE_CATALOG.fr.md](ENGINE_CATALOG.fr.md) · [EXPERIMENTAL_ENGINES.fr.md](EXPERIMENTAL_ENGINES.fr.md) |
| Savoir quels tests couvrent quel domaine | [v2/TEST_TRACEABILITY.md](v2/TEST_TRACEABILITY.md) · [v2/TEST_AND_SECURITY_PLAN.md](v2/TEST_AND_SECURITY_PLAN.md) |
| Vérifier sur du vrai matériel | [VALIDATION.fr.md](VALIDATION.fr.md) |
| Publier une version | [PUBLISHING.fr.md](PUBLISHING.fr.md) |

## Études de conception et histoire

Ces pages disent comment le projet est arrivé là. Elles sont datées, gardées telles qu'écrites, et le code fait foi quand elles divergent.

- **Plan de la 4.0** ([v4/ROADMAP_V4](v4/ROADMAP_V4.md), en anglais) : ce que vaut chaque idée, ce que serait la 4.0, et les essais qui décident. Proposé, rien n'est commencé.
- **Étude de la 3.0** ([v3/](v3/ROADMAP_V3.md)) : [ROADMAP_V3](v3/ROADMAP_V3.md), [ARCHITECTURE_V3](v3/ARCHITECTURE_V3.md), [MIGRATION_V3](v3/MIGRATION_V3.md), [RESEARCH](v3/RESEARCH.md), [AUDIT_V2](v3/AUDIT_V2.md).
- **Étude de la 2.0** ([v2/](v2/V2_PLAN.md)) : [V2_PLAN](v2/V2_PLAN.md) (objectif), [MASTER_REQUIREMENTS](v2/MASTER_REQUIREMENTS.md), [CONFLICTS_AND_DECISIONS](v2/CONFLICTS_AND_DECISIONS.md), [COMPETITIVE_ANALYSIS](v2/COMPETITIVE_ANALYSIS.md), [TECH_WATCH](v2/TECH_WATCH.md), [IMPLEMENTATION_PLAN](v2/IMPLEMENTATION_PLAN.md), [BASELINE_AND_FEATURE_MAPPING](v2/BASELINE_AND_FEATURE_MAPPING.md), [AUDIT_1_0](v2/AUDIT_1_0.md), [EVAL_BASELINE](v2/EVAL_BASELINE.md), [MODEL_AND_BUDGET](v2/MODEL_AND_BUDGET.md).
- **Le chemin de la 1.0 à la 1.2** ([modernization/](modernization/PLAN.md)) : [PLAN](modernization/PLAN.md), [BASELINE](modernization/BASELINE.md), [INTERFACE](modernization/INTERFACE.md), [GUIDED_SETUP](modernization/GUIDED_SETUP.md), [PARITY](modernization/PARITY.md), [GLOSSARY](modernization/GLOSSARY.md), [CONTEXT_RESEARCH](modernization/CONTEXT_RESEARCH.md), [LARGE_MODELS](modernization/LARGE_MODELS.md), [ATOMIC_AGENT](modernization/ATOMIC_AGENT.md), bilans [1.0](modernization/REVIEW_1_0.md), [1.1](modernization/REVIEW_1_1.md), [1.2](modernization/REVIEW_1_2.md).
