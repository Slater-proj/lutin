"""L'addon ComfyUI : détection, modèles installés (API ou dossier), génération avec accord, workflow modifiable, arrêt propre, garde-fous."""

import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-comfy-"))
for cle, valeur in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
    "LUTIN_WEB_LOCAL": "1",
}.items():
    os.environ.setdefault(cle, valeur)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import addons, addons_comfyui as cu  # noqa: E402
from lutin import core as _m  # noqa: E402

COMFY = _TEMP / "ComfyUI"
SERVICE = {
    "panne": False,
    "soumis": [],
    "histoire": 0,
    "refus": False,
    "interrompu": 0,
    "erreur_historique": False,
    "mode": "checkpoints",
    "sans_clip": False,
}
DIFFUSION = {
    "UNETLoader": (
        "unet_name",
        [
            "flux1-dev-fp8.safetensors",
            "qwen_image_fp8_e4m3fn.safetensors",
            "z_image_turbo_bf16.safetensors",
            "mystere_xl.safetensors",
        ],
    ),
    "CLIPLoader": (
        "clip_name",
        [
            "t5xxl_fp16.safetensors",
            "clip_l.safetensors",
            "qwen_2.5_vl_7b_fp8_scaled.safetensors",
            "qwen_3_4b.safetensors",
        ],
    ),
    "VAELoader": ("vae_name", ["ae.safetensors", "qwen_image_vae.safetensors"]),
}


class FauxComfy(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _rep(self, code, corps):
        d = json.dumps(corps).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(d)))
        self.end_headers()
        self.wfile.write(d)

    def do_GET(self):
        if SERVICE["panne"]:
            return self._rep(503, {"error": "down"})
        if self.path.startswith("/system_stats"):
            return self._rep(
                200,
                {
                    "system": {"comfyui_version": "0.3.9", "argv": [str(COMFY / "main.py")]},
                    "devices": [{"name": "GPU de test"}],
                },
            )
        if (
            SERVICE["mode"] == "diffusion"
        ):  # une installation sans checkpoint : seulement des modèles de diffusion (Flux, Qwen-Image, Z-Image)
            for noeud, (champ, noms) in DIFFUSION.items():
                if self.path.startswith("/object_info/" + noeud):
                    if SERVICE["sans_clip"] and noeud == "CLIPLoader":
                        return self._rep(200, {noeud: {"input": {"required": {champ: [[], {}]}}}})
                    if SERVICE.get("combo"):  # le nouveau format de ComfyUI : ["COMBO", {"options": [...]}]
                        return self._rep(
                            200,
                            {
                                noeud: {
                                    "input": {"required": {champ: ["COMBO", {"multiselect": False, "options": noms}]}}
                                }
                            },
                        )
                    return self._rep(200, {noeud: {"input": {"required": {champ: [noms, {}]}}}})
            if self.path.startswith("/object_info/CheckpointLoaderSimple"):
                return self._rep(200, {"CheckpointLoaderSimple": {"input": {"required": {"ckpt_name": [[], {}]}}}})
        for noeud, champ, noms in (
            ("CheckpointLoaderSimple", "ckpt_name", ["sdxl.safetensors", "sd15.safetensors"]),
            ("LoraLoader", "lora_name", ["style.safetensors"]),
        ):
            if self.path.startswith("/object_info/" + noeud):
                return self._rep(200, {noeud: {"input": {"required": {champ: [noms, {}]}}}})
        if self.path.startswith("/object_info/"):
            return self._rep(200, {})
        if self.path.startswith("/history/abc"):
            SERVICE["histoire"] += 1
            if SERVICE["histoire"] < 2:
                return self._rep(200, {})
            if SERVICE["erreur_historique"]:
                return self._rep(
                    200,
                    {
                        "abc": {
                            "status": {
                                "status_str": "error",
                                "messages": [
                                    [
                                        "execution_error",
                                        {
                                            "node_id": "3",
                                            "node_type": "KSampler",
                                            "exception_type": "torch.OutOfMemoryError",
                                            "exception_message": "out of memory",
                                        },
                                    ]
                                ],
                            },
                            "outputs": {},
                        }
                    },
                )
            return self._rep(
                200,
                {
                    "abc": {
                        "status": {"status_str": "success"},
                        "outputs": {
                            "9": {"images": [{"filename": "lutin_00001_.png", "subfolder": "", "type": "output"}]}
                        },
                    }
                },
            )
        return self._rep(404, {})

    def do_POST(self):
        corps = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8") or "{}")
        if self.path.startswith("/interrupt"):
            SERVICE["interrompu"] += 1
            return self._rep(200, {})
        if self.path.startswith("/prompt"):
            if SERVICE["refus"]:
                return self._rep(
                    400,
                    {
                        "error": {
                            "type": "prompt_outputs_failed_validation",
                            "message": "Prompt outputs failed validation",
                            "details": "",
                        },
                        "node_errors": {
                            "4": {
                                "class_type": "CheckpointLoaderSimple",
                                "errors": [
                                    {
                                        "type": "value_not_in_list",
                                        "message": "Value not in list",
                                        "details": "ckpt_name: 'x.safetensors' not in ['sdxl.safetensors']",
                                    }
                                ],
                            }
                        },
                    },
                )
            SERVICE["soumis"].append(corps)
            return self._rep(200, {"prompt_id": "abc", "number": 1, "node_errors": {}})
        return self._rep(404, {})


