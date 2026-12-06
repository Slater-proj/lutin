"""Models and engines: recommend, list, install, measure (bench), compare engines, engine trial, Colibri."""

import os
import sys
import time
from pathlib import Path

from .. import (
    bench,
    capability_bench,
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
    """`lutin models`: recommend, list, install, delete or look for updates of models."""
    folders, cfg = context()
    catalog = model_catalog.load(Path(folders["cache"]) / "catalogue.json")
    profile = hardware.detect()
    ollama = ollama_client.Ollama()
    if args.action == "recommander":
        # The roles belong to each engine: never a model that this engine cannot run.
        if getattr(args, "moteur", ""):
            os.environ.setdefault("LUTIN_RACINE", str(Path.home() / "Lutin"))
            os.environ.setdefault("LUTIN_DONNEES", str(folders["donnees"]))
            os.environ.setdefault("LUTIN_MEMOIRE", str(folders["memoire"]))
            from .. import core, engines, model_compat  # noqa: F401  (importing the core registers the engines)

            engine = engines.ENGINES.get(args.moteur)
            if engine is None:
                print(_t("Moteur inconnu : {}.").format(args.moteur), file=sys.stderr)
                return 1
            choice = model_compat.roles_for(profile, catalog, engine)
        else:
            choice = model_selection.choose(profile, catalog)
        print(_t("Ta machine : ") + profile.resume() + "\n")
        for role in model_catalog.ROLES:
            candidate = choice.get(role)
            title = _t(model_catalog.LABELS[role][0])
            print(
                "{:<11} {}".format(
                    title, "—" if not candidate else "{} ({:g} Go)".format(candidate.id, candidate.modele["go"])
                )
            )
            if candidate:
                print("            " + candidate.modele["phrase"])
        print(_t("\nInstaller :  lutin models install <identifiant>"))
        return 0
    if args.action == "lister":
        try:
            installed = ollama.installed()
        except ollama_client.OllamaError as error:
            print("✘ " + str(error), file=sys.stderr)
            return 1
        measures = bench.read(Path(folders["cache"]) / "bench.json")
        for entry in model_selection.list_models(profile, catalog, avance=args.avance or cfg.get("avance", False)):
            model = entry["modele"]
            state = _t("installé") if model["id"] in installed else ("tient" if entry["tient"] else "trop gros")
            print("{:<38} {:>5g} Go  {:<10} {}".format(model["id"], model["go"], state, model["phrase"]))
            if model["id"] in measures:
                print("{:<38} {}".format("", _t("mesuré ici : ") + bench.summary(measures[model["id"]])))
        return 0
    if args.action in ("installer", "supprimer") and not args.modele:
        print(_t("Indique un modèle : lutin models {} <identifiant>").format(args.action), file=sys.stderr)
        return 2
    try:
        if args.action == "installer":
            model = model_catalog.by_id(catalog).get(args.modele)
            if model and model.get("avertissement"):
                print("⚠ " + model["avertissement"])
            ollama.download(args.modele, setup_wizard.bar(setup_wizard.Es()))
            print(_t("✔ installé : ") + args.modele)
        elif args.action == "supprimer":
            ollama.delete(args.modele)
            print(_t("✔ supprimé : ") + args.modele)
        elif args.action == "maj":
            result = updates.check(profile, cfg, folders, ollama, force=True)
            for proposal in result["propositions"]:
                print("• {} : {}".format(proposal["modele"], proposal["raison"]))
            print(
                _t("Rien de nouveau.")
                if not result["propositions"]
                else _t("\nInstaller :  lutin models install <identifiant>")
            )
            for error in result["erreurs"]:
                print("(" + error + ")")
    except (ollama_client.OllamaError, offline.OfflineError) as error:
        print("✘ " + str(error), file=sys.stderr)
        return 1
    return 0


def command_bench_engines(args):
    """`lutin bench-engines`: compare the available engines (Ollama, llama.cpp) on the same model.

    Keeps a readable result that can be shared (see engine_bench.py).
    """
    folders, cfg = context()
    os.environ.setdefault("LUTIN_RACINE", str(Path.home() / "Lutin"))
    os.environ.setdefault("LUTIN_DONNEES", str(folders["donnees"]))
    os.environ.setdefault("LUTIN_MEMOIRE", str(folders["memoire"]))
    from .. import core, engine_bench  # noqa: F401  (importing the core registers the engines)

    profile = hardware.detect()
    model = args.modele or cfg["modeles"]["choisis"].get("polyvalent") or ""
    if not model:
        print(_t("Aucun modèle à mesurer : indique-le (lutin bench-engines <modèle>)."), file=sys.stderr)
        return 1
    print(
        _t("Comparaison des moteurs avec {} ({}, environ {})…").format(
            model, args.mode, "1 minute" if args.mode == "rapide" else "5 minutes"
        )
    )
    result = engine_bench.compare(
        model, args.mode, profile, progression=lambda text, i, n: print(f"  {text} ({i + 1}/{n})")
    )
    print(engine_bench.readable(result))
    if result["moteurs"]:
        engine_bench.save(folders["donnees"], result)
    if args.sortie:
        Path(args.sortie).write_text(engine_bench.export(result), encoding="utf-8")
        print(_t("Résultat écrit dans {} (rien de personnel : à partager tel quel).").format(args.sortie))
    return 0 if result["moteurs"] and all(item["ok"] for item in result["moteurs"]) else 1


def command_trial_engine(args):
    """`lutin engine-trial`: do for real, on this machine, what Lutin does with an engine, and write a report.

    See engine_trial.py.
    """
    folders, cfg = context()
    active = workspaces.active(cfg)
    os.environ.setdefault("LUTIN_RACINE", str(active["chemin"] if active else Path.home() / "Lutin"))
    os.environ.setdefault("LUTIN_DONNEES", str(folders["donnees"]))
    os.environ.setdefault("LUTIN_MEMOIRE", str(folders["memoire"]))
    from .. import core, engine_trial, engines, llamacpp_engine  # noqa: F401  (importing the core registers the engines)

    engine = engines.by_id(args.moteur)
    if args.variante:
        llamacpp_engine.configure(engine.id, variante=args.variante)
    if args.dossier:
        try:
            llamacpp_engine.set_folder(engine.id, args.dossier)
        except ValueError as error:
            print("✘ " + str(error), file=sys.stderr)
            return 1
    timestamp = time.strftime("%Y%m%d-%H%M%S")
    report_path = Path(folders["donnees"]) / "essais" / f"essai-{engine.id}-{timestamp}.json"
    result = engine_trial.run(
        {
            "modele": args.modele,
            "modele_local": args.modele_local,
            "modele_test": args.modele_test,
            "oui": args.oui,
            "sans_outils": args.sans_outils,
            "ctx": args.ctx,
        },
        engine,
        chemin_rapport=report_path,
    )
    return 0 if result["reussi"] else 1


def command_bench(args):
    """`lutin bench`: measure one or more models on this machine (speed, tools, code, French)."""
    folders, cfg = context()
    # The bench does not depend on Ollama: any engine of Lutin is measured the same way.
    if getattr(args, "moteur", "ollama") != "ollama":
        os.environ.setdefault("LUTIN_RACINE", str(Path.home() / "Lutin"))
        os.environ.setdefault("LUTIN_DONNEES", str(folders["donnees"]))
        os.environ.setdefault("LUTIN_MEMOIRE", str(folders["memoire"]))
        from .. import core, engines  # noqa: F401  (importing the core registers the engines)

        engine = engines.ENGINES.get(args.moteur)
        if engine is None:
            print(_t("Moteur inconnu : {}.").format(args.moteur), file=sys.stderr)
            return 1
        try:
            backend, installed = bench.EngineAdapter(engine), set(engine.models()["installes"])
        except (ValueError, OSError) as error:
            print("✘ " + str(error), file=sys.stderr)
            return 1
    else:
        backend = ollama_client.Ollama()
        try:
            installed = backend.installed()
        except ollama_client.OllamaError as error:
            print("✘ " + str(error), file=sys.stderr)
            return 1
    targets = args.modeles or [cfg["modeles"]["choisis"].get("polyvalent") or next(iter(installed), "")]
    if not targets or not targets[0]:
        print(_t("Aucun modèle installé à mesurer."), file=sys.stderr)
        return 1
    if args.capacites:
        return _bench_capabilities(backend, targets, installed, args, Path(folders["cache"]) / "capabilities.json")
    hardware_summary = hardware.detect().resume()
    code = 0
    for model in targets:
        if model not in installed:
            print(_t("✘ {} n'est pas installé.").format(model), file=sys.stderr)
            code = 1
            continue
        print(
            _t("Mesure de {} ({})…").format(
                model, "vitesse seulement" if args.rapide else "banc complet, quelques minutes"
            )
        )
        measure = bench.run(
            backend,
            model,
            rapide=args.rapide,
            resume_machine=hardware_summary,
            progression=lambda nom, i, n: print(f"  {_t(nom)} ({i + 1}/{n})"),
        )
        bench.save(Path(folders["cache"]) / "bench.json", measure)
        print("  → " + bench.summary(measure))
        if measure["notes"]:
            print(
                _t("  Notes mesurées (indicatives, une vingtaine de questions) : ")
                + ", ".join(
                    f"{_t(model_catalog.LABELS[role][0]).lower()} {n}/10" for role, n in measure["notes"].items()
                )
            )
        if measure.get("erreur"):
            print(_t("  ⚠ Mesure incomplète : ") + measure["erreur"])
            code = 1
        if args.exporter:
            print(bench.export(measure))
    return code


def _bench_capabilities(backend, targets, installed, args, path):
    """`lutin bench --capabilities`: the capability bench (tool calls, schema, planning, code, search, French,
    instructions, loops) of each model, kept in `path` and shown with its failed tests."""
    chosen = [name.strip() for name in (args.seulement or "").split(",") if name.strip()]
    unknown = [name for name in chosen if name not in capability_bench.CAPABILITIES]
    if unknown:
        print(
            _t("Capacité inconnue : {} (choix : {}).").format(
                ", ".join(unknown), ", ".join(capability_bench.CAPABILITIES)
            ),
            file=sys.stderr,
        )
        return 2
    code = 0
    for model in targets:
        if model not in installed:
            print(_t("✘ {} n'est pas installé.").format(model), file=sys.stderr)
            code = 1
            continue
        print(_t("Mesure des capacités de {} (quelques minutes)…").format(model))
        result = capability_bench.run(
            backend,
            model,
            capabilities=chosen or None,
            speed=args.vitesse,
            engine=args.moteur,
            progress=lambda name, i, n: print(f"  {name} ({i + 1}/{n})"),
        )
        capability_bench.save(path, result)
        print(capability_bench.readable(result))
        if result["errors"]:
            print(_t("  ⚠ Mesure incomplète : ") + "; ".join(f"{k} : {v}" for k, v in result["errors"].items()))
            code = 1
        if args.exporter:
            print(capability_bench.export(result))
    return code


def command_colibri(args):
    """`lutin colibri`: install, start and stop Colibri (experimental).

    Nothing runs without this command, and the server listens on 127.0.0.1 only.
    """
    from .. import colibri

    try:
        if args.action == "installer":
            version, root = colibri.install(args.version_colibri)
            print(_t("✔ Colibri {} installé dans {}").format(version, root))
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
            found = colibri.installed()
            print(_t("Colibri {} installé dans {}").format(*found) if found else _t("Colibri n'est pas installé."))
            print(
                _t("Répond sur le port {} : {}").format(
                    args.port, _t("oui") if colibri.responds(args.port) else _t("non")
                )
            )
    except (ValueError, OSError) as error:
        print("✘ " + str(error), file=sys.stderr)
        return 1
    return 0
