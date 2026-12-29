"""What is expected of a creation: said to the model beside the request, when a person asks for something to be made.

« Make me a pinball » got a skeleton from models that can do much better: the general instruction asks for short answers
and as few changes as possible, which suits a question and ruins a game (872 characters of code, in a real trial). Here
the bar is said: finished, playable, nice to look at, in one file, with a list of what a person expects made first and
checked at the end. Lutin then plays the page (`page_player`) and says what it saw.

A program (a script, a tool, a server, an application in a given language) has its own: look at the project first, write it
whole, try it, correct it. What tries it is `agent/closing_rounds.py`, for any code, asked for this way or not.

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
# What is not a page to open: a language, a tool of that world, or a thing that runs by itself.
_PROGRAM = (
    r"(?:script|programme|program|logiciel|software|outil|tool|bot|api|cli|serveur|server|librairie|biblioth[èe]que|library|"
    r"extension|plugin|utilitaire|utility|crawler|scraper|parseur|parser)"
)
_LANGUAGE = (
    r"(?:python|pygame|tkinter|pyqt\w*|flask|django|fastapi|node(?:\.?js)?|express|electron|tauri|rust|golang|c\+\+|c#|csharp|\.net|"
    r"java|kotlin|swift|php|laravel|symfony|ruby|rails|lua|love2d|godot|unity|unreal|bash|powershell|batch|react|vue|svelte|angular|"
    r"next\.?js|typescript|flutter|android|ios|arduino|esp32|docker|sql)"
)
_BETWEEN = r"\b[^.\n]{0,80}\b"
GAME = re.compile(r"\b" + _MAKE + _BETWEEN + _GAME + r"\b", re.I)
THING = re.compile(r"\b" + _MAKE + _BETWEEN + _THING + r"\b", re.I)
# right after the verb: « write an article about this tool » asks for no program
PROGRAM = re.compile(
    r"\b"
    + _MAKE
    + r"(?:[- ]?(?:moi|nous|me|us))?\s+(?:une?|le|la|an?|the|my|mon|ma)\s+(?:[\w'-]+\s+){0,2}"
    + _PROGRAM
    + r"\b",
    re.I,
)
LANGUAGE = re.compile(r"(?<![\w.])" + _LANGUAGE + r"(?![\w+#])", re.I)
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
    "relis-la avant de conclure. N'écris pas le code dans ta réflexion : il y serait perdu et tu devrais l'écrire deux "
    "fois. Écris-le une seule fois, dans ta réponse, dans un bloc ```html fichier=nom.html (le nom "
    "seul, sans dossier) : Lutin l'enregistre à ta place, il n'y a ni appel d'outil à faire ni rien à échapper.\n"
    "2. Écris tout, en une fois, dans UN fichier .html autonome (styles et scripts dedans), sauf si elle demande autre "
    "chose. Aucun « TODO », aucune fonction vide, aucun « à compléter », aucun fichier qui n'existe pas. Des centaines de "
    "lignes sont normales : la longueur du code n'est pas limitée, seule ta phrase de fin est courte.\n"
    "3. Soigne ce qu'on voit : une palette choisie, des ombres, de la lumière, des dégradés, des animations douces, une "
    "typographie lisible, une mise en page qui remplit bien la fenêtre et s'adapte à sa taille.\n"
    "4. Une bibliothèque connue quand elle rend le résultat vraiment meilleur (3D, physique, graphiques), sinon aucune. Elle "
    "se charge par une adresse complète de cdn.jsdelivr.net ou cdnjs.cloudflare.com, en version « classique », pas en module."
)
FOR_A_GAME = (
    "\n5. Pour un jeu : un écran de départ avec les commandes écrites, un vrai début, un score, des vies ou un but, une "
    "fin, « rejouer » sans recharger la page, des sons faits avec l'API Web Audio, et des effets quand il se passe "
    "quelque chose. La physique avance par petits pas de temps fixes (au moins 4 par image s'il y a une balle rapide, pour "
    "qu'elle ne traverse pas les murs), les chocs tiennent compte de la vitesse de ce qui frappe, et rien ne reste coincé. "
    "Les touches répondent tout de suite ; empêche la page de défiler avec elles."
)


FOR_A_PROGRAM = (
    "[Ce que la personne attend : un résultat fini, qui marche chez elle. Pas une ébauche.\n"
    "1. S'il y a déjà un projet, regarde-le d'abord (fichiers, style, tests, façon de lancer) et suis ses habitudes. Sinon, "
    "prends la forme la plus simple à installer et à lancer.\n"
    "2. Avant d'écrire, fais la liste de ce que cela doit savoir faire, cas d'erreur compris : c'est ton contrat, relis-la avant "
    "de conclure. Au-delà de trois étapes, tiens-la avec « taches » et va jusqu'au bout sans demander si tu dois continuer. "
    "N'écris pas le code dans ta réflexion : écris chaque fichier une seule fois, dans ta réponse, dans un bloc "
    "```python fichier=dossier/nom.py (avec le bon langage) : Lutin l'enregistre à ta place, il n'y a ni appel d'outil à faire "
    "ni rien à échapper.\n"
    "3. Écris tout : aucun « TODO », aucune fonction vide, aucun « à compléter ». Découpe en plusieurs fichiers quand cela aide "
    "à s'y retrouver.\n"
    "4. Essaie-le : lance-le ou lance ses tests, lis ce qui s'affiche, corrige, recommence jusqu'à ce que cela marche. Jamais sur "
    "les vraies données de la personne.\n"
    "5. Si une bibliothèque ou un outil absent rendrait le résultat nettement meilleur, propose-le : l'installer est une commande "
    "que la personne accepte ou refuse.\n"
    "6. Termine court : ce que c'est, comment le lancer, ce qui a été vérifié et ce qui ne l'a pas été.]"
)


def kind(request):
    """What this request asks to create: "game" or "thing" for a page to open, "program" for code that runs, or "" for anything else."""
    text = str(request or "")[:READ]
    game, thing, program = GAME.search(text), THING.search(text), PROGRAM.search(text)
    asked = [found.start() for found in (game, thing, program) if found]
    # « write a script that renames my photos » asks to make something; « rename the page you made » does not
    if not asked or CHANGE.search(text, 0, min(asked)):
        return ""
    if not (game or thing):
        return "program"
    if LANGUAGE.search(text) and not re.search(r"\bhtml\b|navigateur|browser", text, re.I):
        return "program"
    return "game" if game else "thing"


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


# A file written in plain sight: ```python fichier=src/app.py. A longer fence may hold shorter ones (a Markdown file).
_FILE = re.compile(
    r"^(?P<fence>`{3,})[\w+#.-]*[ \t]+(?:fichier|file|path|chemin)[ \t]*=[ \t]*[\"']?(?P<path>[^\s\"'`]+)[\"']?[ \t]*\r?\n"
    r"(?P<code>.*?)^(?P=fence)[ \t]*$",
    re.S | re.M | re.I,
)
FILES_AT_ONCE = 12


def files_in(answer):
    """([(path, content)], the rest of the answer) for the files a model wrote in its answer with their path. Writing long
    code inside the text of a call means escaping every quote and every line: local models spend their thoughts on it, and
    often fail."""
    text = str(answer or "")
    found = list(_FILE.finditer(text))[:FILES_AT_ONCE]
    if not found:
        return [], text
    rest = text
    for one in reversed(found):
        rest = rest[: one.start()].rstrip() + "\n\n" + rest[one.end() :].lstrip()
    return [(one.group("path"), one.group("code")) for one in found], rest.strip()


def instruction(asked):
    """What is added to the request, "" for anything that is not a creation."""
    if asked == "program":
        return FOR_A_PROGRAM
    return BRIEF + (FOR_A_GAME if asked == "game" else "") + "]" if asked else ""
