"""Writing tools: write a text file without damaging its encoding or line endings, create a document (Markdown, PDF,
Word...), and the common back-up, write and check step."""

import time

from ..core_proxy import lazy_core as _m  # core imports this module back: see core_proxy
from .. import failures, skill_versions
from ..i18n import t as _t
from .approvals import difference, refusal
from .backups import back_up, record_after, undo_note
from .page_check import noted
from .paths import rel, safe_path
from .syntax_check import CHECK_DONE, check_syntax
from .work_check import wrote


WRITE_RETRIES = (0.2, 0.6, 1.5)  # seconds before each new attempt when the system refuses the file


def read_exact(f):
    """Read a text file without damaging anything: return (text with LF line ends everywhere, original line ending).

    The original line ending is CRLF or LF. A file that is not valid UTF-8 is refused (writing it would corrupt it).
    """
    if f.stat().st_size > 5_000_000:
        raise _m.ToolError(_t("{} est trop gros pour être modifié par l'assistant (plus de 5 Mo).").format(rel(f)))
    try:
        text = f.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        raise _m.ToolError(
            _t(
                "{} n'est pas de l'UTF-8 valide (ancien encodage ?) : je ne le modifie pas pour ne pas le corrompre. Demande à l'utilisateur de le convertir."
            ).format(rel(f))
        ) from None
    crlf = text.count("\r\n")
    lone_lf = text.count("\n") - crlf
    return text.replace("\r\n", "\n"), ("\r\n" if crlf and crlf >= lone_lf else "\n")


def write_exact(f, texte, eol):
    """Write `texte` as UTF-8 bytes with the line ending `eol` (CRLF or LF)."""
    texte = texte.replace("\r\n", "\n")
    if eol == "\r\n":
        texte = texte.replace("\n", "\r\n")
    write_patiently(f, texte.encode("utf-8"))


def write_patiently(f, content):
    """Write these bytes, trying again for a moment when another program holds the file."""
    for wait in (*WRITE_RETRIES, None):
        try:
            f.write_bytes(content)
            return
        except PermissionError as error:
            # an antivirus, an editor or a network drive holds the file for a moment
            if wait is None:
                raise _m.ToolError(
                    _t(
                        "{} n'a pas pu être écrit : le système refuse l'accès (fichier en lecture seule, ouvert dans un autre programme, ou droits du dossier). Rien n'a été changé. N'écris pas une copie ailleurs : dis à l'utilisateur de fermer le programme qui l'utilise ou de vérifier les droits, puis de te redemander."
                    ).format(rel(f)),
                    category=failures.PERMISSION,
                ) from error
            time.sleep(wait)


def write_tool(path, contenu, ctx):
    """Write a whole text file after the user's approval (creating it or replacing it), then check its syntax."""
    f = safe_path(path, ecriture=True)
    if len(contenu) > 400_000:
        raise _m.ToolError(_t("Contenu trop long (400 000 caractères au maximum)."))
    contenu = contenu.replace("\r\n", "\n")
    if f.is_file():
        before, eol = read_exact(f)
    else:
        # Windows scripts stay in CRLF
        before, eol = (
            "",
            ("\r\n" if f.suffix.lower() in (".bat", ".cmd", ".ps1") else "\n"),
        )
    if f.is_file() and before == contenu:  # nothing to approve, and nothing the model may then call « done »
        raise _m.ToolError(
            _t(
                "Rien ne changerait dans {} : ce contenu est déjà le sien. S'il fallait y corriger quelque chose, la correction n'y est pas : trouve le mot ou la ligne à changer, puis recommence."
            ).format(rel(f))
        )
    with skill_versions.gate(f, ctx, contenu) as auto:
        agreed = ctx["accord"](
            "Écrire " + rel(f),
            (
                _t("Remplace tout le fichier ({} caractères).").format(len(contenu))
                if before
                else _t("Crée le fichier ({} caractères).").format(len(contenu))
            )
            + undo_note(f),
            difference(before, contenu, rel(f)),
            auto=auto,
        )
    if not agreed:
        return refusal(ctx, _t("Refusé par l'utilisateur : rien n'a été écrit."))
    return write_and_check(f, contenu, eol, ctx, _t("Écrit : {} ({} caractères).").format(rel(f), len(contenu)))


DOCUMENT_TEXTS = (".md", ".txt", ".html", ".htm", ".csv")


