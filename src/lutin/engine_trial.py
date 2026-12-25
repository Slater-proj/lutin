"""A real trial of an engine: `lutin engine-trial llamacpp`.

Lutin's tests use fake servers. This trial does **for real**, on the machine where it runs, what Lutin does with an
engine: install the program, start the server with a model, check that it answers, hold a streamed conversation (first
token, speed), make a tool call, then stop cleanly. Each step says whether it worked, and the report is written to a
JSON file to attach to a written report. Nothing is downloaded without a "yes" answer (or --yes).

The trial changes nothing outside Lutin's folder (the installed engine, the downloaded models, the report)."""

import json
import os
import platform
import re
import time
from datetime import datetime
from pathlib import Path

from . import engines, gate
from .i18n import counted, language, t

# a tool-calling model, 2.5 GB, on Hugging Face
SUGGESTION = (
    "unsloth/Qwen3-4B-Instruct-2507-GGUF",
    "Qwen3-4B-Instruct-2507-Q4_K_M.gguf",
)
# 1.2 MB: it cannot say anything useful, but it proves that the server starts and answers (automatic tests)
TEST_MODEL = (
    "ggml-org/tiny-llamas",
    "stories260K.gguf",
)
TIME_TOOL = {
    "type": "function",
    "function": {
        "name": "heure",
        "description": "Donne l'heure actuelle.",
        "parameters": {"type": "object", "properties": {}},
    },
}


class Report:
    """The steps of a trial. Each step is recorded, then written to the screen through `ecrire`."""

    def __init__(self, writer):
        self.etapes, self.ecrire = [], writer

    def etape(self, nom, ok, detail="", duree=0.0, avertissement=False):
        """Records one step (`ok`: it worked; `avertissement`: a warning, not a failure) and shows it."""
        self.etapes.append(
            {
                "etape": nom,
                "ok": bool(ok),
                "avertissement": bool(avertissement),
                "detail": str(detail)[:600],
                "duree_s": round(duree, 2),
            }
        )
        sign = "⚠" if avertissement else ("✔" if ok else "✘")
        self.ecrire(
            "{} {}{}{}".format(
                sign,
                nom,
                " : " + str(detail)[:300] if detail else "",
                counted(" ({:.1f} s)", language() == "fr").format(duree) if duree >= 0.5 else "",
            )
        )

    def reussi(self):
        """True when every step worked, warnings aside."""
        return all(e["ok"] or e["avertissement"] for e in self.etapes)

    def avertissements(self):
        """The names of the steps that only raised a warning."""
        return [e["etape"] for e in self.etapes if e["avertissement"] and not e["ok"]]


def split_model(text):
    """« auteur/depot/fichier.gguf » -> (« auteur/depot », « fichier.gguf »)."""
    parts = str(text).split("/")
    if len(parts) < 3:
        raise ValueError(
            t("Écris le modèle sous la forme auteur/dépôt/fichier.gguf (par exemple {}/{}).").format(*SUGGESTION)
        )
    return "/".join(parts[:2]), "/".join(parts[2:])


def progress_bar(writer):
    """A sober progress line (one progress point every 10 %)."""
    state = {"dernier": -1, "texte": ""}

    def progression(text="", done=0, total=0):
        pct = int(100 * done / total) if total else -1
        if text != state["texte"]:
            state["texte"], state["dernier"] = text, -1
            writer("   " + str(text))
        if pct >= 0 and pct // 10 > state["dernier"] // 10:
            state["dernier"] = pct
            writer(f"   {pct} % ({done // 1_000_000} / {total // 1_000_000} Mo)")

    return progression


