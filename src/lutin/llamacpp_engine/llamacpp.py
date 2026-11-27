"""`LlamaCppEngine`: llama.cpp driven by Lutin. It starts `llama-server` on demand (one model, or the router for
several), restarts it when the model changes, never under a running answer, and reports its state and actions."""

import os
import shutil
import subprocess
import time
import urllib.error
from pathlib import Path

from .. import engine_capabilities, engines
from ..i18n import t as _t
from ..openai_engine import OpenAIEngine
from . import command_line, common
from .common import (
    DEFAULT_CTX,
    DEFAULT_MAX_MODELS,
    DEFAULT_PORT,
    ROUTER,
    SERVER,
    STARTUP_MAX_S,
    EngineError,
    free_space,
    library_help,
)
from .config_file import normalize_address, read_config, write_config
from .install import LlamaCppInstallMixin, find_server_in
from .model_files import LlamaCppModelFilesMixin


class _CountedStream:
    """Le flux d'une réponse, qui prévient quand il est fini (fermé) : tant qu'une réponse est en cours, le serveur n'est pas redémarré."""

    def __init__(self, flux, fini):
        self.flux, self.fini_cb, self.compte = flux, fini, True

    def __enter__(self):
        self.flux.__enter__()
        return self

    def __iter__(self):
        return iter(self.flux)

    def __exit__(self, *a):
        try:
            return self.flux.__exit__(*a)
        finally:
            if self.compte:
                self.compte = False
                self.fini_cb()

    def __getattr__(self, nom):
        return getattr(self.flux, nom)


