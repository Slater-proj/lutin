"""One request to the model inside the agent loop: streaming, retries, and the reading of failures (context too long,
template without tools, video memory, crash, malformed call, repetition)."""

from .. import loop_detection as _boucles
from .. import observatory as _observatoire
from .. import engines as _moteurs
from .. import engine_capabilities as _aptitudes
from .. import images as _images
from .. import thinking as _pensee
from ..i18n import t as _t
import re
import urllib.request
from .. import core as _m
from .. import agent  # names that tests replace on lutin.agent are read through it at call time
from .prompts import (
    CALL_REMINDER,
    EMPTY_REMINDER,
    REPETITION_REMINDER,
    RE_TEMPLATE,
    flatten_without_tools,
    record_template,
)
from .engine import _warn_once, engine_name, fallback_model, has_graphics_card, short_of_video_memory, step_up
from .context import adjust_context, compute_speed
from .turn import timestamp


RE_MALFORMED_CALL = re.compile(r"XML|syntax|parse|parsing|tool", re.I)


RE_REPETITION = re.compile(
    r"token repeat limit|repeat limit reached|prediction aborted", re.I
)  # le modèle s'est mis à radoter en boucle : Ollama coupe la génération
RE_CRASH = re.compile(
    r"llama-server|out.of.memory|cudaMalloc|exit status|terminated|runner|connection (reset|refused)|unexpectedly", re.I
)  # Ollama a planté ou manque de mémoire vidéo : on réessaie avec moins de contexte


# Une erreur d'Ollama qui parle d'une conversation trop longue pour la fenêtre : des expressions précises. Le mot « prompt » ou « context » seul se retrouve dans des erreurs sans rapport (gabarit, option inconnue…).
RE_CONTEXT = re.compile(
    r"no query found|context (length|window|size|limit)|(exceeds?|exceeded) .{0,40}(context|maximum|limit)|maximum context|n_ctx|too long|truncat(ed|ing) (the )?(prompt|input)|prompt .{0,30}(too long|exceed)|input .{0,30}too (long|large)",
    re.I,
)