class FauxSiteDeModeles(BaseHTTPRequestHandler):
    """Un site qui sert des fichiers de modèles (et des pièges : page web, redirection vers un autre site, fichier tronqué, envoi lent)."""

    def log_message(self, *a):
        pass

    def do_GET(self):
        chemin = self.path.split("?")[0]
        if chemin == "/modele.safetensors":
            corps = b"x" * 3_000_000
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(corps)))
            self.end_headers()
            self.wfile.write(corps)
        elif chemin == "/page.safetensors":
            corps = b"<html>connecte-toi</html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(corps)))
            self.end_headers()
            self.wfile.write(corps)
        elif chemin == "/ailleurs.safetensors":
            self.send_response(302)
            self.send_header("Location", "http://evil.example.com/modele.safetensors")
            self.end_headers()
        elif chemin == "/tronque.safetensors":
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", "2000000")
            self.end_headers()
            self.wfile.write(b"x" * 1000)
        elif chemin == "/lent.safetensors":
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(50 * 1024 * 1024))
            self.end_headers()
            try:
                for _ in range(50):
                    self.wfile.write(b"x" * 1024 * 1024)
                    time.sleep(0.2)
            except OSError:
                pass
        else:
            self.send_response(404)
            self.end_headers()


class ComfyUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.serveur = ThreadingHTTPServer(("127.0.0.1", 0), FauxComfy)
        cls.port = cls.serveur.server_address[1]
        threading.Thread(target=cls.serveur.serve_forever, daemon=True).start()
        (COMFY / "models" / "checkpoints").mkdir(parents=True)
        (COMFY / "models" / "loras").mkdir()
        (COMFY / "main.py").write_text("# comfy", encoding="utf-8")
        (COMFY / "models" / "checkpoints" / "local.safetensors").write_bytes(b"x")
        (COMFY / "models" / "checkpoints" / "notes.txt").write_text("pas un modèle", encoding="utf-8")
        (COMFY / "models" / "loras" / "sous").mkdir()
        (COMFY / "models" / "loras" / "sous" / "visage.safetensors").write_bytes(b"x")
        (_TEMP / "python_embeded").mkdir()
        (_TEMP / "python_embeded" / "python.exe").write_bytes(
            b"x"
        )  # la disposition de la version portable : ComfyUI/ et python_embeded/ côte à côte

    @classmethod
    def tearDownClass(cls):
        cls.serveur.shutdown()

    def setUp(self):
        SERVICE.update(
            panne=False,
            soumis=[],
            histoire=0,
            refus=False,
            interrompu=0,
            erreur_historique=False,
            mode="checkpoints",
            sans_clip=False,
        )
        cu.CACHE["modeles"] = (0, None)
        for f in addons.folder_data().rglob("*"):
            if f.is_file():
                f.unlink()
        addons.save_settings(cu.IDENT, {"port": str(self.port), "dossier": "", "modele": ""})
        self.vram = []
        self.vrai_vram = _m.free_vram
        _m.free_vram = lambda *a, **k: self.vram.append(1)
        self.vrai_pause = time.sleep
        cu.time.sleep = lambda s: self.vrai_pause(0.01)  # le test n'attend pas les 2 s entre deux regards

    def tearDown(self):
        _m.free_vram = self.vrai_vram
        cu.time.sleep = self.vrai_pause

    def ctx(self, accord=True, **plus):
        self.accords = []
        return dict(
            {
                "accord": lambda t, d, df, auto=False: (self.accords.append((t, d, auto)), accord)[1],
                "stop": threading.Event(),
            },
            **plus,
        )

    def test_verification_detection_et_dossier_trouve_par_comfyui_lui_meme(self):
        addons.save_settings(cu.IDENT, {"dossier": str(COMFY)})
        v = addons.check(cu.IDENT)
        self.assertTrue(v["ok"], v)
        self.assertEqual([e["appel"] for e in v["etapes"]], ["dossier", "lancement"])
        self.assertIn(str(COMFY), v["etapes"][0]["message"])
        d = cu.detect()
        self.assertEqual((d["tourne"], d["version"], d["gpu"]), (True, "0.3.9", "GPU de test"))
        self.assertEqual(
            Path(d["dossier"]), COMFY, "le chemin de main.py est annoncé par ComfyUI : le dossier est prérempli"
        )
        SERVICE["panne"] = True
        d = cu.detect()
        self.assertFalse(d["tourne"])
        self.assertTrue(addons.check(cu.IDENT)["ok"], "ComfyUI éteint : ce n'est pas un problème, Lutin le lancera")
        addons.save_settings(cu.IDENT, {"dossier": str(_TEMP / "projet")})
        v = addons.check(cu.IDENT)
        self.assertFalse(v["ok"], "un mauvais dossier est refusé avec une raison claire")
        self.assertIn("main.py", v["etapes"][0]["message"])

    def test_modeles_par_l_api_puis_par_le_dossier(self):
        r = cu.list_models()
        self.assertEqual(r["source"], "api")
        self.assertEqual(r["modeles"]["checkpoints"], ["sdxl.safetensors", "sd15.safetensors"])
        self.assertEqual(r["modeles"]["loras"], ["style.safetensors"])
        SERVICE["panne"] = True
        cu.CACHE["modeles"] = (0, None)
        self.assertEqual(cu.list_models()["source"], "aucune", "ComfyUI éteint et pas de dossier réglé : rien à lister")
        self.assertIn("impossible", cu.text_models())
        with self.assertRaises(addons.AddonError):
            cu.action("utiliser_dossier", {"dossier": str(_TEMP / "projet")})
        cu.action("utiliser_dossier", {"dossier": str(COMFY)})
        SERVICE["panne"] = True
        r = cu.list_models(forcer=True)
        self.assertEqual(r["source"], "dossier")
        self.assertEqual(
            r["modeles"]["checkpoints"], ["local.safetensors"], "seuls les fichiers de modèles sont listés"
        )
        self.assertEqual(r["modeles"]["loras"], ["sous/visage.safetensors"])
        self.assertIn("dans le dossier d'installation", cu.text_models())

    def test_generer_une_image_avec_accord_et_valeurs_typees(self):
        ctx = self.ctx()
        res = cu.generate_tool({"prompt": "un chat astronaute", "largeur": 1000, "hauteur": 99999, "graine": 7}, ctx)
        self.assertIn("lutin_00001_.png", res)
        self.assertIn("Graine : 7", res)
        self.assertEqual(len(self.accords), 1, "un accord est demandé")
        self.assertIn("chat astronaute", self.accords[0][1])
        self.assertEqual(self.vram, [1], "la carte graphique est libérée du modèle de langage")
        wf = SERVICE["soumis"][0]["prompt"]
        self.assertEqual(
            (wf["5"]["inputs"]["width"], wf["5"]["inputs"]["height"]),
            (1000, 4096),
            "bornes, multiple de 8 et type nombre",
        )
        self.assertEqual(wf["6"]["inputs"]["text"], "un chat astronaute")
        self.assertEqual(
            (wf["3"]["inputs"]["seed"], wf["3"]["inputs"]["steps"], wf["3"]["inputs"]["cfg"]), (7, 25, 6.5)
        )
        self.assertEqual(
            wf["4"]["inputs"]["ckpt_name"], "sdxl.safetensors", "sans modèle demandé : le premier installé"
        )
        addons.save_settings(cu.IDENT, {"modele": "sd15.safetensors"})
        SERVICE["histoire"] = 0
        res = cu.generate_tool({"prompt": "x", "modele": "SDXL"}, self.ctx())
        self.assertEqual(
            SERVICE["soumis"][1]["prompt"]["4"]["inputs"]["ckpt_name"],
            "sd15.safetensors",
            "le modèle choisi dans les réglages l'emporte sur celui que le modèle de langage propose",
        )
        self.assertIn("réglage de l'utilisateur", res, "et le modèle de langage est prévenu qu'on ne l'a pas suivi")
        SERVICE["histoire"] = 0
        cu.generate_tool(
            {"prompt": "x", "modele": "SDXL"},
            self.ctx(conv={"messages": [{"role": "user", "content": "Fais-le avec sdxl s'il te plaît"}]}),
        )
        self.assertEqual(
            SERVICE["soumis"][2]["prompt"]["4"]["inputs"]["ckpt_name"],
            "sdxl.safetensors",
            "un modèle que l'utilisateur nomme dans sa demande est respecté (à la casse près)",
        )
        with self.assertRaises(_m.ToolError) as e:
            cu.generate_tool(
                {"prompt": "x", "modele": "perso.safetensors"},
                self.ctx(conv={"messages": [{"role": "user", "content": "avec perso.safetensors"}]}),
            )
        self.assertIn("n'est pas installé", str(e.exception))
        self.assertIn("sdxl.safetensors", str(e.exception), "le message dit quels modèles existent")
        for faux in (
            {"prompt": ""},
            {"prompt": "x", "type": "hologramme"},
            {"prompt": "x", "largeur": "beaucoup"},
            {"prompt": "x", "type": "video"},
        ):
            with self.assertRaises(_m.ToolError):
                cu.generate_tool(faux, self.ctx())

    def test_l_image_creee_est_attachee_au_resultat_pour_etre_affichee_dans_la_conversation(self):
        from lutin import images

        sortie = COMFY / "output"
        sortie.mkdir(exist_ok=True)
        (sortie / "lutin_00001_.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"pixels")
        addons.save_settings(cu.IDENT, {"dossier": str(COMFY)})
        ctx = self.ctx()
        res = cu.generate_tool({"prompt": "un phare"}, ctx)
        self.assertEqual(len(ctx.get("medias", [])), 1, res)
        octets, mime = images.read_image(ctx["medias"][0])
        self.assertEqual((mime, octets[8:]), ("image/png", b"pixels"))
        self.assertIn("affichée", res)
        # un chemin qui sort du dossier de sortie n'est jamais copié
        self.assertEqual(cu._show(["../main.py", "../../secret.png"], self.ctx()), [])

    def test_supprimer_une_image_creee_efface_le_fichier_et_la_copie_mais_jamais_hors_de_la_sortie(self):
        from lutin import images, change_review

        sortie = COMFY / "output"
        sortie.mkdir(exist_ok=True)
        (sortie / "a_supprimer.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"un")
        (COMFY / "main_intact.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"deux")
        addons.save_settings(cu.IDENT, {"dossier": str(COMFY)})
        ctx = self.ctx()
        cu._show(["a_supprimer.png"], ctx)
        ident_image = ctx["medias"][0]
        self.assertEqual(ctx["medias_fichiers"][ident_image], str((sortie / "a_supprimer.png").resolve()))
        autre = images.save(b"\x89PNG\r\n\x1a\n" + b"deux")
        c = _m.conv_new()
        c["messages"] = [
            {
                "role": "tool",
                "tool_name": "comfy_generer",
                "content": "ok",
                "medias": [ident_image, autre],
                "medias_fichiers": {
                    ident_image: str(sortie / "a_supprimer.png"),
                    autre: str(COMFY / "main_intact.png"),
                },
            }
        ]
        _m.conv_write(c)
        self.assertTrue(change_review.delete_media(c["id"], ident_image)["fichier_supprime"])
        self.assertFalse((sortie / "a_supprimer.png").exists())
        self.assertEqual(_m.conv_read(c["id"])["messages"][0]["medias"], [autre])
        with self.assertRaises(ValueError):
            images.path_of(ident_image)
        self.assertFalse(
            change_review.delete_media(c["id"], autre)["fichier_supprime"],
            "un fichier hors du dossier de sortie n'est jamais effacé",
        )
        self.assertTrue((COMFY / "main_intact.png").exists())
        self.assertNotIn("medias", _m.conv_read(c["id"])["messages"][0])
        with self.assertRaises(ValueError):
            change_review.delete_media(c["id"], autre)

    def test_les_cases_d_accord_automatique_valent_aussi_pour_generer(self):
        cu.generate_tool({"prompt": "x"}, self.ctx())
        self.assertFalse(self.accords[0][2], "sans case cochée : l'accord est demandé")
        SERVICE["histoire"] = 0
        cu.generate_tool({"prompt": "x"}, self.ctx(auto_commandes=True))
        self.assertTrue(self.accords[0][2], "commandes automatiques cochées : pas de question")
        SERVICE["histoire"] = 0
        cu.generate_tool({"prompt": "x"}, self.ctx(auto_ecriture=True))
        self.assertFalse(
            self.accords[0][2],
            "l'accord automatique des écritures ne vaut pas pour lancer ComfyUI : c'est la case des commandes",
        )

    def test_un_modele_nomme_a_peu_pres_par_l_utilisateur_est_respecte(self):
        addons.save_settings(cu.IDENT, {"modele": "sd15.safetensors"})
        casse = {
            "messages": [{"role": "user", "content": "génère-le en SDXL"}]
        }  # le modèle de langage propose le nom complet du fichier
        self.assertEqual(cu.choose_model("sdxl.safetensors", "génère-le en SDXL"), ("image", "sdxl.safetensors"))
        self.assertEqual(
            cu.choose_model("sdxl.safetensors", "dessine un phare", detail=True),
            ("image", "sd15.safetensors", "sdxl.safetensors"),
            "non nommé : le réglage l'emporte et la proposition écartée est rendue",
        )
        self.assertEqual(
            cu.choose_model("", "", detail=True),
            ("image", "sd15.safetensors", ""),
            "sans proposition : le réglage, rien d'écarté",
        )
        addons.save_settings(cu.IDENT, {"modele": ""})
        self.assertEqual(
            cu.choose_model("sdxl.safetensors", "", detail=True),
            ("image", "sdxl.safetensors", ""),
            "sans réglage : la proposition est suivie",
        )
        addons.save_settings(cu.IDENT, {"modele": "absent.safetensors"})
        with self.assertRaises(_m.ToolError) as e:
            cu.choose_model("", "")
        self.assertIn("réglage de l'utilisateur", str(e.exception))
        self.assertTrue(casse)

    def test_dans_une_mission_la_demande_est_le_cahier_des_charges(self):
        from lutin import mission

        addons.save_settings(cu.IDENT, {"modele": "sd15.safetensors"})
        vrai_config = _m.read_config
        _m.read_config = lambda: {"emplacements": {"travail": str(_TEMP)}}
        m = mission.create("Visuels", "Génère les illustrations avec le modèle sdxl.", "principal", 1, True)
        try:
            cu.generate_tool(
                {"prompt": "x", "modele": "sdxl.safetensors"},
                self.ctx(mission=m["id"], conv={"messages": [{"role": "user", "content": "Continue la mission"}]}),
            )
            self.assertEqual(
                SERVICE["soumis"][-1]["prompt"]["4"]["inputs"]["ckpt_name"],
                "sdxl.safetensors",
                "le cahier des charges nomme sdxl",
            )
        finally:
            mission.action("supprimer", {"id": m["id"]})
            _m.read_config = vrai_config

    def test_refus_essai_a_blanc_erreurs_et_arret(self):
        res = cu.generate_tool({"prompt": "x"}, self.ctx(accord=False))
        self.assertIn("Refusé", res)
        self.assertEqual(SERVICE["soumis"], [], "refusé : rien n'est envoyé")
        res = cu.generate_tool({"prompt": "x"}, self.ctx(accord=False, essai=True))
        self.assertIn("Essai à blanc", res)
        self.assertEqual(SERVICE["soumis"], [])
        SERVICE["refus"] = True
        res = cu.generate_tool({"prompt": "x"}, self.ctx())
        self.assertIn("refusé le travail", res)
        self.assertIn("Nœud 4 (CheckpointLoaderSimple)", res, "le nœud fautif est nommé")
        self.assertIn("ckpt_name: 'x.safetensors' not in ['sdxl.safetensors']", res, "avec le détail que ComfyUI donne")
        SERVICE.update(refus=False, histoire=0, erreur_historique=True)
        res = cu.generate_tool({"prompt": "x"}, self.ctx())
        self.assertIn("out of memory", res)
        self.assertIn("Nœud 3 (KSampler)", res)
        SERVICE.update(histoire=-(10**6), erreur_historique=False)
        ctx = self.ctx()
        fil = threading.Thread(target=lambda: ctx["stop"].set() if time.sleep(0.2) is None else None)
        fil.start()
        with self.assertRaises(_m.TurnStopped):
            cu.generate_tool({"prompt": "x"}, ctx)
        fil.join()
        self.assertEqual(SERVICE["interrompu"], 1, "le bouton Arrêter interrompt aussi le travail dans ComfyUI")

    def test_workflow_personnalise_et_marques_inconnues(self):
        wf = {"1": {"class_type": "X", "inputs": {"texte": "{prompt} en {largeur}px", "n": "{pas}", "fixe": "{rien}"}}}
        v = {"prompt": "chat", "largeur": 512, "pas": 20}
        r = cu.fill_workflow(wf, v)
        self.assertEqual(
            r["1"]["inputs"],
            {"texte": "chat en 512px", "n": 20, "fixe": "{rien}"},
            "une marque entière garde son type, une marque dans une phrase est écrite",
        )
        self.assertEqual(cu.remaining_markers(r), {"rien"})
        f = json.loads(json.dumps(addons.shipped_stream(cu.IDENT)))
        f["workflows"]["video"] = wf
        addons.apply_stream(cu.IDENT, f)
        with self.assertRaises(_m.ToolError) as e:
            cu.generate_tool({"prompt": "x", "type": "video"}, self.ctx())
        self.assertIn(
            "{rien}",
            str(e.exception),
            "le workflow demande une valeur que Lutin ne sait pas donner : message clair, rien n'est envoyé",
        )
        self.assertEqual(SERVICE["soumis"], [])
        addons.restore_stream(cu.IDENT)

    def attendre_fin_telechargement(self):
        for _ in range(300):
            if cu.DOWNLOAD["etat"] != "en cours":
                return cu.DOWNLOAD["etat"]
            time.sleep(0.05)
        self.fail("téléchargement jamais terminé")
        return None

    def test_telecharger_un_modele_dans_le_bon_dossier_et_refuser_le_reste(self):
        site = ThreadingHTTPServer(("127.0.0.1", 0), FauxSiteDeModeles)
        threading.Thread(target=site.serve_forever, daemon=True).start()
        self.addCleanup(site.shutdown)
        base = "http://127.0.0.1:%d" % site.server_address[1]
        vrai_sleep = cu.time.sleep
        cu.time.sleep = self.vrai_pause  # le site lent a besoin du vrai temps
        self.addCleanup(setattr, cu.time, "sleep", vrai_sleep)
        # les noms et les sites
        self.assertEqual(cu.name_of_file("https://x.org/a/b/mon%20modele.safetensors"), "mon modele.safetensors")
        self.assertEqual(
            cu.name_of_file("https://x.org/dl", 'attachment; filename="../../evil.safetensors"'),
            "evil.safetensors",
            "jamais un chemin",
        )
        with self.assertRaises(addons.AddonError):
            cu.name_of_file("https://x.org/script.exe")
        for hote, permis in (
            ("huggingface.co", True),
            ("cdn-lfs.hf.co", True),
            ("civitai.com", True),
            ("evilhuggingface.co", False),
            ("huggingface.co.evil.com", False),
            ("example.com", False),
        ):
            self.assertEqual(cu.download_host_allowed(hote), permis, hote)
        # rien sans dossier d'installation
        with self.assertRaises(addons.AddonError):
            cu.start_download(base + "/modele.safetensors", "checkpoints")
        cu.action("utiliser_dossier", {"dossier": str(COMFY)})
        for url, genre in (
            ("ftp://huggingface.co/x.safetensors", "checkpoints"),
            ("https://example.com/x.safetensors", "checkpoints"),
            (base + "/modele.safetensors", "../etc"),
            ("", "checkpoints"),
        ):
            with self.assertRaises(addons.AddonError):
                cu.start_download(url, genre)
        # un vrai téléchargement, sur un disque fictif assez grand : le test ne dépend pas de la place libre de la machine qui le lance
        from collections import namedtuple
        from unittest import mock

        grand = namedtuple("usage", "total used free")(10**13, 0, 10**13)
        disque = mock.patch.object(cu.shutil, "disk_usage", lambda chemin: grand)
        disque.start()
        self.addCleanup(disque.stop)
        cu.start_download(base + "/modele.safetensors", "loras")
        self.assertEqual(self.attendre_fin_telechargement(), "fini", cu.DOWNLOAD["erreur"])
        fichier = COMFY / "models" / "loras" / "modele.safetensors"
        self.assertEqual(fichier.stat().st_size, 3_000_000)
        self.assertFalse(list((COMFY / "models" / "loras").glob("*.part")), "pas de reste de téléchargement")
        self.assertEqual(cu.DOWNLOAD["fait"], 3_000_000)
        self.assertIn(
            "modele.safetensors",
            cu.list_models(forcer=True)["modeles"].get("loras", []) + list(cu._scan_folder(COMFY).get("loras", [])),
        )
        # rien n'est écrasé
        cu.start_download(base + "/modele.safetensors", "loras")
        self.assertEqual(self.attendre_fin_telechargement(), "erreur")
        self.assertIn("existe déjà", cu.DOWNLOAD["erreur"])
        # les pièges
        for chemin, attendu in (
            ("/page.safetensors", "page web"),
            ("/ailleurs.safetensors", "refusé"),
            ("/tronque.safetensors", "incomplet"),
        ):
            cu.start_download(base + chemin, "checkpoints")
            self.assertEqual(self.attendre_fin_telechargement(), "erreur", chemin)
            self.assertIn(attendu, cu.DOWNLOAD["erreur"], chemin)
        self.assertEqual(
            [
                p.name
                for p in (COMFY / "models" / "checkpoints").iterdir()
                if p.name != "local.safetensors" and p.name != "notes.txt"
            ],
            [],
            "aucun fichier laissé par un téléchargement raté",
        )
        # annulation
        cu.start_download(base + "/lent.safetensors", "checkpoints")
        for _ in range(100):
            if cu.DOWNLOAD["fait"] > 0:
                break
            time.sleep(0.05)
        cu.action("annuler_telechargement", {})
        self.assertEqual(self.attendre_fin_telechargement(), "erreur")
        self.assertIn("annulé", cu.DOWNLOAD["erreur"])
        self.assertFalse(
            list((COMFY / "models" / "checkpoints").glob("lent*")), "l'annulation efface le fichier partiel"
        )
        fichier.unlink()
        addons.save_settings(cu.IDENT, {"dossier": ""})

    def test_diagnostic_du_dossier_et_choix_du_dossier_parent(self):
        self.assertEqual(cu.folder_diagnosis(str(COMFY)), (True, ""))
        self.assertIn("non défini", cu.folder_diagnosis("")[1])
        self.assertIn("n'existe pas", cu.folder_diagnosis(str(_TEMP / "absent"))[1])
        self.assertIn("main.py", cu.folder_diagnosis(str(_TEMP / "projet"))[1], "pas de main.py : on dit quoi chercher")
        (_TEMP / "sans-models").mkdir(exist_ok=True)
        (_TEMP / "sans-models" / "main.py").write_text("#", encoding="utf-8")
        self.assertIn("models", cu.folder_diagnosis(str(_TEMP / "sans-models"))[1])
        self.assertEqual(
            Path(cu.normalize_folder(str(_TEMP))), COMFY, "le dossier parent de la version portable mène à ComfyUI/"
        )
        self.assertEqual(Path(cu.normalize_folder(str(COMFY))), COMFY)
        r = cu.action("utiliser_dossier", {"dossier": str(_TEMP)})
        self.assertEqual((r["valide"], Path(r["dossier"]), r["lancement"]), (True, COMFY, True))
        self.assertEqual(Path(addons.settings(cu.IDENT)["dossier"]), COMFY, "retenu")
        # détecter : trouvé tout seul → retenu ; introuvable → dit
        addons.save_settings(cu.IDENT, {"dossier": ""})
        vrai = cu.folder.find_folder
        cu.folder.find_folder = lambda *a, **k: str(COMFY)
        try:
            r = cu.action("detecter", {})
            self.assertEqual(
                (Path(addons.settings(cu.IDENT)["dossier"]), r["introuvable"], r["valide"]), (COMFY, False, True)
            )
            addons.save_settings(cu.IDENT, {"dossier": ""})
            cu.folder.find_folder = lambda *a, **k: ""
            DETECTION_AVANT = dict(cu.DETECTION)
            r = cu.action("detecter", {})
            self.assertTrue(r["introuvable"])
            self.assertFalse(r["valide"])
            cu.DETECTION.update(DETECTION_AVANT)
        finally:
            cu.folder.find_folder = vrai

    def test_lutin_lance_comfyui_lui_meme_le_ferme_et_ne_touche_pas_a_celui_de_l_utilisateur(self):
        addons.save_settings(cu.IDENT, {"dossier": str(COMFY)})
        lancements, arrets, ordre = [], [], []

        class Faux:
            def __init__(self, commande, **kw):
                lancements.append((commande, kw.get("cwd")))
                ordre.append("lancement")
                SERVICE["panne"] = False  # « ComfyUI démarre » : il répond maintenant
                self.fini = False

            def poll(self):
                return 1 if self.fini else None

            def terminate(self):
                arrets.append(1)
                self.fini = True

            def wait(self, delai=None):
                return 0

            def kill(self):
                self.terminate()

        vrai_popen = cu.subprocess.Popen
        cu.subprocess.Popen = Faux
        _m.free_vram = lambda *a, **k: ordre.append("memoire")
        self.addCleanup(setattr, cu.subprocess, "Popen", vrai_popen)
        # éteint : Lutin le lance (après avoir rendu la mémoire au modèle de langage), génère, puis le referme
        SERVICE["panne"] = True
        res = cu.generate_tool({"prompt": "un phare"}, self.ctx())
        self.assertIn("lutin_00001_.png", res)
        commande, cwd = lancements[0]
        self.assertTrue(
            commande[0].endswith("python.exe")
            and "main.py" in commande
            and "--disable-auto-launch" in commande
            and "--windows-standalone-build" in commande,
            commande,
        )
        self.assertEqual((commande[commande.index("--port") + 1], Path(cwd)), (str(self.port), COMFY))
        self.assertEqual(ordre[:2], ["memoire", "lancement"], "la mémoire est rendue AVANT de lancer ComfyUI")
        self.assertEqual(len(arrets), 1, "ComfyUI lancé par Lutin est refermé après l'image")
        self.assertIsNone(cu.PROCESS["popen"])
        # réglage « ne pas refermer »
        addons.save_settings(cu.IDENT, {"fermer_apres": "non"})
        SERVICE.update(panne=True, histoire=0)
        cu.generate_tool({"prompt": "x"}, self.ctx())
        self.assertEqual((len(lancements), len(arrets)), (2, 1), "lancé, mais laissé ouvert")
        cu.stop_comfyui()
        addons.save_settings(cu.IDENT, {"fermer_apres": "oui"})
        # déjà ouvert par l'utilisateur : ni lancé, ni refermé
        SERVICE.update(panne=False, histoire=0)
        cu.generate_tool({"prompt": "x"}, self.ctx())
        self.assertEqual(
            (len(lancements), len(arrets)), (2, 2), "le ComfyUI de l'utilisateur n'est jamais fermé par Lutin"
        )

    def test_lancement_impossible_ou_trop_long_donne_un_message_clair(self):
        addons.save_settings(cu.IDENT, {"dossier": str(COMFY)})
        vrai_popen, vrai_delai = cu.subprocess.Popen, cu.process.TIMEOUT_STARTUP
        self.addCleanup(setattr, cu.subprocess, "Popen", vrai_popen)
        self.addCleanup(setattr, cu, "DELAI_DEMARRAGE", vrai_delai)
        SERVICE["panne"] = True

        def impossible(*a, **k):
            raise OSError("introuvable")

        cu.subprocess.Popen = impossible
        with self.assertRaises(_m.ToolError) as e:
            cu.generate_tool({"prompt": "x"}, self.ctx())
        self.assertIn("Impossible de lancer", str(e.exception))

        class Mort:
            def __init__(self, *a, **k):
                pass

            def poll(self):
                return 1

        cu.subprocess.Popen = Mort
        with self.assertRaises(_m.ToolError) as e:
            cu.generate_tool({"prompt": "x"}, self.ctx())
        self.assertIn("s'est arrêté au démarrage", str(e.exception))

        arrets = []

        class Muet:
            def __init__(self, *a, **k):
                pass

            def poll(self):
                return None

            def terminate(self):
                arrets.append(1)

            def wait(self, d=None):
                return 0

        cu.subprocess.Popen = Muet
        cu.process.TIMEOUT_STARTUP = 0.3
        with self.assertRaises(_m.ToolError) as e:
            cu.generate_tool({"prompt": "x"}, self.ctx())
        self.assertIn("n'a pas répondu", str(e.exception))
        self.assertEqual(arrets, [1], "un ComfyUI qui ne répond pas est refermé")
        # pas de dossier, pas de Python : on le dit
        addons.save_settings(cu.IDENT, {"dossier": ""})
        vrai_trouver = cu.folder.find_folder
        cu.folder.find_folder = lambda *a, **k: ""
        self.addCleanup(setattr, cu.folder, "find_folder", vrai_trouver)
        with self.assertRaises(_m.ToolError) as e:
            cu.generate_tool({"prompt": "x"}, self.ctx())
        self.assertIn("ne trouve pas ComfyUI", str(e.exception))

    def test_modeles_de_diffusion_sans_checkpoint_flux_qwen_et_zimage(self):
        """Une installation sans checkpoint (ses modèles sont dans diffusion_models) : le nom du modèle décide du workflow, et l'encodeur de texte et le VAE sont choisis parmi ceux qui sont installés."""
        SERVICE["mode"] = "diffusion"
        cu.CACHE["modeles"] = (0, None)
        self.assertIn(
            "flux1-dev-fp8.safetensors → image_flux",
            cu.text_models(),
            "le modèle voit à quelle famille appartient chaque fichier",
        )
        # Flux : UNETLoader + deux encodeurs de texte + VAE, pas de CheckpointLoader
        cu.generate_tool({"prompt": "un phare", "modele": "flux1-dev"}, self.ctx())
        wf = SERVICE["soumis"][-1]["prompt"]
        types = {n["class_type"] for n in wf.values()}
        self.assertTrue({"UNETLoader", "DualCLIPLoader", "VAELoader", "FluxGuidance", "KSampler"} <= types)
        self.assertNotIn("CheckpointLoaderSimple", types)
        self.assertEqual(
            (
                wf["10"]["inputs"]["unet_name"],
                wf["11"]["inputs"]["clip_name1"],
                wf["11"]["inputs"]["clip_name2"],
                wf["12"]["inputs"]["vae_name"],
            ),
            ("flux1-dev-fp8.safetensors", "t5xxl_fp16.safetensors", "clip_l.safetensors", "ae.safetensors"),
        )
        self.assertEqual(
            (wf["3"]["inputs"]["steps"], wf["3"]["inputs"]["cfg"], wf["13"]["inputs"]["guidance"]),
            (20, 1.0, 3.5),
            "les réglages propres à Flux",
        )
        # Qwen-Image
        SERVICE["histoire"] = 0
        cu.generate_tool({"prompt": "x", "modele": "qwen_image"}, self.ctx())
        wf = SERVICE["soumis"][-1]["prompt"]
        self.assertEqual(
            (
                wf["11"]["inputs"]["type"],
                wf["11"]["inputs"]["clip_name"],
                wf["12"]["inputs"]["vae_name"],
                wf["14"]["inputs"]["shift"],
            ),
            ("qwen_image", "qwen_2.5_vl_7b_fp8_scaled.safetensors", "qwen_image_vae.safetensors", 3.1),
        )
        self.assertEqual(wf["5"]["inputs"]["width"], 1328)
        # Z-Image
        SERVICE["histoire"] = 0
        cu.generate_tool({"prompt": "x", "modele": "z_image"}, self.ctx())
        wf = SERVICE["soumis"][-1]["prompt"]
        self.assertEqual(
            (wf["11"]["inputs"]["type"], wf["11"]["inputs"]["clip_name"], wf["3"]["inputs"]["steps"]),
            ("lumina2", "qwen_3_4b.safetensors", 9),
        )
        # sans modèle demandé : le premier modèle de diffusion reconnu
        SERVICE["histoire"] = 0
        cu.generate_tool({"prompt": "x"}, self.ctx())
        self.assertEqual(SERVICE["soumis"][-1]["prompt"]["10"]["inputs"]["unet_name"], "flux1-dev-fp8.safetensors")
        # famille inconnue : message clair, rien n'est envoyé
        avant = len(SERVICE["soumis"])
        with self.assertRaises(_m.ToolError) as e:
            cu.generate_tool({"prompt": "x", "modele": "mystere_xl"}, self.ctx())
        self.assertIn("famille", str(e.exception))
        # un fichier manque (aucun encodeur de texte installé) : on dit lequel et où
        SERVICE["sans_clip"] = True
        cu.CACHE["modeles"] = (0, None)
        with self.assertRaises(_m.ToolError) as e:
            cu.generate_tool({"prompt": "x", "modele": "flux1-dev"}, self.ctx())
        self.assertIn("encodeur de texte", str(e.exception))
        self.assertIn("text_encoders", str(e.exception))
        self.assertEqual(len(SERVICE["soumis"]), avant, "rien n'est envoyé à ComfyUI quand il manque un fichier")

    def test_liste_deroulante_des_modeles_utilisables_et_outil_qui_ne_propose_que_ce_qui_marche(self):
        """Le réglage « Modèle à utiliser » est une liste (jamais un champ libre) qui ne contient que ce que Lutin sait faire tourner ; le modèle de langage ne voit que ces modèles et les types qui ont un moteur."""
        import copy

        SERVICE["mode"] = "diffusion"
        cu.CACHE["modeles"] = (0, None)
        noms = [m["nom"] for m in cu.usable_models()]
        self.assertTrue({"flux1-dev-fp8.safetensors"} <= set(noms))
        self.assertTrue(any("qwen_image" in n for n in noms) and any("z_image" in n for n in noms))
        self.assertTrue(any("mystere_xl" in n for n in cu.unusable_models()), "une famille inconnue n'est pas proposée")
        self.assertFalse(any("mystere_xl" in n for n in noms))
        choix = cu.choices("modele")
        self.assertEqual(choix[0][0], "", "la première entrée est « Automatique »")
        self.assertTrue(any("Z-Image" in libelle for _, libelle in choix))
        self.assertIsNone(cu.choices("port"), "les autres réglages gardent leur forme")
        # la fiche de l'addon porte cette liste, et garde visible un modèle enregistré qui a disparu
        addons.save_settings(cu.IDENT, {"modele": "ancien_modele.safetensors"})
        champ = next(c for c in addons.describe(cu.IDENT)["reglages"] if c["cle"] == "modele")
        valeurs = [v for v, _ in champ["choix"]]
        self.assertIn("flux1-dev-fp8.safetensors", valeurs)
        self.assertIn("ancien_modele.safetensors", valeurs, "un modèle enregistré mais introuvable reste affiché")
        self.assertIn("introuvable", dict(champ["choix"])["ancien_modele.safetensors"])
        # l'outil montré au modèle de langage : types disponibles et modèles utilisables
        from lutin import tools

        outil = next(o for o in tools.TOOLS if o["function"]["name"] == "comfy_generer")
        adapte = cu.adapt_tool(outil)
        props = adapte["function"]["parameters"]["properties"]
        self.assertEqual(props["type"]["enum"], ["image"], "pas de moteur vidéo ni son : ils ne sont pas proposés")
        self.assertIn("flux1-dev-fp8.safetensors", props["modele"]["description"])
        self.assertNotIn("mystere_xl", props["modele"]["description"])
        self.assertIn(
            "ancien_modele.safetensors",
            props["modele"]["description"],
            "le choix de l'utilisateur est rappelé au modèle",
        )
        # l'utilisateur ajoute un moteur vidéo et une famille avec son workflow : ils apparaissent
        flux = copy.deepcopy(addons.stream(cu.IDENT))
        flux["workflows"]["video"] = flux["workflows"]["image"]
        flux["workflows"]["image_hidream"] = flux["workflows"]["image_zimage"]
        flux["familles"] = {"image_hidream": ["hidream"], "image_sans_workflow": ["autre"]}
        self.assertEqual(
            cu.family_of("hidream_i1_fast.safetensors"), "", "sans le flux de l'utilisateur : famille inconnue"
        )
        addons.apply_stream(cu.IDENT, flux)
        try:
            self.assertEqual(cu.family_of("hidream_i1_fast.safetensors"), "image_hidream")
            self.assertEqual(
                cu.family_of("autre_modele.safetensors"), "", "une famille déclarée sans workflow n'est pas connue"
            )
            self.assertEqual(cu.family_label("image_hidream"), "Hidream")
            self.assertEqual(
                cu.adapt_tool(outil)["function"]["parameters"]["properties"]["type"]["enum"], ["image", "video"]
            )
            self.assertIn("Hidream", cu.engines()["image"])
            self.assertEqual(cu.engines()["video"], ["video"])
        finally:
            addons.restore_stream(cu.IDENT)

    def test_nouveau_format_des_listes_de_comfyui(self):
        SERVICE["mode"], SERVICE["combo"] = "diffusion", True
        cu.CACHE["modeles"] = (0, None)
        try:
            self.assertIn("flux1-dev-fp8.safetensors", cu.list_models(forcer=True)["modeles"]["diffusion_models"])
            cu.generate_tool({"prompt": "x", "modele": "flux1-dev"}, self.ctx())
            self.assertEqual(SERVICE["soumis"][-1]["prompt"]["11"]["inputs"]["clip_name1"], "t5xxl_fp16.safetensors")
        finally:
            SERVICE["combo"] = False

    def test_aucun_modele_d_image_installe(self):
        SERVICE["mode"] = "diffusion"
        for cle in DIFFUSION:
            DIFFUSION[cle] = (DIFFUSION[cle][0], [])
        cu.CACHE["modeles"] = (0, None)
        try:
            with self.assertRaises(_m.ToolError) as e:
                cu.generate_tool({"prompt": "x"}, self.ctx())
            self.assertIn("aucun modèle d'image", str(e.exception))
        finally:
            DIFFUSION["UNETLoader"] = (
                "unet_name",
                [
                    "flux1-dev-fp8.safetensors",
                    "qwen_image_fp8_e4m3fn.safetensors",
                    "z_image_turbo_bf16.safetensors",
                    "mystere_xl.safetensors",
                ],
            )
            DIFFUSION["CLIPLoader"] = (
                "clip_name",
                [
                    "t5xxl_fp16.safetensors",
                    "clip_l.safetensors",
                    "qwen_2.5_vl_7b_fp8_scaled.safetensors",
                    "qwen_3_4b.safetensors",
                ],
            )
            DIFFUSION["VAELoader"] = ("vae_name", ["ae.safetensors", "qwen_image_vae.safetensors"])

    def test_les_outils_n_existent_que_si_l_addon_est_actif(self):
        from lutin import agent, change_review

        base = dict(_m.settings(), web=True)

        def noms(mode):
            return {t["function"]["name"] for t in agent.mode_tools(dict(base, mode=mode))}

        comfy = {"comfy_generer", "comfy_modeles"}
        self.assertFalse(comfy & noms("polyvalent"), "addon désactivé : le modèle ne voit pas ces outils")
        with self.assertRaises(_m.ToolError):
            change_review.call_tool("comfy_generer", {"prompt": "x"}, self.ctx())
        vrai = addons.actif
        addons.actif = lambda ident: True
        try:
            self.assertTrue(comfy <= noms("polyvalent"))
            self.assertEqual(
                comfy & noms("recherche"),
                {"comfy_modeles"},
                "en lecture seule, le modèle peut voir les modèles mais pas générer",
            )
            self.assertFalse(comfy & noms("discussion"))
            self.assertIn("Modèles installés", change_review.call_tool("comfy_modeles", {}, self.ctx()))
            self.assertIn(
                "lutin_00001_.png", change_review.call_tool("comfy_generer", {"prompt": "un phare"}, self.ctx())
            )
        finally:
            addons.actif = vrai


if __name__ == "__main__":
    unittest.main()