def document_tool(path, contenu, titre, ctx):
    """Create a document: Markdown, text, HTML, CSV (written as they are) or PDF and Word (.docx).

    PDF and Word are built from a text in simple Markdown (see documents.py). The result is read back before it is
    announced.
    """
    from .. import creations, documents, text_extraction

    f = safe_path(path, ecriture=True)
    ext = f.suffix.lower()
    if ext in DOCUMENT_TEXTS:
        if ext in (".html", ".htm"):
            contenu = creations.page_of(contenu)
        modified_time_before = f.stat().st_mtime_ns if f.is_file() else None
        result = write_tool(path, contenu, ctx)
        # the file was really written (not refused, not simulated)
        if (
            f.is_file()
            and f.stat().st_mtime_ns != modified_time_before
            and str(f) not in ctx.setdefault("fichiers_joints", [])
        ):
            ctx["fichiers_joints"].append(str(f))
        return result
    builder = documents.FORMATS.get(ext)
    if builder is None:
        raise _m.ToolError(
            _t("Format non géré : {}. Formats possibles : .md, .txt, .html, .csv, .pdf, .docx.").format(
                ext or _t("(sans extension)")
            )
        )
    if len(contenu) > documents.MAX_SIZE:
        raise _m.ToolError(_t("Contenu trop long ({} caractères au maximum).").format(documents.MAX_SIZE))
    document_bytes = builder(contenu, str(titre or "").strip()[:150])
    with skill_versions.gate(f, ctx, contenu) as auto:
        agreed = ctx["accord"](
            _t("Créer ") + rel(f),
            _t("{} ({} caractères de texte, {} Ko).").format(
                _t("Remplace le document") if f.is_file() else _t("Crée le document"),
                len(contenu),
                len(document_bytes) // 1024 + 1,
            )
            + undo_note(f),
            "",
            auto=auto,
        )
    if not agreed:
        return refusal(ctx, _t("Refusé par l'utilisateur : rien n'a été écrit."))
    for written_folder in (f.parent, _m.DATA):
        space = _m.disk_space(written_folder)
        if space and space["libre"] < 300 * 1024**2:
            raise _m.ToolError(
                _t("Le disque {} est presque plein ({} libres) : je n'écris pas. Fais de la place d'abord.").format(
                    space["racine"], _m.gb(space["libre"])
                )
            )
    backup_path = back_up(f, ctx)
    f.parent.mkdir(parents=True, exist_ok=True)
    temp_file = f.with_name(f.name + ".tmp")
    temp_file.write_bytes(document_bytes)
    temp_file.replace(f)
    record_after(ctx, f)
    ctx.setdefault("fichiers_joints", []).append(str(f))
    backup_note = _t(" Ancienne version sauvegardée dans ") + backup_path + "." if backup_path else ""
    try:
        reread_chars = sum(len(part_text) for _, part_text in text_extraction.parts(str(f)))
    except text_extraction.ExtractionError as error:
        return _t("Écrit : {} ({} Ko).{}\n⚠ Le document n'a pas pu être relu : {}").format(
            rel(f), len(document_bytes) // 1024 + 1, backup_note, error
        )
    return _t("Écrit : {} ({} Ko, relu : {} caractères de texte).{}").format(
        rel(f), len(document_bytes) // 1024 + 1, reread_chars, backup_note
    )


def write_and_check(f, texte, eol, ctx, message):
    """Back up, write, then check the syntax and tell the model at once.

    The model can fix an error without the user having to notice it.
    """
    # no write on an almost full disk (truncated file, backup impossible)
    for written_folder in (f.parent, _m.DATA):
        space = _m.disk_space(written_folder)
        if space and space["libre"] < 300 * 1024**2:
            raise _m.ToolError(
                _t(
                    "Le disque {} est presque plein ({} libres) : je n'écris pas pour ne pas abîmer le fichier. Fais de la place d'abord."
                ).format(space["racine"], _m.gb(space["libre"]))
            )
    backup_path = back_up(f, ctx)
    created = not f.exists()
    skill_before = skill_versions.text_before(f)  # None: not a skill
    f.parent.mkdir(parents=True, exist_ok=True)
    write_exact(f, texte, eol)
    conversation = ((ctx or {}).get("conv") or {}).get("id", "")
    skill_versions.record(f, skill_before, texte, author="model", source=conversation)
    if created and ctx is not None and str(f) not in ctx.setdefault("fichiers_joints", []):
        # every created file is tracked (card under the message + Settings > Created files); a file that is only
        # modified existed already
        ctx["fichiers_joints"].append(str(f))
        message += _t(" Chemin complet : {}.").format(f)
    record_after(ctx, f)
    wrote(ctx, f)
    # the plan will be rebuilt on the next turn
    _m.PLAN["valide"] = False
    error = check_syntax(f, texte.replace("\r\n", "\n"))
    backup_note = _t(" Ancienne version sauvegardée dans ") + backup_path + "." if backup_path else ""
    if error:
        return _t(
            "{}{}\n⚠ ERREUR DE SYNTAXE : {}\nLe fichier est écrit tel quel : corrige-la maintenant avec « modifier » avant de continuer."
        ).format(message, backup_note, error)
    return "{}{}{}{}".format(
        message,
        backup_note,
        _t("\nVérification : syntaxe correcte.")
        if f.suffix.lower() in (".py", ".json", ".js", ".html") and CHECK_DONE.get(rel(f))
        else "",
        noted(f, texte.replace("\r\n", "\n"), ctx),
    )