def _call_model(conv, r, emit, ctx, stop, corps, msgs_base, outils, caps, plat):
    """L'appel du modèle pour une étape, avec ses reprises (trois essais) : lit le flux, sépare réflexion, texte et appels d'outils, reconnaît une réponse vide ou qui tourne en rond,
    classe les erreurs du moteur et décide quoi changer à l'essai suivant. Renvoie (fini, repli_demande, contenu, pensee, appels) ; `repli_demande` : refaire l'étape avec le modèle de repli."""
    fini, verifie, relance_outil, repli_demande, relance_vide, relance_repetition = (
        False,
        False,
        False,
        False,
        False,
        False,
    )
    for tentative in range(3):
        contenu, pensee, appels = "", "", []
        separateur = _pensee.Splitter()  # une réflexion laissée dans le texte (<think>…</think>) est rendue à part, comme celle que le moteur sépare lui-même
        rond, verifie_rond, raison_fin, rond_de_suite = False, 0, "", 0
        corps_t = (
            corps
            if tentative == 0
            else dict(
                corps,
                messages=adjust_context(msgs_base, r["num_ctx"], 0.7**tentative, outils)
                + (
                    [{"role": "user", "content": CALL_REMINDER}]
                    if relance_outil
                    else [{"role": "user", "content": REPETITION_REMINDER}]
                    if relance_repetition
                    else [{"role": "user", "content": EMPTY_REMINDER}]
                    if relance_vide
                    else []
                ),
                options=dict(
                    corps["options"], temperature=0.3, **({"repeat_penalty": 1.15} if relance_repetition else {})
                ),
                think=False if (relance_vide or relance_repetition) else corps["think"],
            )
        )
        if plat:
            corps_t = flatten_without_tools(corps_t)
        if relance_vide and tentative >= 2 and "tools" in corps_t:
            corps_t = {
                k: v for k, v in corps_t.items() if k != "tools"
            }  # dernier essai SANS outils : certains petits modèles ne produisent plus rien quand les outils sont déclarés ; mieux vaut une réponse en texte
        try:
            corps_t = dict(corps_t, messages=_images.for_model(corps_t["messages"], caps is None or "vision" in caps))
            moteur_choisi = agent.current_engine(r)
            with _moteurs.InterruptibleStream(
                lambda: moteur_choisi.chat_flux(corps_t, 900), stop
            ) as flux:  # le moteur choisi (engines.py) ; Arrêter coupe même un modèle qui charge ou qui se fige
                for e in flux:
                    if stop.is_set():
                        if contenu.strip():
                            conv["messages"].append({"role": "assistant", "content": contenu, "ts": timestamp()})
                        raise _m.TurnStopped()
                    if e.get("error"):
                        raise RuntimeError(e["error"])
                    m = e.get("message") or {}
                    if e.get("done") and e.get(
                        "prompt_eval_count"
                    ):  # chiffres réels d'Ollama : jetons lus + écrits = place prise dans la fenêtre de contexte
                        conv["jetons"] = {
                            "utilise": int(e["prompt_eval_count"]) + int(e.get("eval_count") or 0),
                            "total": r["num_ctx"],
                        }
                        emit(dict(conv["jetons"], type="jetons", reel=True))
                    if e.get("done"):
                        raison_fin = str(e.get("done_reason") or "")
                        vitesse = compute_speed(e)
                        _observatoire.record(
                            "tour",
                            conv["id"],
                            modele=r["modele"],
                            machine=r.get("machine", ""),
                            jetons=int(e.get("eval_count") or 0),
                            tok_s=vitesse["ecriture"] if vitesse else None,
                            duree_s=vitesse["total"] if vitesse else None,
                        )
                        if vitesse:
                            conv["vitesse"] = vitesse
                            emit(dict(vitesse, type="vitesse"))
                    if not verifie:
                        verifie = True
                        ps = agent.current_engine(r).en_memoire(r["modele"])
                        if (
                            ps
                            and ps["taille"]
                            and ps["vram"] < 0.9 * ps["taille"]
                            and has_graphics_card()
                            and _warn_once(r["modele"])
                        ):
                            emit(
                                {
                                    "type": "info",
                                    "texte": "Attention : seulement {} % du modèle tient sur la carte graphique, le reste tourne sur le processeur, donc c'est lent. Ferme ComfyUI et le navigateur d'images, ou baisse le contexte dans Réglages.".format(
                                        round(100 * ps["vram"] / ps["taille"])
                                    ),
                                }
                            )
                    if m.get("thinking"):
                        pensee += m["thinking"]
                        emit({"type": "pensee", "texte": m["thinking"]})
                    for genre_m, morceau in separateur.alimenter(m.get("content")):
                        if genre_m == "pensee":
                            pensee += morceau
                            emit({"type": "pensee", "texte": morceau})
                        else:
                            contenu += morceau
                            emit({"type": "texte", "texte": morceau})
                    appels += m.get("tool_calls") or []
                    if (
                        len(pensee) + len(contenu) - verifie_rond >= 400
                    ):  # toutes les 400 lettres : le texte tourne-t-il en rond ? (sortir du « with » ferme la connexion, Ollama arrête de générer)
                        verifie_rond = len(pensee) + len(contenu)
                        if _boucles.repeated_text(pensee) or _boucles.repeated_text(contenu):
                            rond_de_suite += 1
                            if (
                                rond_de_suite >= _boucles.CONSECUTIVE_CHECKS
                            ):  # il TOURNE en rond : un seul contrôle positif ne coupe pas une analyse qui se répète un instant
                                rond = True
                                break
                        else:
                            rond_de_suite = 0
            for genre_m, morceau in separateur.fin():  # ce que la détection de balise retenait encore
                if genre_m == "pensee":
                    pensee += morceau
                    emit({"type": "pensee", "texte": morceau})
                else:
                    contenu += morceau
                    emit({"type": "texte", "texte": morceau})
            if rond:
                _m.log_event(
                    "Texte répété par le modèle {} (pensée : {} caractères, réponse : {}, essai {})".format(
                        r["modele"], len(pensee), len(contenu), tentative + 1
                    )
                )
                _observatoire.record("relance", conv["id"], motif="texte répété", modele=r["modele"])
                if tentative < 2:
                    relance_repetition = True
                    emit(
                        {
                            "type": "info",
                            "texte": _t(
                                "Le modèle répète les mêmes phrases : je l'arrête et je relance sans réflexion, avec une pénalité de répétition."
                            ),
                        }
                    )
                    if tentative >= 1:
                        step_up(r, corps, emit, conv["id"], _t("le modèle répète les mêmes phrases"))
                    continue
                emit(
                    {
                        "type": "info",
                        "texte": _t(
                            "Le modèle répète encore les mêmes phrases : j'arrête là. Reformule en plus court, ou choisis un autre modèle."
                        ),
                    }
                )
            if (
                not contenu.strip() and not appels
            ):  # le modèle a (peut-être) réfléchi puis s'est tu : sans ceci la page restait sur « Réflexion » sans aucune réponse ni explication
                _m.log_event(
                    "Réponse vide du modèle {} (pensée : {} caractères, raison de fin : {!r}, essai {}, outils : {})".format(
                        r["modele"], len(pensee), raison_fin, tentative + 1, "tools" in corps_t
                    )
                )
                _observatoire.record("relance", conv["id"], motif="réponse vide", modele=r["modele"])
                if tentative < 2:
                    relance_vide = True
                    if tentative >= 1:
                        step_up(r, corps, emit, conv["id"], _t("le modèle n'a rien écrit"))
                    if pensee:
                        emit(
                            {
                                "type": "info",
                                "texte": _t(
                                    "Le modèle a réfléchi sans rien répondre : je relance (réflexion coupée pour cet essai)."
                                ),
                            }
                        )
                    else:
                        emit(
                            {
                                "type": "info",
                                "texte": _t("Le modèle n'a rien écrit : je relance{}.").format(
                                    _t(", sans outils cette fois") if tentative == 1 and "tools" in corps else ""
                                ),
                            }
                        )
                    continue
                utilise = int((conv.get("jetons") or {}).get("utilise") or 0)
                if utilise >= int(r["num_ctx"] * 0.85):
                    emit(
                        {
                            "type": "erreur",
                            "texte": _t(
                                "Le modèle n'a rien répondu, même après deux relances. Cause fréquente : la conversation dépasse sa fenêtre de contexte ({} jetons) ; ouvre une nouvelle conversation, ou augmente la fenêtre dans Réglages. Tu peux aussi écrire « continue »."
                            ).format(r["num_ctx"]),
                        }
                    )
                else:
                    emit(
                        {
                            "type": "erreur",
                            "texte": _t(
                                "Le modèle n'a rien produit, même après trois essais (dont un sans outils), alors que la fenêtre de contexte n'est pas pleine ({} / {} jetons). Ce n'est pas ta conversation : ce modèle ne répond pas correctement ici. Essaie un autre modèle (Réglages), ou écris « continue »."
                            ).format(utilise, r["num_ctx"]),
                        }
                    )
            fini = True
            break
        except _m.TurnStopped:
            raise
        except (urllib.error.URLError, OSError, RuntimeError) as erreur:
            http = isinstance(erreur, urllib.error.HTTPError)
            if http:
                detail = erreur.read().decode("utf-8", "replace")[:300]
            else:
                detail = str(erreur)[:300]
            _m.log_event(
                "Ollama ({}, essai {}) : {}".format(
                    f"HTTP {erreur.code}" if http else type(erreur).__name__, tentative + 1, detail
                )
            )
            # Une erreur d'Ollama qu'on peut réessayer (HTTP 500, ou erreur arrivée dans le flux) : le genre dit quoi changer au prochain essai.
            if (not http or erreur.code in (400, 500)) and RE_TEMPLATE.search(detail) and not plat:
                genre = "gabarit"
            elif (http and erreur.code == 500) or isinstance(erreur, RuntimeError):
                genre = (
                    "repetition"
                    if RE_REPETITION.search(detail)
                    else "outil"
                    if RE_MALFORMED_CALL.search(detail)
                    else "contexte"
                    if RE_CONTEXT.search(detail)
                    else "plantage"
                    if RE_CRASH.search(detail)
                    else ""
                )
            else:
                genre = ""
            nom_mo = engine_name(r)
            if not _aptitudes.of(agent.current_engine(r)).spills_to_cpu and short_of_video_memory(
                detail
            ):  # le modèle ne tient pas avec sa mémoire de conversation : le dire clairement, sans relancer pour rien
                emit(
                    {
                        "type": "erreur",
                        "texte": _t(
                            "{} n'a pas pu charger « {} » : la mémoire de la carte graphique ne suffit pas pour le modèle ET sa mémoire de conversation. Choisis une quantification plus légère (onglet Modèles), ou une fenêtre de contexte plus petite (Réglages > Conversation), puis redémarre {} (Réglages > Moteur). Détail : {}"
                        ).format(nom_mo, r["modele"], nom_mo, detail[:160]),
                    }
                )
                break
            if (
                not http
                and not isinstance(erreur, RuntimeError)
                and _m.AUTO_START
                and tentative < 2
                and not ctx.get("ollama_relance")
                and _aptitudes.of(agent.current_engine(r)).starts_on_demand
            ):
                ctx["ollama_relance"] = (
                    True  # Ollama est arrêté (ou a planté) : on le démarre et on réessaie, une seule fois par demande
                )
                emit({"type": "info", "texte": "Ollama ne répond pas : je le démarre (quelques secondes)..."})
                try:
                    agent.current_engine(
                        r
                    ).demarrer_sur_demande()  # le moteur dit lui-même qu'il se démarre à la demande (aptitudes) : la boucle ne demande plus « est-ce Ollama ? »
                except ValueError as e2:
                    emit(
                        {
                            "type": "erreur",
                            "texte": _t("Ollama ne répond pas et je n'ai pas pu le démarrer : {}").format(e2),
                        }
                    )
                    break
                continue
            if genre in ("outil", "plantage") and not ctx.get("repli_fait") and (tentative >= 2 or not genre):
                repli = fallback_model(r["modele"], genre)
                if repli:
                    ctx["repli_fait"] = True
                    emit(
                        {
                            "type": "info",
                            "texte": "Le modèle {} échoue ({}). Je bascule sur {} pour cette demande.".format(
                                r["modele"],
                                "appels d'outils mal formés" if genre == "outil" else "plantage ou mémoire vidéo",
                                repli,
                            ),
                        }
                    )
                    r["modele"] = repli
                    repli_demande = True
                    break
            if genre == "gabarit" and tentative < 2:
                record_template(r["modele"])
                plat = True
                emit(
                    {
                        "type": "info",
                        "texte": _t(
                            "Le gabarit de conversation de « {} » refuse les outils (erreur d'Ollama : {}). Je réponds sans outils, en texte seulement ; ce modèle est retenu comme tel. Pour lire ou modifier des fichiers, choisis un autre modèle (Qwen ou Gemma)."
                        ).format(r["modele"], detail[:90]),
                    }
                )
                continue
            if genre and tentative < 2:
                if genre == "outil":
                    relance_outil = True
                    emit(
                        {
                            "type": "info",
                            "texte": _t(
                                "Le modèle a mal écrit un appel d'outil (erreur d'Ollama : {}). Nouvelle tentative..."
                            ).format(detail[:120]),
                        }
                    )
                elif genre == "repetition":
                    emit(
                        {
                            "type": "info",
                            "texte": _t(
                                "Le modèle s'est mis à se répéter en boucle et Ollama a coupé la réponse. Je relance."
                            ),
                        }
                    )
                elif genre == "contexte":
                    emit(
                        {
                            "type": "info",
                            "texte": _t(
                                "Ollama a perdu le début de la conversation (contexte trop plein : {}). Je réduis les anciens résultats et je relance, ta demande est gardée."
                            ).format(detail[:80]),
                        }
                    )
                else:
                    emit(
                        {
                            "type": "info",
                            "texte": _t(
                                "Ollama a planté ou manque de mémoire vidéo ({}). J'attends quelques secondes et je relance avec moins de contexte, ta demande est gardée."
                            ).format(detail[:100]),
                        }
                    )
                    for _ in range(6):  # le temps qu'Ollama relance son moteur (3 s), en restant interruptible
                        if stop.wait(0.5):
                            raise _m.TurnStopped()
                continue
            if genre == "outil":
                emit(
                    {
                        "type": "erreur",
                        "texte": _t(
                            "Le modèle écrit mal ses appels d'outils ({}). Reformule en une demande plus simple, ou choisis un autre modèle dans Réglages (gemma4:26b)."
                        ).format(detail[:200]),
                    }
                )
            elif genre == "repetition":
                emit(
                    {
                        "type": "erreur",
                        "texte": _t(
                            "Le modèle se répète en boucle (Ollama : « token repeat limit reached ») : ce n'est pas un bug de Lutin. Dans Réglages > Avancé, monte la pénalité de répétition (1,1 à 1,2) ou baisse la température, ou essaie une autre quantification ou un autre modèle. Reformule ou écris « continue » pour reprendre."
                        ),
                    }
                )
            elif genre == "plantage":
                emit(
                    {
                        "type": "erreur",
                        "texte": _t(
                            "Ollama plante encore ({}). Ferme ComfyUI ou clique sur « 🧹 VRAM », baisse la fenêtre de contexte dans Réglages, puis écris « continue »."
                        ).format(detail[:200]),
                    }
                )
            elif http or isinstance(erreur, RuntimeError):
                emit(
                    {
                        "type": "erreur",
                        "texte": _t("{} a répondu une erreur : {}{}").format(
                            nom_mo,
                            detail,
                            _t(" (le modèle est-il installé ? onglet Modèles)") if http and erreur.code == 404 else "",
                        ),
                    }
                )
            elif agent.current_engine(r).id != "ollama":
                emit(
                    {
                        "type": "erreur",
                        "texte": _t(
                            "{} ne répond pas : {}. Démarre-le (bouton « Démarrer » de la page Modèles, ou Réglages > Moteur)."
                        ).format(nom_mo, detail),
                    }
                )
            else:
                emit(
                    {
                        "type": "erreur",
                        "texte": _t("Ollama ne répond pas : {}. Clique sur « Démarrer Ollama ».").format(detail),
                    }
                )
            break
    return fini, repli_demande, contenu, pensee, appels
