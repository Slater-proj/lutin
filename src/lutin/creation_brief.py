"""What is expected of a creation: said to the model beside the request, when a person asks for something to open and use.

« Make me a pinball » got a skeleton from models that can do much better: the general instruction asks for short answers
and as few changes as possible, which suits a question and ruins a game (872 characters of code, in a real trial). Here
the bar is said: finished, playable, nice to look at, in one file, with a list of what a person expects made first and
checked at the end. Lutin then plays the page (`page_player`) and says what it saw.

The text goes at the end of the person's message, so what comes before it stays in the engine's cache (`prompt_layout`)."""

import re

_MAKE = (
    r"(?:fai(?:s|re|tes)|cr[ée]{1,2}(?:r|s|z)?|code[rz]?|programme[rz]?|d[ée]veloppe[rz]?|r[ée]alise[rz]?|construi(?:s|re)|"
    r"[ée]cri(?:s|re)|g[ée]n[èe]re[rz]?|g[ée]n[ée]rer|imagine|make|build|create|write|code|design|develop|generate|program)"
)
_GAME = (
    r"(?:jeux?|flipper|pinball|snake|tetris|pong|casse[- ]briques?|breakout|d[ée]mineur|minesweeper|morpion|tic[- ]tac[- ]toe|"
    r"puissance 4|[ée]checs|chess|solitaire|labyrinthe|maze|plateforme|platformer|shooter|space invaders|pac-?man|"
    r"flappy\w*|asteroids?|game)"
)
_THING = (
    r"(?:site|page|appli(?:cation)?|app|simulat(?:ion|eur|or)|animation|visualisation|visuali[sz]ation|tableau de bord|"
    r"dashboard|horloge|clock|calculatrice|calculator|landing|portfolio|d[ée]mo|webapp|sc[èe]ne 3d|3d scene|interface)"
)
_BETWEEN = r"\b[^.\n]{0,80}\b"
GAME = re.compile(r"\b" + _MAKE + _BETWEEN + _GAME + r"\b", re.I)
THING = re.compile(r"\b" + _MAKE + _BETWEEN + _THING + r"\b", re.I)
# A change to something already there, or a question about it, is not a creation.
CHANGE = re.compile(
    r"\b(?:corrige|r[ée]pare|modifie|renomme|tradui[st]|explique|fix|repair|rename|translate|explain|refactor)\w*\b",
    re.I,
)
READ = 600  # characters of the request where it is looked for

BRIEF = (
    "[Ce que la personne attend d'une création : un résultat fini, qu'elle ouvre, qui marche tout de suite et qui lui fait "
    "dire « waouh ». Pas une ébauche, pas une démonstration du principe.\n"
    "1. Avant d'écrire, fais dans ta réflexion la liste de ce qu'une personne qui connaît ce genre de chose s'attend à y "
    "trouver (contenu, règles, commandes, ce qui se passe à chaque moment, début, fin). Cette liste est ton contrat : "
    "relis-la avant de conclure.\n"
    "2. Écris tout, en une fois, dans UN fichier .html autonome (styles et scripts dedans), sauf si elle demande autre "
    "chose. Aucun « TODO », aucune fonction vide, aucun « à compléter », aucun fichier qui n'existe pas. Des centaines de "
    "lignes sont normales : la longueur du code n'est pas limitée, seule ta phrase de fin est courte.\n"
    "3. Soigne ce qu'on voit : une palette choisie, des ombres, de la lumière, des dégradés, des animations douces, une "
    "typographie lisible, une mise en page qui remplit bien la fenêtre et s'adapte à sa taille.\n"
    "4. Écris du code sûr : sans bibliothèque quand on peut s'en passer ; sinon par une adresse complète de "
    "cdn.jsdelivr.net ou cdnjs.cloudflare.com, en version « classique », pas en module."
)
FOR_A_GAME = (
    "\n5. Pour un jeu : un écran de départ avec les commandes écrites, un vrai début, un score, des vies ou un but, une "
    "fin, « rejouer » sans recharger la page, des sons faits avec l'API Web Audio, et des effets quand il se passe "
    "quelque chose. La physique avance par petits pas de temps fixes (au moins 4 par image s'il y a une balle rapide, pour "
    "qu'elle ne traverse pas les murs), les chocs tiennent compte de la vitesse de ce qui frappe, et rien ne reste coincé. "
    "Les touches répondent tout de suite ; empêche la page de défiler avec elles."
)


def kind(request):
    """What this request asks to create: "game", "thing", or "" for anything else."""
    text = str(request or "")[:READ]
    if CHANGE.search(text):
        return ""
    return "game" if GAME.search(text) else "thing" if THING.search(text) else ""


_BLOCK = re.compile(r"```(?:html?)?[ \t]*\r?\n(\s*(?:<!doctype html|<html)\b.*?</html>\s*)(?:```|\Z)", re.S | re.I)
_NAME = re.compile(r"(?<![\w./\\-])([\w-]{1,60}\.html?)\b", re.I)
WHOLE_PAGE = 600  # characters: below, it is an example in an explanation


def page_in(answer):
    """(name, page, the rest of the answer) when a model wrote the whole page in its answer instead of saving it; None
    otherwise. Long code is easier to write so than inside a call, and some models always do: after a quarter of an hour of
    writing, being asked to begin again in a call is the worst answer to it."""
    found = max(_BLOCK.finditer(str(answer or "")), key=lambda block: len(block.group(1)), default=None)
    if found is None or len(found.group(1)) < WHOLE_PAGE:
        return None
    rest = (answer[: found.start()].rstrip() + "\n\n" + answer[found.end() :].lstrip()).strip()
    named = _NAME.search(rest)
    return named.group(1) if named else "index.html", found.group(1).strip() + "\n", rest


def instruction(asked):
    """What is added to the request, "" for anything that is not a creation."""
    return BRIEF + (FOR_A_GAME if asked == "game" else "") + "]" if asked else ""
