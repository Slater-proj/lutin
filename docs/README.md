**English** · [Français](README.fr.md)

# Documentation: where to look

One topic, one page. If two pages seem to say the same thing, one of them only links to the other.

Installing: [the README](../README.md#installation). Everything below is organised by what you want to do.

## I use Lutin

| I want to… | Read |
|---|---|
| See what Lutin does every day | [FEATURES.md](FEATURES.md) |
| Check everything on real hardware (engines, several PCs, notifications) | [VALIDATION.md](VALIDATION.md) |
| Choose or understand the models | [MODELS.md](MODELS.md) |
| Set up or understand the web search (SearXNG, Brave) | [WEB_SEARCH.md](WEB_SEARCH.md) |
| Give Lutin a voice (VoiceStudio addon) | [VOICESTUDIO.md](VOICESTUDIO.md) |
| Use Lutin from a script (OpenAI endpoint, API, command line, batches) | [SCRIPTING.md](SCRIPTING.md) |
| Compare engines (Ollama, llama.cpp) on my PC | [BENCH_MOTEURS.md](BENCH_MOTEURS.md) |
| Use another machine's engine, wake it, switch it off | [CLUSTER_ARCHITECTURE.md](CLUSTER_ARCHITECTURE.md) |
| Take over another assistant or a Claude project | [MIGRATION.md](MIGRATION.md) · [CLAUDE-PROJECTS.md](CLAUDE-PROJECTS.md) |
| Update safely, or go back to an earlier version | [ROLLBACK.md](ROLLBACK.md) |

## I install it with Docker

| I want to… | Read |
|---|---|
| Start the all-in-one image (Lutin + Ollama) | [DOCKER.md](DOCKER.md) |
| Put the engine in its own container (Ollama, llama.cpp), Docker Desktop / WSL2 | [DOCKER_INSTALLATION.md](DOCKER_INSTALLATION.md) |
| Follow a full Debian + reverse proxy tutorial | [TUTO-DOCKER-DEBIAN.md](TUTO-DOCKER-DEBIAN.md) |

## Security and privacy

[SECURITY.md](SECURITY.md) (levels, proxy) · [SECURITY_AUDIT.md](SECURITY_AUDIT.md) (what was reviewed, what is open) · [PRIVACY.md](PRIVACY.md) (what Lutin may contact)

## Moving to 2.0

| I want to… | Read |
|---|---|
| Know what is new in 2.0 | [../README.md](../README.md#whats-new-in-20) · [../CHANGELOG.md](../CHANGELOG.md) |
| See how my data moves to 2.0 (backup first, nothing destructive) and how to go back | [v2/MIGRATION_AND_ROLLBACK.md](v2/MIGRATION_AND_ROLLBACK.md) · [ROLLBACK.md](ROLLBACK.md) |
| Check what was tested on which system | [v2/COMPATIBILITY.md](v2/COMPATIBILITY.md) |
| See what is done and what is not, with the tests | [v2/PROGRESS.md](v2/PROGRESS.md) |

## I help build it

| I want to… | Read |
|---|---|
| Set up, test, contribute | [../CONTRIBUTING.md](../CONTRIBUTING.md) · [CODING_STYLE.md](CODING_STYLE.md) |
| Understand how 2.0 is built | [v2/ARCHITECTURE.md](v2/ARCHITECTURE.md) · [adr/](adr/README.md) (one decision per page) · [DECISIONS.md](DECISIONS.md) (the earlier ones) |
| Use the HTTP API or the environment variables | [modernization/API_V1.md](modernization/API_V1.md) · [modernization/ENVIRONMENT.md](modernization/ENVIRONMENT.md) |
| Add an engine, edit the signed catalogue | [ENGINE_DEVELOPMENT.md](ENGINE_DEVELOPMENT.md) · [ENGINE_CATALOG.md](ENGINE_CATALOG.md) · [EXPERIMENTAL_ENGINES.md](EXPERIMENTAL_ENGINES.md) |
| Know which tests cover which area | [v2/TEST_TRACEABILITY.md](v2/TEST_TRACEABILITY.md) · [v2/TEST_AND_SECURITY_PLAN.md](v2/TEST_AND_SECURITY_PLAN.md) |
| Check on real hardware | [VALIDATION.md](VALIDATION.md) |
| Release a version | [PUBLISHING.md](PUBLISHING.md) |

## Design studies and history

These pages say how the project got here. They are dated, kept as written, and the code is the reference when they disagree.

- **2.0 study** ([v2/](v2/V2_PLAN.md)): [V2_PLAN](v2/V2_PLAN.md) (objective), [MASTER_REQUIREMENTS](v2/MASTER_REQUIREMENTS.md), [CONFLICTS_AND_DECISIONS](v2/CONFLICTS_AND_DECISIONS.md), [COMPETITIVE_ANALYSIS](v2/COMPETITIVE_ANALYSIS.md), [TECH_WATCH](v2/TECH_WATCH.md), [IMPLEMENTATION_PLAN](v2/IMPLEMENTATION_PLAN.md), [BASELINE_AND_FEATURE_MAPPING](v2/BASELINE_AND_FEATURE_MAPPING.md), [AUDIT_1_0](v2/AUDIT_1_0.md), [EVAL_BASELINE](v2/EVAL_BASELINE.md), [MODEL_AND_BUDGET](v2/MODEL_AND_BUDGET.md).
- **Road to 1.0 to 1.2** ([modernization/](modernization/PLAN.md)): [PLAN](modernization/PLAN.md), [BASELINE](modernization/BASELINE.md), [INTERFACE](modernization/INTERFACE.md), [GUIDED_SETUP](modernization/GUIDED_SETUP.md), [PARITY](modernization/PARITY.md), [GLOSSARY](modernization/GLOSSARY.md), [CONTEXT_RESEARCH](modernization/CONTEXT_RESEARCH.md), [LARGE_MODELS](modernization/LARGE_MODELS.md), [ATOMIC_AGENT](modernization/ATOMIC_AGENT.md), reviews [1.0](modernization/REVIEW_1_0.md), [1.1](modernization/REVIEW_1_1.md), [1.2](modernization/REVIEW_1_2.md).
