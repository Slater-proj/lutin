"""The recipes Lutin offers ready to use (3.0 C.7): a start for a person who has none, in the language of the interface.

Nothing is written until the person adds one: it is then saved like any other recipe (`recipes.save`), changed or deleted
at will. One already saved under the same name is not offered again. Their checks are approved like all the others, when
the task is created. A recipe that only reads names its tools, so that it cannot change the project beyond its report.
"""

from __future__ import annotations

from . import recipes
from .i18n import t as _t

_READING = ("lister", "lire", "lire_plusieurs", "chercher", "trouver", "symboles", "carte")
_REPORT = (*_READING, "ecrire", "modifier")


def _file(default: str) -> dict:
    return {"name": "file", "description": _t("Le fichier à écrire"), "default": default}


def _runner() -> dict:
    return {
        "name": "runner",
        "type": "choice",
        "description": _t("L'outil qui lance les tests (Python)"),
        "choices": ["unittest", "pytest"],
        "default": "unittest",
    }


def _all() -> list[dict]:
    tests = [{"name": "tests", "command": "python -m {{runner}}", "timeout": 900}]
    return [
        {
            "name": "explain-project",
            "title": _t("Visite guidée du projet"),
            "goal": _t(
                "Écris dans {{file}} une visite guidée de ce projet pour quelqu'un qui l'ouvre pour la première fois : à quoi il sert, comment il est rangé, par où commencer."
            ),
            "instructions": _t(
                "Lis d'abord le README et les fichiers de configuration, puis les points d'entrée. Cite le chemin de chaque fichier dont tu parles. N'affirme rien que tu n'as pas lu : dis ce qui reste à vérifier. Une page au plus."
            ),
            "criteria": _t("{{file}} existe, chaque fichier cité existe, et rien d'autre n'a été modifié."),
            "tools": list(_REPORT),
            "parameters": [_file("VISITE.md")],
            "hours": 2,
        },
        {
            "name": "review-code",
            "title": _t("Relire un dossier de code"),
            "goal": _t(
                "Relis le code de {{folder}} et écris dans {{file}} les défauts trouvés, du plus grave au moins grave."
            ),
            "instructions": _t(
                "Cherche les erreurs qui donnent un mauvais résultat, les cas oubliés, les risques de sécurité et les pertes de données. Pour chacun : le fichier et la ligne, ce qui se passe, une correction proposée. Laisse de côté les questions de goût. Ne corrige rien."
            ),
            "criteria": _t(
                "Chaque défaut a un fichier, une ligne et un cas concret. S'il n'y en a aucun, le rapport le dit."
            ),
            "tools": list(_REPORT),
            "parameters": [
                {"name": "folder", "description": _t("Le dossier ou le fichier à relire"), "default": "."},
                _file("RELECTURE.md"),
            ],
            "hours": 4,
        },
        {
            "name": "repair-tests",
            "title": _t("Réparer les tests"),
            "goal": _t("Fais passer tous les tests de ce projet."),
            "instructions": _t(
                "Lance les tests, lis le premier échec et cherche sa cause dans le code avant de changer quoi que ce soit. Corrige le code, pas le test, sauf si le test se trompe : dis alors pourquoi. Ne supprime et n'affaiblis aucun test."
            ),
            "criteria": _t("Tous les tests passent, aucun n'a été supprimé ni sauté."),
            "parameters": [_runner()],
            "checks": tests,
        },
        {
            "name": "add-tests",
            "title": _t("Écrire les tests d'un fichier"),
            "goal": _t("Écris les tests qui manquent à {{target}}."),
            "instructions": _t(
                "Lis le fichier et les tests qui existent, et suis leur style. Teste ce que le code promet : le cas courant, les limites, les erreurs. Vérifie que chaque test échoue quand on casse le code. Ne change pas le code testé : si tu y trouves un défaut, signale-le."
            ),
            "criteria": _t("Les nouveaux tests passent avec les anciens, et {{target}} n'a pas changé."),
            "parameters": [{"name": "target", "description": _t("Le fichier à tester")}, _runner()],
            "checks": tests,
        },
        {
            "name": "summarise-folder",
            "title": _t("Résumer un dossier de documents"),
            "goal": _t("Lis les documents de {{folder}} et écris dans {{file}} ce qu'il faut en retenir."),
            "instructions": _t(
                "Commence par l'essentiel en cinq lignes, puis un paragraphe par document avec son nom. Mets à part les dates, les décisions et ce qui reste à faire. Si deux documents se contredisent, dis-le. N'invente rien."
            ),
            "criteria": _t("Chaque document lu est nommé, ceux qui n'ont pas pu être lus aussi."),
            "tools": list(_REPORT),
            "parameters": [
                {"name": "folder", "description": _t("Le dossier des documents"), "default": "."},
                _file("RESUME.md"),
            ],
            "hours": 4,
        },
        {
            "name": "research-brief",
            "title": _t("Faire le point sur un sujet"),
            "goal": _t("Cherche sur le web où en est ce sujet et écris une note dans {{file}} : {{subject}}"),
            "instructions": _t(
                "Compare plusieurs sources, de préférence celles d'origine, et regarde leur date. Donne l'adresse de la source après chaque affirmation. Sépare ce qui est établi de ce qui est discuté. Termine par ce que tu n'as pas trouvé."
            ),
            "criteria": _t("Au moins trois sources différentes, chacune avec son adresse."),
            "tools": [*_REPORT, "web_chercher", "web_lire"],
            "parameters": [{"name": "subject", "description": _t("Le sujet")}, _file("NOTE.md")],
            "hours": 4,
        },
    ]


def offered(saved: set) -> list[dict]:
    """The ready recipes whose name is not in `saved`, checked like any recipe."""
    return [recipes.normalise(recipe) for recipe in _all() if recipe["name"] not in saved]
