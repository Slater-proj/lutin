"""Models and engines: recommend, list, install, measure (bench), compare engines, engine trial, Colibri."""

import os
import sys
import time
from pathlib import Path

from .. import (
    bench,
    model_catalog,
    offline,
    setup_wizard,
    hardware,
    updates,
    ollama_client,
    model_selection,
    workspaces,
)
from ..i18n import t as _t
from .installation import context


def command_models(args):
    d, cfg = context()
    cat = model_catalog.load(Path(d["cache"]) / "catalogue.json")
    profil = hardware.detect()
    o = ollama_client.Ollama()
    if args.action == "recommander":
        if getattr(
            args, "moteur", ""
        ):  # les rôles sont propres à chaque moteur : jamais un modèle que ce moteur ne sait pas faire tourner
            os.environ.setdefault("LUTIN_RACINE", str(Path.home() / "Lutin"))
            os.environ.setdefault("LUTIN_DONNEES", str(d["donnees"]))
            os.environ.setdefault("LUTIN_MEMOIRE", str(d["memoire"]))
            from .. import model_compat, core as _moteur, engines  # noqa: F401  (importer le moteur enregistre les moteurs)

            mo = engines.ENGINES.get(args.moteur)
            if mo is None:
                print(_t("Moteur inconnu : {}.").format(args.moteur), file=sys.stderr)
                return 1
            choix = model_compat.roles_for(profil, cat, mo)
        else:
            choix = model_selection.choose(profil, cat)
        print(_t("Ta machine : ") + profil.resume() + "\n")
        for role in model_catalog.ROLES:
            c = choix.get(role)
            titre = _t(model_catalog.LABELS[role][0])
            print("{:<11} {}".format(titre, "—" if not c else "{} ({:g} Go)".format(c.id, c.modele["go"])))
            if c:
                print("            " + c.modele["phrase"])
        print(_t("\nInstaller :  lutin models install <identifiant>"))
        return 0
    if args.action == "lister":
        try:
            installes = o.installes()
        except ollama_client.OllamaError as e:
            print("✘ " + str(e), file=sys.stderr)
            return 1
        mesures = bench.read(Path(d["cache"]) / "bench.json")
        for x in model_selection.list_models(profil, cat, avance=args.avance or cfg.get("avance", False)):
            m = x["modele"]
            etat = _t("installé") if m["id"] in installes else ("tient" if x["tient"] else "trop gros")
            print("{:<38} {:>5g} Go  {:<10} {}".format(m["id"], m["go"], etat, m["phrase"]))
            if m["id"] in mesures:
                print("{:<38} {}".format("", _t("mesuré ici : ") + bench.summary(mesures[m["id"]])))
        return 0
    if args.action in ("installer", "supprimer") and not args.modele:
        print(_t("Indique un modèle : lutin models {} <identifiant>").format(args.action), file=sys.stderr)
        return 2
    try:
        if args.action == "installer":
            m = model_catalog.by_id(cat).get(args.modele)
            if m and m.get("avertissement"):
                print("⚠ " + m["avertissement"])
            o.telecharger(args.modele, setup_wizard.bar(setup_wizard.Es()))
            print(_t("✔ installé : ") + args.modele)
        elif args.action == "supprimer":
            o.supprimer(args.modele)
            print(_t("✔ supprimé : ") + args.modele)
        elif args.action == "maj":
            r = updates.check(profil, cfg, d, o, force=True)
            for p in r["propositions"]:
                print("• {} : {}".format(p["modele"], p["raison"]))
            print(
                _t("Rien de nouveau.")
                if not r["propositions"]
                else _t("\nInstaller :  lutin models install <identifiant>")
            )
            for e in r["erreurs"]:
                print("(" + e + ")")
    except (ollama_client.OllamaError, offline.OfflineError) as e:
        print("✘ " + str(e), file=sys.stderr)
        return 1
    return 0


def command_bench_engines(args):
    """Compare les moteurs disponibles (Ollama, llama.cpp) sur le même modèle et conserve un résultat lisible et partageable (voir engine_bench.py)."""
    d, cfg = context()
    os.environ.setdefault("LUTIN_RACINE", str(Path.home() / "Lutin"))
    os.environ.setdefault("LUTIN_DONNEES", str(d["donnees"]))
    os.environ.setdefault("LUTIN_MEMOIRE", str(d["memoire"]))
    from .. import engine_bench, core as _moteur  # noqa: F401  (importer le moteur enregistre les moteurs)

    profil = hardware.detect()
    modele = args.modele or cfg["modeles"]["choisis"].get("polyvalent") or ""
    if not modele:
        print(_t("Aucun modèle à mesurer : indique-le (lutin bench-engines <modèle>)."), file=sys.stderr)
        return 1
    print(
        _t("Comparaison des moteurs avec {} ({}, environ {})…").format(
            modele, args.mode, "1 minute" if args.mode == "rapide" else "5 minutes"
        )
    )
    r = engine_bench.compare(
        modele, args.mode, profil, progression=lambda texte, i, n: print(f"  {texte} ({i + 1}/{n})")
    )
    print(engine_bench.readable(r))
    if r["moteurs"]:
        engine_bench.save(d["donnees"], r)
    if args.sortie:
        Path(args.sortie).write_text(engine_bench.export(r), encoding="utf-8")
        print(_t("Résultat écrit dans {} (rien de personnel : à partager tel quel).").format(args.sortie))
    return 0 if r["moteurs"] and all(m["ok"] for m in r["moteurs"]) else 1


