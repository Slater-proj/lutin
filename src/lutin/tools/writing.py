"""Writing tools: write a text file without damaging its encoding or line endings, create a document (Markdown, PDF,
Word...), and the common back-up, write and check step."""

from .. import core as _m
from ..i18n import t as _t
from .approvals import difference, refusal
from .backups import back_up, record_after
from .paths import rel, safe_path
from .syntax_check import CHECK_DONE, check_syntax


def read_exact(f):
    """Lit un fichier texte sans rien abîmer : renvoie (texte avec \\n partout, fin de ligne d'origine « \\r\\n » ou « \\n »).
    Un fichier qui n'est pas de l'UTF-8 valide est refusé (l'écrire le corromprait)."""
    if f.stat().st_size > 5_000_000:
        raise _m.ToolError(_t("{} est trop gros pour être modifié par l'assistant (plus de 5 Mo).").format(rel(f)))
    try:
        texte = f.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        raise _m.ToolError(
            _t(
                "{} n'est pas de l'UTF-8 valide (ancien encodage ?) : je ne le modifie pas pour ne pas le corrompre. Demande à l'utilisateur de le convertir."
            ).format(rel(f))
        )
    crlf = texte.count("\r\n")
    seuls = texte.count("\n") - crlf
    return texte.replace("\r\n", "\n"), ("\r\n" if crlf and crlf >= seuls else "\n")


def write_exact(f, texte, eol):
    texte = texte.replace("\r\n", "\n")
    if eol == "\r\n":
        texte = texte.replace("\n", "\r\n")
    f.write_bytes(texte.encode("utf-8"))


def write_tool(chemin, contenu, ctx):
    f = safe_path(chemin, ecriture=True)
    if len(contenu) > 400_000:
        raise _m.ToolError(_t("Contenu trop long (400 000 caractères au maximum)."))
    contenu = contenu.replace("\r\n", "\n")
    if f.is_file():
        avant, eol = read_exact(f)
    else:
        avant, eol = (
            "",
            ("\r\n" if f.suffix.lower() in (".bat", ".cmd", ".ps1") else "\n"),
        )  # les scripts Windows restent en CRLF
    if not ctx["accord"](
        "Écrire " + rel(f),
        _t("Remplace tout le fichier ({} caractères).").format(len(contenu))
        if avant
        else _t("Crée le fichier ({} caractères).").format(len(contenu)),
        difference(avant, contenu, rel(f)),
        auto=ctx["auto_ecriture"],
    ):
        return refusal(ctx, _t("Refusé par l'utilisateur : rien n'a été écrit."))
    return write_and_check(f, contenu, eol, ctx, _t("Écrit : {} ({} caractères).").format(rel(f), len(contenu)))


DOCUMENT_TEXTS = (".md", ".txt", ".html", ".htm", ".csv")