class LlamaCppEngine(LlamaCppInstallMixin, LlamaCppModelFilesMixin, OpenAIEngine):
    id = engines.LLAMACPP
    nom = "llama.cpp"
    gere_modeles = True
    adresse_modifiable = True

    @property
    def description(self):
        return _t(
            "Le moteur de référence sur lequel Ollama est construit, utilisé directement : llama-server, avec son interface compatible OpenAI. Lutin peut l'installer, le démarrer et télécharger ses modèles (fichiers GGUF), ou se connecter à un llama-server déjà lancé."
        )

    @property
    def points_forts(self):
        return (
            _t(
                "Un peu plus rapide qu'Ollama à l'écriture, surtout avec les modèles à experts (quelques % à une vingtaine de %, d'après des mesures publiques, à vérifier sur ta machine)."
            ),
            _t("Reçoit les nouveaux modèles et les nouvelles optimisations avant Ollama."),
            _t("Tous les réglages sont accessibles (mémoire, répartition carte graphique / processeur)."),
            _t("Léger : un seul programme, sans service en arrière-plan."),
        )

    @property
    def points_faibles(self):
        return (
            _t("Un seul modèle à la fois, rechargé quand tu en changes."),
            _t(
                "Les modèles sont des fichiers GGUF à choisir (quantification) : moins guidé que la bibliothèque d'Ollama."
            ),
            _t("Le premier chargement d'un modèle est plus long qu'avec le cache d'Ollama."),
        )

    # -- où est le serveur
    def config(self):
        c = read_config().get(self.id, {})
        envie = os.environ.get(
            "LUTIN_LLAMACPP_URL", ""
        ).strip()  # Docker : le conteneur llama.cpp à côté de Lutin (docker-compose.moteurs.yml) ; une adresse réglée dans la page l'emporte
        if envie and not c.get("url"):
            c = dict(c, url=normalize_address(envie), cle=c.get("cle") or os.environ.get("LUTIN_LLAMACPP_CLE", ""))
        return c

    def externe(self):
        return bool(self.config().get("url"))

    def adresse(self):
        if self.externe():
            return self.config()["url"]
        return "http://127.0.0.1:%d/v1" % int(self.config().get("port") or DEFAULT_PORT)

    def cle(self):
        if self.externe():
            return self.config().get("cle", "")
        return self._cle_serveur()

    def _cle_serveur(self):
        """La clé d'accès du serveur que Lutin lance (générée une fois, gardée dans moteurs.json, lisible par l'utilisateur seul) : personne d'autre sur la machine ou le réseau local ne peut lui parler."""
        config = read_config()
        c = config.setdefault(self.id, {})
        if not c.get("cle_serveur"):
            import secrets

            c["cle_serveur"] = secrets.token_urlsafe(24)
            try:
                write_config(config)
            except (OSError, EngineError):
                return c["cle_serveur"]
        return c["cle_serveur"]

    def option_possible(self, option):
        """Le llama-server installé connaît-il cette option ? (d'après son aide ; faux si on ne peut pas la lire)"""
        exe = self.serveur_pret()
        return exe is not None and option in command_line.server_help(exe)

    def routeur_possible(self):
        return self.option_possible("--models-preset")

    def routeur_actif(self):
        return not self.externe() and bool(self.config().get("routeur")) and self.routeur_possible()

    def dossier_defaut(self):
        from .. import docker_engines

        base = (
            docker_engines.base_engines()
        )  # le dossier des moteurs : choisi dans la page, ou /engines (Docker), ou engines/ dans les données de Lutin
        return base / "llamacpp" if base else None

    def dossier(self):
        """Où llama.cpp vit (programme, modèles, journal) : le dossier choisi par l'utilisateur, sinon celui de Lutin."""
        choisi = self.config().get("dossier")
        return Path(choisi) if choisi else self.dossier_defaut()

    def dossier_propose(self):
        """Le dossier équivalent à celui d'Ollama, sur le même disque : à côté du dossier des modèles d'Ollama quand l'utilisateur lui en a choisi un (« D:/IA/ollama/models » -> « D:/IA/llama.cpp »).
        None quand Ollama est à son emplacement habituel (dans le profil de l'utilisateur) : rien d'équivalent à proposer, le dossier de Lutin convient."""
        ollama = engines.CONTEXT["dossier_ollama"]()
        if not ollama:
            return None
        ollama = Path(ollama)
        if ollama == Path.home() / ".ollama" / "models" or (
            Path.home() in ollama.parents and ".ollama" in ollama.parts
        ):
            return None
        return ollama.parent / "llama.cpp"

    def info_dossier(self):
        """Ce que la page montre : le dossier utilisé, celui qui est proposé, celui par défaut, et la place libre sur chacun ; puis le dossier des modèles."""
        libre = free_space
        actuel, propose, defaut = self.dossier(), self.dossier_propose(), self.dossier_defaut()
        return {
            "actuel": str(actuel or ""),
            "propose": str(propose or ""),
            "defaut": str(defaut or ""),
            "personnalise": bool(self.config().get("dossier")),
            "libre_go": {
                "actuel": libre(actuel),
                "propose": libre(propose) if propose else None,
                "defaut": libre(defaut),
            },
            "installe": self.serveur_installe() is not None,
            "modifiable": True,
            "modeles": {
                "actuel": str(self.dossier_modeles()),
                "libre_go": libre(self.dossier_modeles()),
                "modifiable": True,
                "personnalise": bool(self.config().get("dossier_modeles")),
            },
        }

    def dossier_modeles(self):
        personnalise = self.config().get("dossier_modeles")
        if not personnalise and engines.CONTEXT["en_docker"]():
            return (
                Path(os.environ.get("OLLAMA_MODELS") or "/models") / "gguf"
            )  # Docker : à côté des modèles d'Ollama, dans le volume des modèles
        return Path(personnalise) if personnalise else (self.dossier() / "modeles")

    def serveur_installe(self):
        d = self.dossier()
        installe = find_server_in(d / "bin") if d and (d / "bin").is_dir() else None
        return installe

    def serveur_pret(self):
        """Le programme à lancer : celui de Lutin, ou un llama-server trouvé dans le PATH."""
        return self.serveur_installe() or (Path(shutil.which("llama-server")) if shutil.which("llama-server") else None)

    def version(self):
        d = self.dossier()
        try:
            return (d / "version.txt").read_text(encoding="utf-8").strip() if d else ""
        except OSError:
            return ""

    # -- interface de discussion
    def actif(self):
        if self.externe():
            return super().actif()
        return self.serveur_pret() is not None  # géré : le serveur démarre à la demande

    def bibliotheque(self):
        """Les modèles que Lutin télécharge pour llama.cpp depuis la bibliothèque d'Ollama, rangés comme Ollama le fait (voir ollama_registry.py) : mêmes noms que dans Ollama."""
        return self.dossier_modeles() / "ollama"

    def modeles(self):
        if self.externe():
            return super().modeles()
        dossier = self.dossier_modeles()
        noms, tailles = [], {}
        if dossier.is_dir():
            for f in sorted(dossier.rglob("*.gguf")):
                if "mmproj" in f.name.lower():
                    continue
                nom = f.relative_to(dossier).with_suffix("").as_posix()
                noms.append(nom)
                tailles[nom] = f.stat().st_size
        communs = self.partages()
        for n in sorted(communs):  # sous leurs noms d'Ollama : la même liste de modèles d'un moteur à l'autre
            if n not in tailles:
                noms.append(n)
                tailles[n] = communs[n]["taille"]
        return {
            "actif": self.serveur_pret() is not None,
            "installes": noms,
            "tailles": tailles,
            "partages": [n for n in sorted(communs) if communs[n].get("origine") == "ollama"],
        }

    def charge_connue(self):
        return (
            not self.externe()
        )  # le serveur que Lutin gère : Lutin sait s'il tourne ; un serveur distant ne le dit pas

    def en_memoire(self, modele):
        if self.externe():
            return super().en_memoire(modele)
        with SERVER["verrou"]:
            p = SERVER["proc"]
            if (
                p is not None
                and p.poll() is None
                and SERVER.get("pret", True)
                and (SERVER["modele"] == modele or (SERVER["modele"] == ROUTER and modele in SERVER["noms"]))
            ):
                return {"taille": 0, "vram": 0}  # started but still reading its model: not yet
        return None

    def vecteurs(self, modele, textes, delai=60):
        """Les vecteurs de ces textes. Avec un llama-server géré, seul le mode routeur peut servir un modèle d'embeddings à côté du modèle de conversation sans le décharger."""
        if not self.externe():
            if not self.routeur_actif():
                raise EngineError(
                    _t(
                        "Avec llama.cpp, la recherche par le sens demande le mode routeur (Réglages > Moteur > Mode routeur)."
                    )
                )
            self.demarrer(modele, DEFAULT_CTX)
        return super().vecteurs(modele, textes, delai)

    def aptitudes(self):
        # D'après la documentation de llama-server (tools/server/README.md, lue le 2026-11-16) : `grammar` et `json_schema` contraignent la sortie, `id_slot` donne une place à une
        # demande, `cache_prompt` (vrai par défaut) évite de relire le début commun de deux requêtes. Lutin n'envoie encore ni `id_slot` ni `cache_prompt` (plan, étape 6, point 2).
        # Les outils passent par le gabarit du modèle (--jinja). Un modèle qui ne tient pas dans la mémoire vidéo ne se charge pas ; et c'est ce moteur, pas la boucle, qui démarre son serveur.
        return engine_capabilities.EngineCapabilities(
            tools=engine_capabilities.TEMPLATE,
            grammar=engine_capabilities.YES,
            slots=engine_capabilities.YES,
            prompt_cache=engine_capabilities.ON_REQUEST,
            embeddings=engine_capabilities.YES,
            token_counts=engine_capabilities.YES,
            starts_on_demand=False,
            spills_to_cpu=False,
            experts_in_ram=self.experts_en_ram(),
        )

    def experts_en_ram(self):
        """Le serveur sait-il garder les experts d'un modèle à experts en mémoire vive ? `--fit` les place lui-même, `--n-cpu-moe` les y met sur demande.
        Pas encore installé : oui, Lutin installe une version récente qui connaît les deux."""
        exe = self.serveur_pret()
        if exe is None:
            return True
        aide = command_line.server_help(exe)
        return "--fit" in aide or "--n-cpu-moe" in aide

    def grille(self):
        return {
            "discuter": ("natif", ""),
            "flux": ("natif", ""),
            "arret": ("natif", _t("La connexion est coupée : le serveur arrête de générer.")),
            "outils": ("adapte", _t("Lutin lance le serveur avec --jinja et traduit les appels d'outils.")),
            "reflexion": ("adapte", _t("Le raisonnement du modèle est lu dans le flux du serveur.")),
            "vision": (
                "adapte",
                _t(
                    "Les images partent en data-URL ; le projecteur (--mmproj) est ajouté tout seul pour les modèles d'Ollama."
                ),
            ),
            "embeddings": (
                "adapte",
                _t("Demande le mode routeur : le modèle de recherche reste chargé à côté de celui de conversation."),
            ),
            "plusieurs_modeles": (
                "adapte",
                _t("En mode routeur ; sinon un seul modèle à la fois (le serveur redémarre quand on change)."),
            ),
            "telechargement": ("adapte", _t("Depuis la bibliothèque d'Ollama (sans Ollama) ou depuis Hugging Face.")),
            "installation": ("adapte", _t("Lutin télécharge le programme officiel adapté à la machine.")),
        }

    def _assurer(self, corps):
        """Géré : le serveur tourne avec le modèle voulu et la fenêtre de contexte voulue (il est démarré ou redémarré au besoin, jamais sous une réponse en cours).
        Compte cette demande comme active ; l'appelant DOIT appeler `_fini()` ensuite. Rend False pour un moteur externe (rien à compter)."""
        if self.externe():
            return False
        modele = corps.get("model", "")
        ctx = int((corps.get("options") or {}).get("num_ctx") or DEFAULT_CTX)
        with SERVER["verrou"]:
            SERVER["actifs"] += 1
        try:
            self.demarrer(modele, ctx, propres=1)
        except BaseException:
            self._fini()
            raise
        return True

    @staticmethod
    def _fini():
        with SERVER["verrou"]:
            SERVER["actifs"] = max(0, SERVER["actifs"] - 1)

    def chat(self, corps, delai=60):
        compte = self._assurer(corps)
        try:
            return super().chat(corps, delai)
        finally:
            if compte:
                self._fini()

    def chat_flux(self, corps, delai=900):
        compte = self._assurer(corps)
        try:
            flux = super().chat_flux(corps, delai)
        except BaseException:
            if compte:
                self._fini()
            raise
        return _CountedStream(flux, self._fini) if compte else flux

    # -- le serveur géré
    def _besoin_redemarrage(self, modele, ctx, routeur):
        """Vrai si le serveur qui tourne ne convient pas à cette demande. Un contexte plus PETIT que l'actuel convient : on ne redémarre jamais pour rétrécir."""
        p = SERVER["proc"]
        if p is None or p.poll() is not None:
            return False  # rien à interrompre
        if routeur:
            return not (SERVER["modele"] == ROUTER and modele in SERVER["noms"] and ctx - SERVER["ctx"] < 1024)
        return not (SERVER["modele"] == modele and ctx - SERVER["ctx"] < 1024)

    def _attendre_reponses(self, modele, ctx, routeur, propres, maxi=900):
        """Un autre modèle ou un contexte plus grand demande un redémarrage : on attend que les réponses en cours finissent (sinon elles seraient coupées en plein milieu)."""
        fin = time.time() + maxi
        while time.time() < fin:
            with SERVER["verrou"]:
                if SERVER["actifs"] - propres <= 0 or not self._besoin_redemarrage(modele, ctx, routeur):
                    return
            time.sleep(0.3)

    def demarrer(self, modele, ctx=DEFAULT_CTX, attente=STARTUP_MAX_S, propres=0):
        exe = self.serveur_pret()
        if exe is None:
            raise EngineError(_t("llama.cpp n'est pas installé : Réglages > Moteur > Installer."))
        fichier = self._fichier_modele(modele)
        routeur = self.routeur_actif()
        self._attendre_reponses(modele, ctx, routeur, propres)
        with SERVER["verrou"]:
            p = SERVER["proc"]
            if p is not None and p.poll() is None and not self._besoin_redemarrage(modele, ctx, routeur):
                return None  # le serveur (ou le routeur, qui charge et décharge tout seul) convient déjà
            self.arreter()
            port = int(self.config().get("port") or DEFAULT_PORT)
            variante = self.config().get("variante_installee") or "cpu"
            aide = command_line.server_help(exe)
            commande = [str(exe), "--host", "127.0.0.1", "--port", str(port), "--jinja"]
            environnement = None
            if (
                "llama_api_key" in aide
            ):  # la clé passe par l'environnement du serveur : sur la ligne de commande, tout programme de la machine la lisait dans la liste des processus
                environnement = dict(os.environ, LLAMA_API_KEY=self._cle_serveur())
            elif "--api-key" in aide:  # une version qui ne lit pas la variable : l'ancienne manière
                commande += ["--api-key", self._cle_serveur()]
            commun = self.partages().get(str(modele))
            try:
                taille_go = Path(fichier).stat().st_size / 1e9
                machine, ajuste = command_line.machine_settings(
                    aide, variante, taille_go, (engines.CONTEXT.get("profil_attendu") or engines.CONTEXT["profil"])()
                )
            except Exception:  # noqa: BLE001  (les réglages adaptés ne doivent jamais empêcher de démarrer)
                machine, ajuste = [], False
            moe = int(self.config().get("n_cpu_moe") or 0)
            if routeur:
                ctx = max(ctx, DEFAULT_CTX)
                noms, texte = self._preset(ctx, variante, ajuste, machine, moe)
                preset = self.dossier() / "modeles.ini"
                preset.parent.mkdir(parents=True, exist_ok=True)
                preset.write_text(texte, encoding="utf-8")
                commande += [
                    "--models-preset",
                    str(preset),
                    "--models-max",
                    str(int(self.config().get("modeles_max") or DEFAULT_MAX_MODELS)),
                ]
                if "--cache-ram" in machine:
                    commande += machine[
                        machine.index("--cache-ram") : machine.index("--cache-ram") + 2
                    ]  # le routeur le transmet aux serveurs qu'il lance
                SERVER["noms"] = noms
            else:
                commande += ["-m", str(fichier), "-c", str(ctx)]
                if commun is not None and commun.get("projecteur") and Path(fichier) == commun["fichier"]:
                    commande += [
                        "--mmproj",
                        str(commun["projecteur"]),
                    ]  # un modèle d'Ollama qui voit les images : son projecteur est dans le même dossier
                if moe and "--n-cpu-moe" in aide:
                    # Experts imposés dans les réglages : `--fit` renonce quand des placements de tenseurs sont déjà donnés (common/fit.cpp : « tensor_buft_overrides
                    # already set by user, abort ») et les couches resteraient au choix par défaut de llama.cpp. La recette habituelle à la place : toutes les
                    # couches sur la carte, les experts des N premières couches sur le processeur.
                    machine, ajuste = command_line.without_fit(machine), False
                commande += machine
                if moe and "--n-cpu-moe" in aide:
                    commande += [
                        "--n-cpu-moe",
                        str(moe),
                    ]  # modèle « à experts » : ses experts restent sur le processeur, le reste va sur la carte
                gpu = variante in ("cuda", "vulkan", "metal")
                if gpu and not ajuste:
                    commande += [
                        "-ngl",
                        "99",
                    ]  # tout le modèle sur la carte ; s'il est trop gros pour elle, `--fit` (ci-dessus) répartit les couches avec le processeur
                if (
                    gpu and not moe
                ):  # aussi avec `--fit` : un modèle « limite » pour la carte (22 Go sur 24) était gardé EN ENTIER en mémoire vive par-dessus ses couches sur la carte
                    commande += command_line.without_projector(
                        aide
                    )  # le fichier n'est pas laissé en mémoire vive une fois ses poids passés dans la carte (sinon : 22 Go en VRAM ET 22 Go en RAM, et un PC qui sature)
                commande += [] if SERVER.get("cache_8_refuse") else command_line.compressed_cache(aide, variante)
            journal = self.dossier() / "serveur.log"
            journal.parent.mkdir(parents=True, exist_ok=True)
            sortie = open(journal, "wb")
            try:
                SERVER["proc"] = subprocess.Popen(
                    commande,
                    stdout=sortie,
                    stderr=subprocess.STDOUT,
                    stdin=subprocess.DEVNULL,
                    cwd=str(Path(exe).parent),
                    env=environnement,
                )
            except OSError as e:
                raise EngineError(_t("Impossible de lancer llama-server : {}").format(e))
            finally:
                sortie.close()  # le processus garde sa propre copie du fichier journal
            SERVER.update(
                {
                    "pret": False,
                    "modele": ROUTER if routeur else modele,
                    "ctx": ctx,
                    "cache_8": "-ctk" in commande or "cache-type-k = q8_0" in (texte if routeur else ""),
                }
            )
        lance = SERVER["proc"]
        fin = time.time() + attente
        while time.time() < fin:
            if lance is None or SERVER["proc"] is not lance:
                raise EngineError(
                    _t("Le serveur llama.cpp a été arrêté ou remplacé pendant son démarrage : relance la demande.")
                )
            if lance.poll() is not None:
                if SERVER.get("cache_8") and not SERVER.get("cache_8_refuse"):
                    SERVER["cache_8_refuse"] = (
                        True  # a model or a card that refuses flash attention: started as before, for the rest of the session
                    )
                    from .. import core as _m

                    _m.log_event(
                        f"llama-server s'est arrêté au démarrage avec le cache en 8 bits ({self._fin_du_journal()}) : relancé sans."
                    )
                    return self.demarrer(modele, ctx, attente, propres)
                fin = self._fin_du_journal()
                raise EngineError(_t("llama-server s'est arrêté au démarrage : {}").format(fin) + library_help(fin))
            if self._pret():
                SERVER["pret"] = True  # the model is in memory: until now the pill says « loading »
                return None
            time.sleep(0.5)
        self.arreter()
        raise EngineError(_t("llama-server ne répond pas après {} s : {}").format(attente, self._fin_du_journal()))

    def _preset(self, ctx, variante, ajuste, machine, moe):
        """(noms des modèles, texte du fichier de préréglages) pour tous les modèles de conversation et d'embeddings installés."""
        modeles = []
        for nom in self.modeles()["installes"]:
            try:
                f = self._fichier_modele(nom)
            except EngineError:
                continue
            commun = self.partages().get(str(nom))
            projecteur = commun.get("projecteur") if commun is not None and Path(f) == commun["fichier"] else None
            modeles.append((nom, f, projecteur))
        fils = int(machine[machine.index("--threads") + 1]) if "--threads" in machine else 0
        moe = moe if moe and self.option_possible("--n-cpu-moe") else 0
        tout_sur_la_carte = variante in ("cuda", "vulkan", "metal") and (
            not ajuste or bool(moe)
        )  # experts imposés : toutes les couches sur la carte (voir demarrer)
        cache = int(machine[machine.index("--cache-ram") + 1]) if "--cache-ram" in machine else None
        gpu = variante in ("cuda", "vulkan", "metal")
        reglages = {
            "cache_ram": cache,
            "fils": fils,
            "n_cpu_moe": moe,
            "ngl": 99 if tout_sur_la_carte else 0,
            "sans_mmap": bool(gpu and not moe and self.option_possible("--no-mmap")),
            "chargement_direct": bool(
                gpu and not moe and not self.option_possible("--no-mmap") and self.option_possible("--load-mode")
            ),
            "cache_8_bits": not SERVER.get("cache_8_refuse")
            and variante in ("cuda", "metal")
            and all(self.option_possible(o) for o in ("--cache-type-k", "--cache-type-v", "--flash-attn")),
        }
        return tuple(n for n, _, _ in modeles), command_line.preset_text(modeles, ctx, reglages)

    def _pret(self):
        """Le serveur a fini de charger le modèle ? `/health` répond « ok » (503 pendant le chargement) ; une ancienne version sans /health : on se contente de /models."""
        try:
            return str(self._json("/health", None, 3).get("status", "ok")) == "ok"
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return OpenAIEngine.actif(self)
            return False  # 503 : il charge encore
        except (urllib.error.URLError, OSError, ValueError):
            return False

    def _fin_du_journal(self):
        try:
            return " ".join(
                (self.dossier() / "serveur.log").read_text(encoding="utf-8", errors="replace").strip().splitlines()[-3:]
            )[-300:]
        except OSError:
            return ""

    def arreter(self):
        with SERVER["verrou"]:
            p = SERVER["proc"]
            SERVER.update({"proc": None, "modele": "", "ctx": 0, "noms": ()})
        if p is not None and p.poll() is None:
            try:
                p.terminate()
                p.wait(8)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    p.kill()
                except OSError:
                    pass

    def _fichier_modele(self, modele):
        commun = self.partages().get(str(modele))
        if commun is not None and not (self.dossier_modeles() / (str(modele) + ".gguf")).is_file():
            return commun["fichier"]  # un modèle d'Ollama : son fichier GGUF, lu sur place
        dossier = self.dossier_modeles()
        f = (dossier / (str(modele) + ".gguf")).resolve()
        if dossier.resolve() not in f.parents or not f.is_file():
            raise EngineError(_t("Modèle introuvable dans {} : « {} ».").format(dossier, modele))
        return f

    # -- ce que la page peut faire
    def statut(self):
        if self.externe():
            actif = OpenAIEngine.actif(self)
            return {
                "installe": True,
                "actif": actif,
                "version": "",
                "detail": _t("Connecté à {}").format(self.adresse())
                if actif
                else _t("Le serveur {} ne répond pas.").format(self.adresse()),
                "mode": "externe",
            }
        exe = self.serveur_installe()
        with SERVER["verrou"]:
            p = SERVER["proc"]
            tourne = p is not None and p.poll() is None
            modele = SERVER["modele"] if tourne else ""
        detail = (
            (
                _t("Routeur démarré : {} modèle(s) disponibles, chargés à la demande.").format(len(SERVER["noms"]))
                if modele == ROUTER
                else _t("Serveur démarré avec « {} ».").format(modele)
            )
            if tourne
            else (_t("Installé : il démarre à la demande.") if exe or self.serveur_pret() else _t("Pas installé."))
        )
        return {
            "installe": self.serveur_pret() is not None,
            "actif": tourne,
            "version": self.version(),
            "detail": detail,
            "mode": "gere",
            "installe_par_lutin": exe is not None,
        }

    def actions(self):
        systeme = common._system()
        vide = _t("Sans objet avec un serveur externe : l'adresse est réglée ci-dessous.")
        if self.externe():
            return {a: {"possible": False, "raison": vide} for a in engines.ACTIONS}
        exe = self.serveur_installe()
        par_lutin = exe is not None
        installer = {
            "possible": not par_lutin
            and systeme in ("windows", "linux", "macos")
            and not engines.CONTEXT["hors_ligne"](),
            "raison": _t(
                "Télécharge le programme officiel adapté à cette machine (de 25 Mo à environ 700 Mo selon la carte graphique)."
            )
            if not par_lutin
            else _t("Déjà installé."),
        }
        if engines.CONTEXT["hors_ligne"]():
            installer["raison"] = _t("Mode hors ligne : aucun téléchargement.")
        elif systeme not in ("windows", "linux", "macos"):
            installer["raison"] = _t("Système non pris en charge.")
        hors_lutin = self.serveur_pret() is not None and not par_lutin
        sans = _t("Pas installé par Lutin.") if hors_lutin else _t("Pas installé.")
        with SERVER["verrou"]:
            tourne = SERVER["proc"] is not None and SERVER["proc"].poll() is None
        return {
            "installer": installer,
            "mettre_a_jour": {
                "possible": par_lutin and not engines.CONTEXT["hors_ligne"](),
                "raison": _t(
                    "Télécharge la dernière version et remplace l'actuelle ; tes modèles et ton dossier sont gardés."
                )
                if par_lutin
                else sans,
            },
            "desinstaller": {
                "possible": par_lutin,
                "raison": _t("Supprime le programme (tes modèles restent).") if par_lutin else sans,
            },
            "reinstaller": {
                "possible": par_lutin and not engines.CONTEXT["hors_ligne"](),
                "raison": _t("Télécharge de nouveau la dernière version, en gardant tes modèles.")
                if par_lutin
                else sans,
            },
            "demarrer": {"possible": False, "raison": _t("Il démarre tout seul quand tu discutes avec un modèle.")},
            "arreter": {
                "possible": tourne,
                "raison": _t("Arrête le serveur et libère la mémoire.") if tourne else _t("Il n'est pas démarré."),
            },
        }

    def faire(self, action, progression):
        if action in ("installer", "reinstaller", "mettre_a_jour"):
            return self.installer(progression, reinstaller=action != "installer")
        if action == "desinstaller":
            return self.desinstaller()
        if action == "arreter":
            return self.arreter()
        raise EngineError(_t("Action impossible avec ce moteur."))