def linux_diagnostic(moteur):
    """On Linux, a server that does not start is often missing a library: its name is given."""
    exe = moteur.server_ready()
    if not exe or os.name == "nt":
        return ""
    import subprocess

    try:
        output = subprocess.run(["ldd", str(exe)], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    missing = [line.split("=>")[0].strip() for line in output.splitlines() if "not found" in line]
    glibc = platform.libc_ver()
    return (t("Bibliothèques manquantes : {}. ").format(", ".join(missing)) if missing else "") + t(
        "glibc du système : {}."
    ).format(" ".join(glibc))


def run(options, moteur, writer=print, entree=input, chemin_rapport=None, now=time.time):
    """Runs the trial and returns the report (a dict).

    `options`: modele ("auteur/depot/fichier.gguf"), modele_local, oui, sans_outils, ctx, modele_test."""
    rapport = Report(writer)

    def demande(question):
        return bool(options.get("oui")) or entree(question + " " + t("[o/N] ")).strip().lower() in (
            "o",
            "oui",
            "y",
            "yes",
        )

    def fin(arreter=True):
        if arreter:
            try:
                moteur.stop()
            except Exception:  # noqa: BLE001 (stopping is best effort: the report is written anyway)
                pass
        summary = {
            "date": datetime.now().isoformat(timespec="seconds"),
            "systeme": f"{platform.system()} {platform.release()}",
            "machine": platform.machine(),
            "python": platform.python_version(),
            "moteur": moteur.id,
            "version_moteur": moteur.version(),
            "reussi": rapport.reussi(),
            "etapes": rapport.etapes,
        }
        report_path = Path(chemin_rapport) if chemin_rapport else None
        if report_path is not None:
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
            writer("\n" + t("Rapport écrit : {}").format(report_path))
        if not rapport.reussi():
            writer(
                "\n"
                + t(
                    "✘ Quelque chose n'a pas fonctionné : joins le rapport ci-dessus (ou le fichier) à ton compte rendu."
                )
            )
        elif rapport.avertissements():
            writer("\n" + t("✔ L'essentiel fonctionne ; à regarder : {}.").format(", ".join(rapport.avertissements())))
        else:
            writer("\n" + t("✔ Tout a fonctionné."))
        return summary

    # 1. the machine
    # hardware detection starts in the background: wait for it, since the choice of program depends on it
    debut = now()
    profil = (engines.CONTEXT.get("profil_attendu") or engines.CONTEXT["profil"])()
    from . import llamacpp_engine as llamacpp

    systeme = llamacpp._system()
    variante = (moteur.config().get("variante") if hasattr(moteur, "config") else None) or "auto"
    chosen = variante if variante in ("cuda", "vulkan", "cpu", "metal") else llamacpp.auto_variant(profil, systeme)
    rapport.etape(
        t("Matériel détecté"),
        True,
        "{} {} · {} · {}".format(
            platform.system(),
            platform.machine(),
            profil.resume() if profil is not None else t("matériel non détecté"),
            t("version choisie : {}").format(chosen),
        ),
        now() - debut,
    )

    # 2. the program
    if moteur.server_ready() is None:
        if hasattr(moteur, "folder_info"):
            info = moteur.folder_info()
            if (
                info["propose"]
                and not info["personnalise"]
                and demande(
                    t(
                        "Installer dans {} (à côté des modèles d'Ollama, {} Go libres) plutôt que dans le dossier de Lutin ({}) ?"
                    ).format(info["propose"], info["libre_go"]["propose"], info["defaut"])
                )
            ):
                llamacpp.set_folder(moteur.id, info["propose"])
                info = moteur.folder_info()
            writer(
                t("   Dossier d'installation : {} ({} Go libres)").format(info["actuel"], info["libre_go"]["actuel"])
            )
        if not demande(t("Télécharger llama.cpp ({}), environ 25 à 700 Mo selon la carte graphique ?").format(chosen)):
            rapport.etape(t("Installation de llama.cpp"), False, t("refusée : rien n'a été téléchargé"))
            return fin(False)
        debut = now()
        try:
            moteur.install(progress_bar(writer))
            rapport.etape(t("Installation de llama.cpp"), True, moteur.version(), now() - debut)
        except (ValueError, OSError) as e:
            rapport.etape(t("Installation de llama.cpp"), False, e, now() - debut)
            return fin(False)
    else:
        rapport.etape(
            t("Installation de llama.cpp"),
            True,
            t("déjà présent ({})").format(moteur.version() or t("version inconnue")),
        )

    # 3. the model
    modele = options.get("modele_local") or ""
    choice = (
        TEST_MODEL
        if options.get("modele_test")
        else (split_model(options["modele"]) if options.get("modele") else None)
    )
    if not modele:
        if choice is None:
            installes = moteur.models()["installes"]
            if not installes:
                rapport.etape(
                    t("Modèle"),
                    False,
                    t(
                        "aucun modèle : relance avec --model {}/{} (2,5 Go, pense aux appels d'outils) ou --test-model (1 Mo, pour vérifier seulement)"
                    ).format(*SUGGESTION),
                )
                return fin(False)
            modele = installes[0]
        else:
            repo, fichier = choice
            local_name = fichier.replace("/", "_")[:-5]
            if local_name in moteur.models()["installes"]:
                modele = local_name
                rapport.etape(t("Modèle"), True, t("déjà téléchargé : {}").format(modele))
            else:
                try:
                    taille = next((f["taille"] for f in moteur.repo_files(repo) if f["fichier"] == fichier), 0)
                except ValueError as e:
                    rapport.etape(t("Modèle"), False, e)
                    return fin(False)
                if not demande(t("Télécharger {} / {} ({} Mo) ?").format(repo, fichier, taille // 1_000_000)):
                    rapport.etape(t("Modèle"), False, t("refusé : rien n'a été téléchargé"))
                    return fin(False)
                debut = now()
                try:
                    modele = moteur.download_model(repo, fichier, progress_bar(writer))
                    rapport.etape(t("Modèle"), True, f"{modele} ({taille // 1_000_000} Mo)", now() - debut)
                except (ValueError, OSError) as e:
                    rapport.etape(t("Modèle"), False, e, now() - debut)
                    return fin(False)
    else:
        rapport.etape(t("Modèle"), modele in moteur.models()["installes"], t("modèle local : {}").format(modele))
        if modele not in moteur.models()["installes"]:
            return fin(False)

    # 4. the start-up
    ctx = int(options.get("ctx") or 8192)
    debut = now()
    try:
        moteur.start(modele, ctx)
        rapport.etape(t("Démarrage du serveur"), True, t("contexte {} jetons").format(ctx), now() - debut)
    except (ValueError, OSError) as e:
        rapport.etape(t("Démarrage du serveur"), False, f"{e} {linux_diagnostic(moteur)}".strip(), now() - debut)
        return fin()

    # 5. health
    debut = now()
    try:
        models = moteur._json("/models", None, 10).get("data") or []
        rapport.etape(
            t("Le serveur répond (/v1/models)"),
            True,
            ", ".join(str(m.get("id")) for m in models)[:200],
            now() - debut,
        )
    except Exception as e:  # noqa: BLE001
        rapport.etape(t("Le serveur répond (/v1/models)"), False, e, now() - debut)
        return fin()

    # 6. a streamed conversation
    debut = now()
    body = {
        "model": modele,
        "messages": [{"role": "user", "content": "Dis bonjour en une phrase."}],
        "options": {"num_ctx": ctx, "temperature": 0.2, "num_predict": 60},
    }
    first, text, final = None, "", {}
    try:
        with gate.chat_stream(moteur, body, 180, gate.CHECKING) as stream:
            for e in stream:
                if e.get("error"):
                    raise ValueError(e["error"])
                m = e.get("message") or {}
                if (m.get("content") or m.get("thinking")) and first is None:
                    first = now() - debut
                text += m.get("content") or ""
                if e.get("done"):
                    final = e
        tokens, duration = int(final.get("eval_count") or 0), (final.get("eval_duration") or 0) / 1e9
        speed = (
            counted("{:.1f} {}", language() == "fr").format(tokens / duration, t("jetons/s"))
            if tokens and duration
            else t("vitesse inconnue")
        )
        rapport.etape(
            t("Conversation en flux"),
            bool(text.strip()) or bool(tokens),
            counted("{} · {} {:.2f} s · « {} »", language() == "fr").format(
                speed, t("premier jeton"), first or 0, " ".join(text.split())[:80]
            ),
            now() - debut,
        )
    except Exception as e:  # noqa: BLE001
        rapport.etape(t("Conversation en flux"), False, e, now() - debut)
        return fin()

    # 7. a tool call
    if options.get("sans_outils") or options.get("modele_test"):
        rapport.etape(t("Appel d'outil"), True, t("non essayé (demandé)"), 0, avertissement=True)
    else:
        debut = now()
        try:
            messages = [{"role": "user", "content": "Quelle heure est-il ? Utilise l'outil heure."}]
            calls = []
            with gate.chat_stream(
                moteur,
                {
                    "model": modele,
                    "messages": messages,
                    "tools": [TIME_TOOL],
                    "options": {"num_ctx": ctx, "temperature": 0.1, "num_predict": 120},
                },
                180,
                gate.CHECKING,
            ) as stream:
                for e in stream:
                    calls += (e.get("message") or {}).get("tool_calls") or []
            if not any((c.get("function") or {}).get("name") == "heure" for c in calls):
                rapport.etape(
                    t("Appel d'outil"),
                    False,
                    t(
                        "le modèle n'a pas appelé l'outil « heure » (certains modèles ou formats ne savent pas : essaie un autre modèle)"
                    ),
                    now() - debut,
                    avertissement=True,
                )
            else:
                messages += [
                    {"role": "assistant", "content": "", "tool_calls": calls},
                    {"role": "tool", "tool_name": "heure", "content": "Il est 14 h 32."},
                ]
                answer = ""
                with gate.chat_stream(
                    moteur,
                    {
                        "model": modele,
                        "messages": messages,
                        "tools": [TIME_TOOL],
                        "options": {"num_ctx": ctx, "temperature": 0.1, "num_predict": 80},
                    },
                    180,
                    gate.CHECKING,
                ) as stream:
                    for e in stream:
                        answer += (e.get("message") or {}).get("content") or ""
                ok = bool(re.search(r"14|32", answer))
                rapport.etape(
                    t("Appel d'outil"),
                    ok,
                    "{} « {} »".format(t("appel reçu puis réponse"), " ".join(answer.split())[:80]),
                    now() - debut,
                    avertissement=not ok,
                )
        except Exception as e:  # noqa: BLE001
            rapport.etape(t("Appel d'outil"), False, e, now() - debut)

    # 8. shutdown
    debut = now()
    moteur.stop()
    stopped = moteur.in_memory(modele) is None and not moteur.status().get("actif")
    rapport.etape(t("Arrêt du serveur"), stopped, "", now() - debut)
    return fin(False)
