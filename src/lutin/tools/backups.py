"""Backups of the files the assistant changes (one folder per request, so a whole request can be undone) and the
clean-up that keeps the data folder under its cap."""

import hashlib
import json
import os
import shutil
import time
from datetime import datetime
from pathlib import Path

from .. import core as _m
from .paths import rel


def file_sha(f):
    return hashlib.sha1(Path(f).read_bytes()).hexdigest() if Path(f).is_file() else None


def back_up(f, ctx=None):
    """Copie le fichier avant modification : donnees/sauvegardes/<demande>/<chemin relatif>. Renvoie l'emplacement.
    Pendant une demande (ctx["tour"]), toutes les sauvegardes vont dans le même dossier et seule la version d'AVANT la demande est gardée ;
    la liste des fichiers touchés est inscrite dans _tour.json, ce qui permet d'annuler toute la demande d'un clic."""
    tour_ = (ctx or {}).get("tour")
    dossier = _m.DATA / "sauvegardes" / (tour_["id"] if tour_ else datetime.now().strftime("%Y%m%d-%H%M%S"))
    cible = dossier / rel(f)
    if tour_ is not None:
        if rel(f) in tour_["fichiers"]:  # déjà sauvegardé pendant cette demande : la version d'origine est celle-là
            return str(cible) if cible.is_file() else ""
        tour_["fichiers"][rel(f)] = {"avant": f.is_file(), "apres": None}
    if not f.is_file():
        return ""
    cible.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(f, cible)
    return str(cible)


def record_after(ctx, f):
    """Après l'écriture : on retient l'empreinte du fichier (pour ne pas écraser une modification faite ensuite à la main) et on met à jour _tour.json."""
    tour_ = (ctx or {}).get("tour")
    if tour_ is None or rel(f) not in tour_["fichiers"]:
        return
    tour_["fichiers"][rel(f)]["apres"] = file_sha(f)
    _m.write_atomic(
        _m.DATA / "sauvegardes" / tour_["id"] / "_tour.json",
        json.dumps(
            {"id": tour_["id"], "conversation": tour_["conversation"], "fichiers": tour_["fichiers"], "annule": False},
            ensure_ascii=False,
            indent=1,
        ),
    )


BACKUP_DAYS = 60


def purge_backups():
    """Au démarrage : supprime les sauvegardes de fichiers vieilles de plus de 60 jours (donnees/sauvegardes/<date>/...)."""
    dossier = _m.DATA / "sauvegardes"
    limite = time.time() - BACKUP_DAYS * 86400
    try:
        anciens = [d for d in dossier.iterdir() if d.is_dir() and d.stat().st_mtime < limite]
    except OSError:
        return 0
    for d in anciens:
        shutil.rmtree(d, ignore_errors=True)
    if anciens:
        _m.log_event(f"{len(anciens)} ancienne(s) sauvegarde(s) supprimée(s) (plus de {BACKUP_DAYS} jours).")
    return len(anciens)


PURGE = {"derniere": 0.0}


def folder_bytes(d):
    total = 0
    for racine, _, noms in os.walk(str(d)):
        for n in noms:
            try:
                total += os.path.getsize(os.path.join(racine, n))
            except OSError:
                pass
    return total


def clean_orphans():
    """Retire les fiches de suivi, archives, index par le sens et options des conversations qui n'existent plus. Les conversations sont dans la base
    (ADR 0017), plus les fichiers de la 0.x pas encore importés : lister le seul dossier conversations/ effaçait tout ce qui accompagne les conversations
    de la base. Si la base ne se lit pas, rien n'est retiré : mieux vaut un reste qu'une perte. Renvoie False dans ce cas."""
    import sqlite3
    from .. import archive, embeddings, progress_sheet, store

    ids = {
        c.stem for c in (_m.DATA / "conversations").glob("*.json")
    }  # les fichiers d'abord : un import entre les deux lectures met la conversation dans la base
    try:
        ids |= set(store.ids())
    except (sqlite3.Error, OSError) as erreur:
        _m.log_event(f"Nettoyage des restes de conversations sauté : la base ne se lit pas ({erreur!r})")
        return False
    progress_sheet.clean_orphans(ids)
    archive.clean_orphans(ids)
    embeddings.clean_orphans(ids)
    _m.options_clean_orphans(ids)
    return True


def purge_data():
    """Garde donnees/ sous le plafond réglé (Réglages) : efface d'abord les restes temporaires, puis les plus anciennes sauvegardes de fichiers.
    Ne touche jamais aux conversations, ni aux 5 sauvegardes les plus récentes, ni à celles dont dépend un bouton « Annuler »."""
    PURGE["derniere"] = time.time()
    plafond = int(_m.settings()["plafond_donnees_go"] * _m.GB)
    for motif in ("verif-*.js", "commit-*.txt", "autotest-*.tmp"):
        for f in _m.DATA.glob(motif):
            try:
                if time.time() - f.stat().st_mtime > 3600:
                    f.unlink()
            except OSError:
                pass
    try:
        from .. import images, attachments

        images.clean()
        attachments.clean()
        clean_orphans()
    except OSError:
        pass
    _m.SIZE_CACHE.pop(str(_m.DATA), None)
    taille = _m.folder_size(_m.DATA, delai=10)
    if taille <= plafond:
        return 0
    dossier = _m.DATA / "sauvegardes"
    try:
        anciens = sorted((d for d in dossier.iterdir() if d.is_dir()), key=lambda d: d.stat().st_mtime)
    except OSError:
        return 0
    protegees = {d.name for d in anciens[-5:]}
    from .. import store

    for c in store.every():
        info = c.get("annulable")
        if info:
            protegees.add(info.get("id"))
    supprimes = 0
    for d in anciens:
        if d.name in protegees:
            continue
        taille -= folder_bytes(d)
        shutil.rmtree(d, ignore_errors=True)
        supprimes += 1
        if taille <= plafond * 0.8:
            break
    _m.SIZE_CACHE.pop(str(_m.DATA), None)
    _m.log_event(
        f"Dossier de données au-dessus du plafond ({round(plafond / _m.GB, 1)} Go) : {supprimes} ancienne(s) sauvegarde(s) supprimée(s)."
    )
    return supprimes