def command_trial_engine(args):
    """Fait pour de vrai, sur cette machine, ce que Lutin fait avec un moteur (voir engine_trial.py) et écrit un rapport."""
    d, cfg = context()
    actif = workspaces.active(cfg)
    os.environ.setdefault("LUTIN_RACINE", str(actif["chemin"] if actif else Path.home() / "Lutin"))
    os.environ.setdefault("LUTIN_DONNEES", str(d["donnees"]))
    os.environ.setdefault("LUTIN_MEMOIRE", str(d["memoire"]))
    from .. import engine_trial, core as _moteur, llamacpp_engine, engines  # noqa: F401  (importer le moteur enregistre les moteurs)

    mo = engines.by_id(args.moteur)
    if args.variante:
        llamacpp_engine.configure(mo.id, variante=args.variante)
    if args.dossier:
        try:
            llamacpp_engine.set_folder(mo.id, args.dossier)
        except ValueError as e:
            print("✘ " + str(e), file=sys.stderr)
            return 1
    horodatage = time.strftime("%Y%m%d-%H%M%S")
    rapport = Path(d["donnees"]) / "essais" / f"essai-{mo.id}-{horodatage}.json"
    resultat = engine_trial.run(
        {
            "modele": args.modele,
            "modele_local": args.modele_local,
            "modele_test": args.modele_test,
            "oui": args.oui,
            "sans_outils": args.sans_outils,
            "ctx": args.ctx,
        },
        mo,
        chemin_rapport=rapport,
    )
    return 0 if resultat["reussi"] else 1


def command_bench(args):
    d, cfg = context()
    if (
        getattr(args, "moteur", "ollama") != "ollama"
    ):  # le banc ne dépend pas d'Ollama : n'importe quel moteur de Lutin se mesure de la même façon
        os.environ.setdefault("LUTIN_RACINE", str(Path.home() / "Lutin"))
        os.environ.setdefault("LUTIN_DONNEES", str(d["donnees"]))
        os.environ.setdefault("LUTIN_MEMOIRE", str(d["memoire"]))
        from .. import core as _moteur, engines  # noqa: F401  (importer le moteur enregistre les moteurs)

        mo = engines.ENGINES.get(args.moteur)
        if mo is None:
            print(_t("Moteur inconnu : {}.").format(args.moteur), file=sys.stderr)
            return 1
        try:
            o, installes = bench.EngineAdapter(mo), set(mo.modeles()["installes"])
        except (ValueError, OSError) as e:
            print("✘ " + str(e), file=sys.stderr)
            return 1
    else:
        o = ollama_client.Ollama()
        try:
            installes = o.installes()
        except ollama_client.OllamaError as e:
            print("✘ " + str(e), file=sys.stderr)
            return 1
    cibles = args.modeles or [cfg["modeles"]["choisis"].get("polyvalent") or next(iter(installes), "")]
    if not cibles or not cibles[0]:
        print(_t("Aucun modèle installé à mesurer."), file=sys.stderr)
        return 1
    resume = hardware.detect().resume()
    code = 0
    for m in cibles:
        if m not in installes:
            print(_t("✘ {} n'est pas installé.").format(m), file=sys.stderr)
            code = 1
            continue
        print(
            _t("Mesure de {} ({})…").format(m, "vitesse seulement" if args.rapide else "banc complet, quelques minutes")
        )
        mesure = bench.run(
            o,
            m,
            rapide=args.rapide,
            resume_machine=resume,
            progression=lambda nom, i, n: print(f"  {_t(nom)} ({i + 1}/{n})"),
        )
        bench.save(Path(d["cache"]) / "bench.json", mesure)
        print("  → " + bench.summary(mesure))
        if mesure["notes"]:
            print(
                _t("  Notes mesurées (indicatives, une vingtaine de questions) : ")
                + ", ".join(f"{_t(model_catalog.LABELS[r][0]).lower()} {n}/10" for r, n in mesure["notes"].items())
            )
        if mesure.get("erreur"):
            print(_t("  ⚠ Mesure incomplète : ") + mesure["erreur"])
            code = 1
        if args.exporter:
            print(bench.export(mesure))
    return code


def command_colibri(args):
    """Aide à Colibri, expérimentale : rien ne tourne sans cette commande, et le serveur n'écoute que sur 127.0.0.1."""
    from .. import colibri

    try:
        if args.action == "installer":
            version, racine = colibri.install(args.version_colibri)
            print(_t("✔ Colibri {} installé dans {}").format(version, racine))
            print(
                _t(
                    "Étape suivante : prépare un modèle avec « coli setup » ou « coli import » (voir la documentation de Colibri), puis : lutin colibri start --model <dossier>"
                )
            )
        elif args.action == "demarrer":
            if not args.modele:
                print(
                    "✘ " + _t("Indique le dossier de modèle : lutin colibri start --model <dossier>"), file=sys.stderr
                )
                return 1
            colibri.start(args.modele, args.port)
            print(
                _t(
                    "✔ Colibri répond sur http://127.0.0.1:{}/v1 : dans les réglages, choisis « Serveur compatible OpenAI » puis Colibri dans les serveurs connus."
                ).format(args.port)
            )
        elif args.action == "arreter":
            print(
                _t("✔ Colibri arrêté.")
                if colibri.stop(args.port)
                else _t("Colibri n'a pas confirmé l'arrêt (déjà arrêté ?).")
            )
        else:
            trouve = colibri.installed()
            print(_t("Colibri {} installé dans {}").format(*trouve) if trouve else _t("Colibri n'est pas installé."))
            print(
                _t("Répond sur le port {} : {}").format(
                    args.port, _t("oui") if colibri.responds(args.port) else _t("non")
                )
            )
    except (ValueError, OSError) as e:
        print("✘ " + str(e), file=sys.stderr)
        return 1
    return 0