def document_tool(chemin, contenu, titre, ctx):
    """Crée un document : Markdown, texte, HTML, CSV (écrits tels quels) ou PDF et Word (.docx), construits à partir d'un texte en Markdown simple (voir documents.py). Le résultat est relu avant d'être annoncé."""
    from .. import documents, text_extraction

    f = safe_path(chemin, ecriture=True)
    ext = f.suffix.lower()
    if ext in DOCUMENT_TEXTS:
        avant = f.stat().st_mtime_ns if f.is_file() else None
        res = write_tool(chemin, contenu, ctx)
        if f.is_file() and f.stat().st_mtime_ns != avant:  # le fichier a vraiment été écrit (pas refusé, pas simulé)
            if str(f) not in ctx.setdefault("fichiers_joints", []):
                ctx["fichiers_joints"].append(str(f))
        return res
    fabrique = documents.FORMATS.get(ext)
    if fabrique is None:
        raise _m.ToolError(
            _t("Format non géré : {}. Formats possibles : .md, .txt, .html, .csv, .pdf, .docx.").format(
                ext or _t("(sans extension)")
            )
        )
    if len(contenu) > documents.MAX_SIZE:
        raise _m.ToolError(_t("Contenu trop long ({} caractères au maximum).").format(documents.MAX_SIZE))
    octets = fabrique(contenu, str(titre or "").strip()[:150])
    if not ctx["accord"](
        _t("Créer ") + rel(f),
        _t("{} ({} caractères de texte, {} Ko).").format(
            _t("Remplace le document") if f.is_file() else _t("Crée le document"), len(contenu), len(octets) // 1024 + 1
        ),
        "",
        auto=ctx["auto_ecriture"],
    ):
        return refusal(ctx, _t("Refusé par l'utilisateur : rien n'a été écrit."))
    for dossier_ecrit in (f.parent, _m.DATA):
        d = _m.disk_space(dossier_ecrit)
        if d and d["libre"] < 300 * 1024**2:
            raise _m.ToolError(
                _t("Le disque {} est presque plein ({} libres) : je n'écris pas. Fais de la place d'abord.").format(
                    d["racine"], _m.gb(d["libre"])
                )
            )
    copie = back_up(f, ctx)
    f.parent.mkdir(parents=True, exist_ok=True)
    provisoire = f.with_name(f.name + ".tmp")
    provisoire.write_bytes(octets)
    provisoire.replace(f)
    record_after(ctx, f)
    ctx.setdefault("fichiers_joints", []).append(str(f))
    suite = _t(" Ancienne version sauvegardée dans ") + copie + "." if copie else ""
    try:
        relu = sum(len(texte) for _, texte in text_extraction.parts(str(f)))
    except text_extraction.ExtractionError as erreur:
        return _t("Écrit : {} ({} Ko).{}\n⚠ Le document n'a pas pu être relu : {}").format(
            rel(f), len(octets) // 1024 + 1, suite, erreur
        )
    return _t("Écrit : {} ({} Ko, relu : {} caractères de texte).{}").format(
        rel(f), len(octets) // 1024 + 1, relu, suite
    )


def write_and_check(f, texte, eol, ctx, message):
    """Sauvegarde, écrit, puis contrôle la syntaxe et le dit au modèle tout de suite (il peut corriger sans que l'utilisateur ait à le remarquer)."""
    for dossier_ecrit in (
        f.parent,
        _m.DATA,
    ):  # pas d'écriture sur un disque presque plein (fichier tronqué, sauvegarde impossible)
        d = _m.disk_space(dossier_ecrit)
        if d and d["libre"] < 300 * 1024**2:
            raise _m.ToolError(
                _t(
                    "Le disque {} est presque plein ({} libres) : je n'écris pas pour ne pas abîmer le fichier. Fais de la place d'abord."
                ).format(d["racine"], _m.gb(d["libre"]))
            )
    copie = back_up(f, ctx)
    cree = not f.exists()
    f.parent.mkdir(parents=True, exist_ok=True)
    write_exact(f, texte, eol)
    if cree and ctx is not None and str(f) not in ctx.setdefault("fichiers_joints", []):
        ctx["fichiers_joints"].append(
            str(f)
        )  # tout fichier créé est tracé (carte sous le message + Réglages > Fichiers créés) ; un fichier seulement modifié existait déjà
        message += _t(" Chemin complet : {}.").format(f)
    record_after(ctx, f)
    _m.PLAN["valide"] = False  # le plan sera reconstruit au prochain tour
    erreur = check_syntax(f, texte.replace("\r\n", "\n"))
    suite = _t(" Ancienne version sauvegardée dans ") + copie + "." if copie else ""
    if erreur:
        return _t(
            "{}{}\n⚠ ERREUR DE SYNTAXE : {}\nLe fichier est écrit tel quel : corrige-la maintenant avec « modifier » avant de continuer."
        ).format(message, suite, erreur)
    return "{}{}{}".format(
        message,
        suite,
        _t("\nVérification : syntaxe correcte.")
        if f.suffix.lower() in (".py", ".json", ".js", ".html") and CHECK_DONE.get(rel(f))
        else "",
    )
