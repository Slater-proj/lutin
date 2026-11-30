"""One request to the model inside the agent loop: streaming, retries, and the reading of failures (context too long,
template without tools, video memory, crash, malformed call, repetition)."""

from .. import loop_detection
from .. import observatory
from .. import engines
from .. import engine_capabilities
from .. import images
from .. import thinking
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


# The model started babbling in a loop: Ollama cuts the generation.
RE_REPETITION = re.compile(r"token repeat limit|repeat limit reached|prediction aborted", re.I)
# Ollama crashed or is short of video memory: we retry with less context.
RE_CRASH = re.compile(
    r"llama-server|out.of.memory|cudaMalloc|exit status|terminated|runner|connection (reset|refused)|unexpectedly", re.I
)


# An Ollama error about a conversation too long for the window: precise expressions. The word "prompt" or "context"
# alone shows up in unrelated errors (template, unknown option...).
RE_CONTEXT = re.compile(
    r"no query found|context (length|window|size|limit)|(exceeds?|exceeded) .{0,40}(context|maximum|limit)|maximum context|n_ctx|too long|truncat(ed|ing) (the )?(prompt|input)|prompt .{0,30}(too long|exceed)|input .{0,30}too (long|large)",
    re.I,
)


def _call_model(conv, r, emit, ctx, stop, body, base_messages, tools, caps, flat):
    """The model call for one step, with its retries (three attempts).

    It reads the stream, separates thinking, text and tool calls, recognises an empty answer or one that goes in
    circles, classifies the engine's errors and decides what to change for the next attempt. Returns (finished,
    fallback_requested, content, reasoning, calls); `fallback_requested`: redo the step with the fallback model.
    """
    finished, checked, retry_tool, fallback_requested, retry_empty, retry_repetition = (
        False,
        False,
        False,
        False,
        False,
        False,
    )
    for attempt in range(3):
        content, reasoning, calls = "", "", []
        # A thinking left in the text (<think>...</think>) is rendered apart, like the one the engine separates itself.
        splitter = thinking.Splitter()
        looping, checked_up_to, finish_reason, loops_in_a_row = False, 0, "", 0
        attempt_body = (
            body
            if attempt == 0
            else dict(
                body,
                messages=adjust_context(base_messages, r["num_ctx"], 0.7**attempt, tools)
                + (
                    [{"role": "user", "content": CALL_REMINDER}]
                    if retry_tool
                    else [{"role": "user", "content": REPETITION_REMINDER}]
                    if retry_repetition
                    else [{"role": "user", "content": EMPTY_REMINDER}]
                    if retry_empty
                    else []
                ),
                options=dict(
                    body["options"], temperature=0.3, **({"repeat_penalty": 1.15} if retry_repetition else {})
                ),
                think=False if (retry_empty or retry_repetition) else body["think"],
            )
        )
        if flat:
            attempt_body = flatten_without_tools(attempt_body)
        if retry_empty and attempt >= 2 and "tools" in attempt_body:
            # Last attempt WITHOUT tools: some small models produce nothing once the tools are declared; better a
            # text answer.
            attempt_body = {k: v for k, v in attempt_body.items() if k != "tools"}
        try:
            attempt_body = dict(
                attempt_body, messages=images.for_model(attempt_body["messages"], caps is None or "vision" in caps)
            )
            chosen_engine = agent.current_engine(r)
            # The chosen engine (engines.py); Stop cuts even a model that is loading or frozen. The values are bound
            # as defaults so the lambda cannot see a later attempt's.
            with engines.InterruptibleStream(
                lambda chosen_engine=chosen_engine, attempt_body=attempt_body: chosen_engine.chat_flux(
                    attempt_body, 900
                ),
                stop,
            ) as stream:
                for event in stream:
                    if stop.is_set():
                        if content.strip():
                            conv["messages"].append({"role": "assistant", "content": content, "ts": timestamp()})
                        raise _m.TurnStopped()
                    if event.get("error"):
                        raise RuntimeError(event["error"])
                    message = event.get("message") or {}
                    # Ollama's real figures: tokens read + written = room taken in the context window.
                    if event.get("done") and event.get("prompt_eval_count"):
                        conv["jetons"] = {
                            "utilise": int(event["prompt_eval_count"]) + int(event.get("eval_count") or 0),
                            "total": r["num_ctx"],
                        }
                        emit(dict(conv["jetons"], type="jetons", reel=True))
                    if event.get("done"):
                        finish_reason = str(event.get("done_reason") or "")
                        speed = compute_speed(event)
                        observatory.record(
                            "tour",
                            conv["id"],
                            modele=r["modele"],
                            machine=r.get("machine", ""),
                            jetons=int(event.get("eval_count") or 0),
                            tok_s=speed["ecriture"] if speed else None,
                            duree_s=speed["total"] if speed else None,
                        )
                        if speed:
                            conv["vitesse"] = speed
                            emit(dict(speed, type="vitesse"))
                    if not checked:
                        checked = True
                        loaded = agent.current_engine(r).en_memoire(r["modele"])
                        if (
                            loaded
                            and loaded["taille"]
                            and loaded["vram"] < 0.9 * loaded["taille"]
                            and has_graphics_card()
                            and _warn_once(r["modele"])
                        ):
                            emit(
                                {
                                    "type": "info",
                                    "texte": "Attention : seulement {} % du modèle tient sur la carte graphique, le reste tourne sur le processeur, donc c'est lent. Ferme ComfyUI et le navigateur d'images, ou baisse le contexte dans Réglages.".format(
                                        round(100 * loaded["vram"] / loaded["taille"])
                                    ),
                                }
                            )
                    if message.get("thinking"):
                        reasoning += message["thinking"]
                        emit({"type": "pensee", "texte": message["thinking"]})
                    for part_kind, piece in splitter.alimenter(message.get("content")):
                        if part_kind == "pensee":
                            reasoning += piece
                            emit({"type": "pensee", "texte": piece})
                        else:
                            content += piece
                            emit({"type": "texte", "texte": piece})
                    calls += message.get("tool_calls") or []
                    # Every 400 letters: is the text going in circles? (leaving the `with` closes the connection,
                    # Ollama stops generating)
                    if len(reasoning) + len(content) - checked_up_to >= 400:
                        checked_up_to = len(reasoning) + len(content)
                        if loop_detection.repeated_text(reasoning) or loop_detection.repeated_text(content):
                            loops_in_a_row += 1
                            # It IS going in circles: a single positive check does not cut an analysis that repeats
                            # for a moment.
                            if loops_in_a_row >= loop_detection.CONSECUTIVE_CHECKS:
                                looping = True
                                break
                        else:
                            loops_in_a_row = 0
            # What the tag detection was still holding back.
            for part_kind, piece in splitter.fin():
                if part_kind == "pensee":
                    reasoning += piece
                    emit({"type": "pensee", "texte": piece})
                else:
                    content += piece
                    emit({"type": "texte", "texte": piece})
            if looping:
                _m.log_event(
                    "Texte répété par le modèle {} (pensée : {} caractères, réponse : {}, essai {})".format(
                        r["modele"], len(reasoning), len(content), attempt + 1
                    )
                )
                observatory.record("relance", conv["id"], motif="texte répété", modele=r["modele"])
                if attempt < 2:
                    retry_repetition = True
                    emit(
                        {
                            "type": "info",
                            "texte": _t(
                                "Le modèle répète les mêmes phrases : je l'arrête et je relance sans réflexion, avec une pénalité de répétition."
                            ),
                        }
                    )
                    if attempt >= 1:
                        step_up(r, body, emit, conv["id"], _t("le modèle répète les mêmes phrases"))
                    continue
                emit(
                    {
                        "type": "info",
                        "texte": _t(
                            "Le modèle répète encore les mêmes phrases : j'arrête là. Reformule en plus court, ou choisis un autre modèle."
                        ),
                    }
                )
            # The model (maybe) thought then fell silent: without this the page stayed on "Thinking" with no answer
            # or explanation.
            if not content.strip() and not calls:
                _m.log_event(
                    "Réponse vide du modèle {} (pensée : {} caractères, raison de fin : {!r}, essai {}, outils : {})".format(
                        r["modele"], len(reasoning), finish_reason, attempt + 1, "tools" in attempt_body
                    )
                )
                observatory.record("relance", conv["id"], motif="réponse vide", modele=r["modele"])
                if attempt < 2:
                    retry_empty = True
                    if attempt >= 1:
                        step_up(r, body, emit, conv["id"], _t("le modèle n'a rien écrit"))
                    if reasoning:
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
                                    _t(", sans outils cette fois") if attempt == 1 and "tools" in body else ""
                                ),
                            }
                        )
                    continue
                used = int((conv.get("jetons") or {}).get("utilise") or 0)
                if used >= int(r["num_ctx"] * 0.85):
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
                            ).format(used, r["num_ctx"]),
                        }
                    )
                # No retry is left and there is nothing to keep: the step failed. The person has the error above;
                # the loop keeps the request and tells how to resume, rather than storing an empty answer.
                break
            finished = True
            break
        except _m.TurnStopped:
            raise
        except (urllib.error.URLError, OSError, RuntimeError) as error:
            is_http = isinstance(error, urllib.error.HTTPError)
            detail = error.read().decode("utf-8", "replace")[:300] if is_http else str(error)[:300]
            _m.log_event(
                "Ollama ({}, essai {}) : {}".format(
                    f"HTTP {error.code}" if is_http else type(error).__name__, attempt + 1, detail
                )
            )
            # An Ollama error we can retry (HTTP 500, or an error that arrived in the stream): the kind says what to
            # change for the next attempt.
            if (not is_http or error.code in (400, 500)) and RE_TEMPLATE.search(detail) and not flat:
                kind = "gabarit"
            elif (is_http and error.code == 500) or isinstance(error, RuntimeError):
                kind = (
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
                kind = ""
            engine_label = engine_name(r)
            # The model does not fit with its conversation memory: say so clearly, without retrying for nothing.
            if not engine_capabilities.of(agent.current_engine(r)).spills_to_cpu and short_of_video_memory(detail):
                emit(
                    {
                        "type": "erreur",
                        "texte": _t(
                            "{} n'a pas pu charger « {} » : la mémoire de la carte graphique ne suffit pas pour le modèle ET sa mémoire de conversation. Choisis une quantification plus légère (onglet Modèles), ou une fenêtre de contexte plus petite (Réglages > Conversation), puis redémarre {} (Réglages > Moteur). Détail : {}"
                        ).format(engine_label, r["modele"], engine_label, detail[:160]),
                    }
                )
                break
            if (
                not is_http
                and not isinstance(error, RuntimeError)
                and _m.AUTO_START
                and attempt < 2
                and not ctx.get("ollama_relance")
                and engine_capabilities.of(agent.current_engine(r)).starts_on_demand
            ):
                # Ollama is stopped (or crashed): we start it and retry, only once per request.
                ctx["ollama_relance"] = True
                emit({"type": "info", "texte": "Ollama ne répond pas : je le démarre (quelques secondes)..."})
                try:
                    # The engine itself says it starts on demand (capabilities): the loop no longer asks "is it
                    # Ollama?".
                    agent.current_engine(r).demarrer_sur_demande()
                except ValueError as start_error:
                    emit(
                        {
                            "type": "erreur",
                            "texte": _t("Ollama ne répond pas et je n'ai pas pu le démarrer : {}").format(start_error),
                        }
                    )
                    break
                continue
            if kind in ("outil", "plantage") and not ctx.get("repli_fait") and (attempt >= 2 or not kind):
                fallback = fallback_model(r["modele"], kind)
                if fallback:
                    ctx["repli_fait"] = True
                    emit(
                        {
                            "type": "info",
                            "texte": "Le modèle {} échoue ({}). Je bascule sur {} pour cette demande.".format(
                                r["modele"],
                                "appels d'outils mal formés" if kind == "outil" else "plantage ou mémoire vidéo",
                                fallback,
                            ),
                        }
                    )
                    r["modele"] = fallback
                    fallback_requested = True
                    break
            if kind == "gabarit" and attempt < 2:
                record_template(r["modele"])
                flat = True
                emit(
                    {
                        "type": "info",
                        "texte": _t(
                            "Le gabarit de conversation de « {} » refuse les outils (erreur d'Ollama : {}). Je réponds sans outils, en texte seulement ; ce modèle est retenu comme tel. Pour lire ou modifier des fichiers, choisis un autre modèle (Qwen ou Gemma)."
                        ).format(r["modele"], detail[:90]),
                    }
                )
                continue
            if kind and attempt < 2:
                if kind == "outil":
                    retry_tool = True
                    emit(
                        {
                            "type": "info",
                            "texte": _t(
                                "Le modèle a mal écrit un appel d'outil (erreur d'Ollama : {}). Nouvelle tentative..."
                            ).format(detail[:120]),
                        }
                    )
                elif kind == "repetition":
                    emit(
                        {
                            "type": "info",
                            "texte": _t(
                                "Le modèle s'est mis à se répéter en boucle et Ollama a coupé la réponse. Je relance."
                            ),
                        }
                    )
                elif kind == "contexte":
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
                    # The time for Ollama to restart its engine (3 s), while staying interruptible.
                    for _ in range(6):
                        if stop.wait(0.5):
                            raise _m.TurnStopped() from None
                continue
            if kind == "outil":
                emit(
                    {
                        "type": "erreur",
                        "texte": _t(
                            "Le modèle écrit mal ses appels d'outils ({}). Reformule en une demande plus simple, ou choisis un autre modèle dans Réglages (gemma4:26b)."
                        ).format(detail[:200]),
                    }
                )
            elif kind == "repetition":
                emit(
                    {
                        "type": "erreur",
                        "texte": _t(
                            "Le modèle se répète en boucle (Ollama : « token repeat limit reached ») : ce n'est pas un bug de Lutin. Dans Réglages > Avancé, monte la pénalité de répétition (1,1 à 1,2) ou baisse la température, ou essaie une autre quantification ou un autre modèle. Reformule ou écris « continue » pour reprendre."
                        ),
                    }
                )
            elif kind == "plantage":
                emit(
                    {
                        "type": "erreur",
                        "texte": _t(
                            "Ollama plante encore ({}). Ferme ComfyUI ou clique sur « 🧹 VRAM », baisse la fenêtre de contexte dans Réglages, puis écris « continue »."
                        ).format(detail[:200]),
                    }
                )
            elif is_http or isinstance(error, RuntimeError):
                emit(
                    {
                        "type": "erreur",
                        "texte": _t("{} a répondu une erreur : {}{}").format(
                            engine_label,
                            detail,
                            _t(" (le modèle est-il installé ? onglet Modèles)")
                            if is_http and error.code == 404
                            else "",
                        ),
                    }
                )
            elif agent.current_engine(r).id != "ollama":
                emit(
                    {
                        "type": "erreur",
                        "texte": _t(
                            "{} ne répond pas : {}. Démarre-le (bouton « Démarrer » de la page Modèles, ou Réglages > Moteur)."
                        ).format(engine_label, detail),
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
    return finished, fallback_requested, content, reasoning, calls
