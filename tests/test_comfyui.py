"""The ComfyUI addon: detection, installed models (API or folder), generation with agreement, editable workflow, clean stop, guards.

Every case runs twice (ADR 0034, V2 E-1): on the add-on path, and on the trial's MCP path, where Lutin starts
`mcp_servers/comfyui.py` and that server submits the job to the fake ComfyUI and waits for it. The lifecycle (memory
freed, ComfyUI started and closed) stays Lutin's on both paths."""

import json
import os
import tempfile
import threading
import time
import unittest
import unittest.mock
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

from lutin import addons, addons_comfyui as cu, integration_trial  # noqa: E402
from lutin.addons_comfyui import from_image, generate as cu_generate  # noqa: E402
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

    def _rep(self, code, body):
        d = json.dumps(body).encode("utf-8")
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
        ):  # an install without checkpoint: only diffusion models (Flux, Qwen-Image, Z-Image)
            for noeud, (champ, names) in DIFFUSION.items():
                if self.path.startswith("/object_info/" + noeud):
                    if SERVICE["sans_clip"] and noeud == "CLIPLoader":
                        return self._rep(200, {noeud: {"input": {"required": {champ: [[], {}]}}}})
                    if SERVICE.get("combo"):  # ComfyUI's new format: ["COMBO", {"options": [...]}]
                        return self._rep(
                            200,
                            {
                                noeud: {
                                    "input": {"required": {champ: ["COMBO", {"multiselect": False, "options": names}]}}
                                }
                            },
                        )
                    return self._rep(200, {noeud: {"input": {"required": {champ: [names, {}]}}}})
            if self.path.startswith("/object_info/CheckpointLoaderSimple"):
                return self._rep(200, {"CheckpointLoaderSimple": {"input": {"required": {"ckpt_name": [[], {}]}}}})
        for noeud, champ, names in (
            ("CheckpointLoaderSimple", "ckpt_name", ["sdxl.safetensors", "sd15.safetensors"]),
            ("LoraLoader", "lora_name", ["style.safetensors"]),
        ):
            if self.path.startswith("/object_info/" + noeud):
                return self._rep(200, {noeud: {"input": {"required": {champ: [names, {}]}}}})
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
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8") or "{}")
        if self.path.startswith("/interrupt"):
            SERVICE["interrompu"] += 1
            return self._rep(200, {})
        if self.path.startswith("/prompt"):
            if SERVICE["refus"]:
                SERVICE.setdefault("refuses", []).append(body)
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
            SERVICE["soumis"].append(body)
            return self._rep(200, {"prompt_id": "abc", "number": 1, "node_errors": {}})
        return self._rep(404, {})


class FauxSiteDeModeles(BaseHTTPRequestHandler):
    """A site serving model files (and traps: web page, redirect to another site, truncated file, slow sending)."""

    def log_message(self, *a):
        pass

    def do_GET(self):
        chemin = self.path.split("?")[0]
        if chemin == "/modele.safetensors":
            body = b"x" * 3_000_000
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif chemin == "/page.safetensors":
            body = b"<html>connecte-toi</html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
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
    PATH = "addon"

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
        )  # the layout of the portable version: ComfyUI/ and python_embeded/ side by side

    @classmethod
    def tearDownClass(cls):
        integration_trial.close()
        cls.serveur.shutdown()
        cls.serveur.server_close()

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
        addons.save_settings(cu.IDENT, {"port": str(self.port), "dossier": "", "modele": "", "chemin": self.PATH})
        integration_trial.records_path().unlink(missing_ok=True)
        self.addCleanup(setattr, cu_generate, "POLL_S", cu_generate.POLL_S)
        cu_generate.POLL_S = 0.01  # the server of the MCP path looks as often as the patched sleep below
        self.vram = []
        self.vrai_vram = _m.free_vram
        _m.free_vram = lambda *a, **k: self.vram.append(1)
        self.vrai_pause = time.sleep
        cu.time.sleep = lambda s: self.vrai_pause(0.01)  # the test does not wait the 2 s between two looks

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

    def test_check_detection_and_folder_found_by_comfyui_itself(self):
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

    def test_models_by_api_then_by_folder(self):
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

    def test_generate_image_with_agreement_and_typed_values(self):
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
        for fake in (
            {"prompt": ""},
            {"prompt": "x", "type": "hologramme"},
            {"prompt": "x", "largeur": "beaucoup"},
            {"prompt": "x", "type": "video"},
        ):
            with self.assertRaises(_m.ToolError):
                cu.generate_tool(fake, self.ctx())

    def test_created_image_attached_to_result_to_be_shown_in_conversation(self):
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
        # a path leaving the output folder is never copied
        self.assertEqual(cu._show(["../main.py", "../../secret.png"], self.ctx()), [])

    def _photo(self, width=1600, height=800):
        from lutin import images

        (COMFY / "output").mkdir(exist_ok=True)
        addons.save_settings(cu.IDENT, {"dossier": str(COMFY)})
        head = b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + width.to_bytes(4, "big") + height.to_bytes(4, "big")
        return images.save(head + b"photo")

    def test_an_image_of_the_conversation_is_changed(self):
        photo = self._photo()
        conv = {"messages": [{"role": "user", "content": "En hiver", "images": [photo]}]}
        read = {}
        submit = FauxComfy.do_POST

        def look(handler):  # what ComfyUI finds in its folder while it works
            for file in (COMFY / "input").glob("lutin-*"):
                read[file.name] = file.read_bytes()
            submit(handler)

        with unittest.mock.patch.object(FauxComfy, "do_POST", look):
            res = cu.generate_tool({"prompt": "the same street in winter", "image": "derniere"}, self.ctx(conv=conv))
        self.assertIn("lutin_00001_.png", res)
        title, detail, _auto = self.accords[0]
        self.assertIn("Modifier une image", title)
        self.assertIn("60 %", detail)
        wf = SERVICE["soumis"][0]["prompt"]
        self.assertEqual(wf["3"]["inputs"]["denoise"], 0.6)
        self.assertEqual(wf["5"], {"class_type": "VAEEncode", "inputs": {"pixels": ["lutin_size", 0], "vae": ["4", 2]}})
        size = wf["lutin_size"]["inputs"]
        self.assertEqual(
            (size["width"], size["height"]), (1456, 720), "the shape of the photo, the pixels of the model"
        )
        name = wf["lutin_image"]["inputs"]["image"]
        self.assertTrue(read[name].endswith(b"photo"), "ComfyUI reads the image")
        self.assertEqual(list((COMFY / "input").glob("lutin-*")), [], "and its copy leaves with the job")

    def test_which_image_and_how_much(self):
        photo = self._photo()
        old = {"role": "tool", "medias": ["0" * 20 + ".png"], "medias_fichiers": {"0" * 20 + ".png": "C:/x/gone.png"}}
        named = {"role": "tool", "medias": [photo], "medias_fichiers": {photo: "C:\\ComfyUI\\output\\lutin_7_.png"}}
        conv = {"messages": [old, named]}
        for asked, change, expected in (
            ("lutin_7_.png", "leger", 0.35),
            (photo, "0,9", 0.9),
            ("derniere", "fort", 0.8),
        ):
            SERVICE["histoire"] = 0
            cu.generate_tool({"prompt": "x", "image": asked, "changement": change}, self.ctx(conv=conv))
            self.assertEqual(SERVICE["soumis"][-1]["prompt"]["3"]["inputs"]["denoise"], expected)
        sent = len(SERVICE["soumis"])
        for args, said in (
            ({"image": "C:/Windows/win.ini"}, "Je ne trouve pas l'image"),
            ({"image": "gone.png"}, "Je ne trouve pas l'image"),
            ({"image": "derniere", "changement": "beaucoup"}, "changement"),
            ({"image": "derniere", "type": "son"}, "Seule une image"),
        ):
            with self.subTest(args), self.assertRaises(_m.ToolError) as refused:
                cu.generate_tool({"prompt": "x", **args}, self.ctx(conv=conv))
            self.assertIn(said, str(refused.exception))
        with self.assertRaises(_m.ToolError) as refused:
            cu.generate_tool({"prompt": "x", "image": "derniere"}, self.ctx(conv={"messages": []}))
        self.assertIn("pas d'image", str(refused.exception))
        self.assertEqual(len(SERVICE["soumis"]), sent, "nothing was sent")

    def test_every_workflow_delivered_starts_from_an_image(self):
        for key, workflow in addons.stream(cu.IDENT)["workflows"].items():
            if key in ("video", "son"):
                continue
            with self.subTest(key):
                wf = from_image.starting_from(
                    workflow, {"image": "a.png", "largeur": 1024, "hauteur": 1024, "force": 0.4}
                )
                kinds = [node["class_type"] for node in wf.values()]
                self.assertIn("VAEEncode", kinds)
                self.assertFalse([kind for kind in kinds if kind.startswith("Empty")])
                self.assertEqual([n["inputs"]["denoise"] for n in wf.values() if "denoise" in n["inputs"]], [0.4])

    def test_the_size_of_a_photo_is_the_one_people_see(self):
        frame = b"\xff\xc0\x00\x11\x08" + (3000).to_bytes(2, "big") + (4000).to_bytes(2, "big") + b"\x03" + b"\0" * 12
        tiff = b"II*\0\x08\0\0\0\x01\0" + b"\x12\x01\x03\0\x01\0\0\0\x06\0\0\0" + b"\0" * 4
        note = b"Exif\0\0" + tiff
        note = b"\xff\xe1" + (len(note) + 2).to_bytes(2, "big") + note
        self.assertEqual(from_image.size_of(b"\xff\xd8" + frame), (4000, 3000))
        self.assertEqual(from_image.size_of(b"\xff\xd8" + note + frame), (3000, 4000), "a phone held upright")
        self.assertEqual(from_image.size_of(b"GIF89a\x40\x01\xf0\0"), (320, 240))
        self.assertIsNone(from_image.size_of(b"\xff\xd8\xff\xe1\xff"))
        self.assertEqual(from_image.fitted((100, 2000), 1024 * 1024), (512, 2048), "a very long one is cut")
        self.assertEqual(from_image.fitted(None, 1024 * 1024), (1024, 1024))

    def test_deleting_created_image_erases_file_and_copy_never_outside_output(self):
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

    def test_automatic_agreement_boxes_also_apply_to_generate(self):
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

    def test_a_model_roughly_named_by_user_is_respected(self):
        addons.save_settings(cu.IDENT, {"modele": "sd15.safetensors"})
        casse = {
            "messages": [{"role": "user", "content": "génère-le en SDXL"}]
        }  # the language model proposes the full name of the file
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

    def test_in_a_mission_the_request_is_the_specification(self):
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

    def test_refusal_dry_run_errors_and_stop(self):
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

    def test_custom_workflow_and_unknown_brands(self):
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

    def test_download_a_model_into_the_right_folder_and_refuse_the_rest(self):
        site = ThreadingHTTPServer(("127.0.0.1", 0), FauxSiteDeModeles)
        threading.Thread(target=site.serve_forever, daemon=True).start()
        self.addCleanup(site.shutdown)
        base = "http://127.0.0.1:%d" % site.server_address[1]
        vrai_sleep = cu.time.sleep
        cu.time.sleep = self.vrai_pause  # the slow site needs real time
        self.addCleanup(setattr, cu.time, "sleep", vrai_sleep)
        # the names and the sites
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
        # nothing without an install folder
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
        # a real download, on a fake disk big enough: the test does not depend on the free space of the machine running it
        from collections import namedtuple
        from unittest import mock

        grand = namedtuple("usage", "total used free")(10**13, 0, 10**13)
        disque = mock.patch.object(cu.shutil, "disk_usage", lambda path: grand)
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
        # nothing is overwritten
        cu.start_download(base + "/modele.safetensors", "loras")
        self.assertEqual(self.attendre_fin_telechargement(), "erreur")
        self.assertIn("existe déjà", cu.DOWNLOAD["erreur"])
        # the traps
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

    def test_folder_diagnosis_and_choice_of_parent_folder(self):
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
        # detect: found by itself → kept; not found → said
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

    def test_lutin_starts_comfyui_itself_closes_it_and_leaves_the_users_alone(self):
        addons.save_settings(cu.IDENT, {"dossier": str(COMFY)})
        lancements, arrets, ordre = [], [], []

        class Fake:
            def __init__(self, commande, **kw):
                lancements.append((commande, kw.get("cwd")))
                ordre.append("lancement")
                SERVICE["panne"] = False  # « ComfyUI starts »: it answers now
                self.fini = False

            def poll(self):
                return 1 if self.fini else None

            def terminate(self):
                arrets.append(1)
                self.fini = True

            def wait(self, timeout=None):
                return 0

            def kill(self):
                self.terminate()

        vrai_popen = cu.subprocess.Popen
        cu.subprocess.Popen = Fake
        _m.free_vram = lambda *a, **k: ordre.append("memoire")
        self.addCleanup(setattr, cu.subprocess, "Popen", vrai_popen)
        # off: Lutin starts it (after giving the memory back to the language model), generates, then closes it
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
        # setting "do not close again"
        addons.save_settings(cu.IDENT, {"fermer_apres": "non"})
        SERVICE.update(panne=True, histoire=0)
        cu.generate_tool({"prompt": "x"}, self.ctx())
        self.assertEqual((len(lancements), len(arrets)), (2, 1), "lancé, mais laissé ouvert")
        cu.stop_comfyui()
        addons.save_settings(cu.IDENT, {"fermer_apres": "oui"})
        # already opened by the user: neither started nor closed
        SERVICE.update(panne=False, histoire=0)
        cu.generate_tool({"prompt": "x"}, self.ctx())
        self.assertEqual(
            (len(lancements), len(arrets)), (2, 2), "le ComfyUI de l'utilisateur n'est jamais fermé par Lutin"
        )

    def test_impossible_or_too_long_start_gives_clear_message(self):
        addons.save_settings(cu.IDENT, {"dossier": str(COMFY)})
        vrai_popen, vrai_delai = cu.subprocess.Popen, cu.process.TIMEOUT_STARTUP
        self.addCleanup(setattr, cu.subprocess, "Popen", vrai_popen)
        self.addCleanup(setattr, cu.process, "TIMEOUT_STARTUP", vrai_delai)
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
        # no folder, no Python: we say so
        addons.save_settings(cu.IDENT, {"dossier": ""})
        vrai_trouver = cu.folder.find_folder
        cu.folder.find_folder = lambda *a, **k: ""
        self.addCleanup(setattr, cu.folder, "find_folder", vrai_trouver)
        with self.assertRaises(_m.ToolError) as e:
            cu.generate_tool({"prompt": "x"}, self.ctx())
        self.assertIn("ne trouve pas ComfyUI", str(e.exception))

    def test_diffusion_models_without_checkpoint_flux_qwen_and_zimage(self):
        """An install without checkpoint (its models are in diffusion_models): the model name decides the workflow, and the text encoder and VAE are chosen among those installed."""
        SERVICE["mode"] = "diffusion"
        cu.CACHE["modeles"] = (0, None)
        self.assertIn(
            "flux1-dev-fp8.safetensors → image_flux",
            cu.text_models(),
            "le modèle voit à quelle famille appartient chaque fichier",
        )
        # Flux: UNETLoader + two text encoders + VAE, no CheckpointLoader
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
        # no model asked: the first recognised diffusion model
        SERVICE["histoire"] = 0
        cu.generate_tool({"prompt": "x"}, self.ctx())
        self.assertEqual(SERVICE["soumis"][-1]["prompt"]["10"]["inputs"]["unet_name"], "flux1-dev-fp8.safetensors")
        # unknown family: clear message, nothing is sent
        before = len(SERVICE["soumis"])
        with self.assertRaises(_m.ToolError) as e:
            cu.generate_tool({"prompt": "x", "modele": "mystere_xl"}, self.ctx())
        self.assertIn("famille", str(e.exception))
        # a file is missing (no text encoder installed): we say which and where
        SERVICE["sans_clip"] = True
        cu.CACHE["modeles"] = (0, None)
        with self.assertRaises(_m.ToolError) as e:
            cu.generate_tool({"prompt": "x", "modele": "flux1-dev"}, self.ctx())
        self.assertIn("encodeur de texte", str(e.exception))
        self.assertIn("text_encoders", str(e.exception))
        self.assertEqual(len(SERVICE["soumis"]), before, "rien n'est envoyé à ComfyUI quand il manque un fichier")

    def test_dropdown_of_usable_models_and_tool_offering_only_what_works(self):
        """The « Model to use » setting is a list (never a free field) that only holds what Lutin knows how to run; the language model only sees these models and the types that have an engine."""
        import copy

        SERVICE["mode"] = "diffusion"
        cu.CACHE["modeles"] = (0, None)
        names = [m["nom"] for m in cu.usable_models()]
        self.assertTrue({"flux1-dev-fp8.safetensors"} <= set(names))
        self.assertTrue(any("qwen_image" in n for n in names) and any("z_image" in n for n in names))
        self.assertTrue(any("mystere_xl" in n for n in cu.unusable_models()), "une famille inconnue n'est pas proposée")
        self.assertFalse(any("mystere_xl" in n for n in names))
        choix = cu.choices("modele")
        self.assertEqual(choix[0][0], "", "la première entrée est « Automatique »")
        self.assertTrue(any("Z-Image" in libelle for _, libelle in choix))
        self.assertIsNone(cu.choices("port"), "les autres réglages gardent leur forme")
        # the addon card holds this list, and keeps visible a saved model that has disappeared
        addons.save_settings(cu.IDENT, {"modele": "ancien_modele.safetensors"})
        champ = next(c for c in addons.describe(cu.IDENT)["reglages"] if c["cle"] == "modele")
        valeurs = [v for v, _ in champ["choix"]]
        self.assertIn("flux1-dev-fp8.safetensors", valeurs)
        self.assertIn("ancien_modele.safetensors", valeurs, "un modèle enregistré mais introuvable reste affiché")
        self.assertIn("introuvable", dict(champ["choix"])["ancien_modele.safetensors"])
        # the tool shown to the language model: available types and usable models
        from lutin import tools

        tool = next(o for o in tools.TOOLS if o["function"]["name"] == "comfy_generer")
        adapte = cu.adapt_tool(tool)
        props = adapte["function"]["parameters"]["properties"]
        self.assertEqual(props["type"]["enum"], ["image"], "pas de moteur vidéo ni son : ils ne sont pas proposés")
        self.assertIn("flux1-dev-fp8.safetensors", props["modele"]["description"])
        self.assertNotIn("mystere_xl", props["modele"]["description"])
        self.assertIn(
            "ancien_modele.safetensors",
            props["modele"]["description"],
            "le choix de l'utilisateur est rappelé au modèle",
        )
        # the user adds a video engine and a family with its workflow: they appear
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
                cu.adapt_tool(tool)["function"]["parameters"]["properties"]["type"]["enum"], ["image", "video"]
            )
            self.assertIn("Hidream", cu.engines()["image"])
            self.assertEqual(cu.engines()["video"], ["video"])
        finally:
            addons.restore_stream(cu.IDENT)

    def test_comfyui_new_list_format(self):
        SERVICE["mode"], SERVICE["combo"] = "diffusion", True
        cu.CACHE["modeles"] = (0, None)
        try:
            self.assertIn("flux1-dev-fp8.safetensors", cu.list_models(forcer=True)["modeles"]["diffusion_models"])
            cu.generate_tool({"prompt": "x", "modele": "flux1-dev"}, self.ctx())
            self.assertEqual(SERVICE["soumis"][-1]["prompt"]["11"]["inputs"]["clip_name1"], "t5xxl_fp16.safetensors")
        finally:
            SERVICE["combo"] = False

    def test_no_image_model_installed(self):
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

    def test_tools_exist_only_if_addon_is_active(self):
        from lutin import agent, change_review

        base = dict(_m.settings(), web=True)

        def names(mode):
            return {t["function"]["name"] for t in agent.mode_tools(dict(base, mode=mode))}

        comfy = {"comfy_generer", "comfy_modeles"}
        self.assertFalse(comfy & names("polyvalent"), "addon désactivé : le modèle ne voit pas ces outils")
        with self.assertRaises(_m.ToolError):
            change_review.call_tool("comfy_generer", {"prompt": "x"}, self.ctx())
        vrai = addons.actif
        addons.actif = lambda ident: True
        try:
            self.assertTrue(comfy <= names("polyvalent"))
            self.assertEqual(
                comfy & names("recherche"),
                {"comfy_modeles"},
                "en lecture seule, le modèle peut voir les modèles mais pas générer",
            )
            self.assertFalse(comfy & names("discussion"))
            self.assertIn("Modèles installés", change_review.call_tool("comfy_modeles", {}, self.ctx()))
            self.assertIn(
                "lutin_00001_.png", change_review.call_tool("comfy_generer", {"prompt": "un phare"}, self.ctx())
            )
        finally:
            addons.actif = vrai

    # --- the trial (ADR 0034): each generation is recorded with its path, the lifecycle is the same
    def test_each_generation_is_recorded_with_its_path(self):
        self.assertIn("Terminé", cu.generate_tool({"prompt": "x"}, self.ctx()))
        SERVICE.update(histoire=0, erreur_historique=True)
        self.assertIn("out of memory", cu.generate_tool({"prompt": "x"}, self.ctx()))
        cu.generate_tool({"prompt": "x"}, self.ctx(accord=False))
        lines = integration_trial.records()
        self.assertEqual([(r["path"], r["ok"]) for r in lines], [(self.PATH, True), (self.PATH, False)])
        self.assertIn("out of memory", lines[1]["error"])
        self.assertEqual(len(self.vram), 2, "the language model gives the card up before each job, on both paths")
        if self.PATH == "mcp":
            self.assertGreater(lines[0].get("peak_bytes") or 0, 0)


class ComfyUIThroughMcp(ComfyUI):
    """The same cases on the MCP path: only the submission and the wait move into the server."""

    PATH = "mcp"

    @classmethod
    def setUpClass(cls):
        """The folders of the fake ComfyUI are already there (the add-on path's class made them): only a new server."""
        cls.serveur = ThreadingHTTPServer(("127.0.0.1", 0), FauxComfy)
        cls.port = cls.serveur.server_address[1]
        threading.Thread(target=cls.serveur.serve_forever, daemon=True).start()

    def test_the_job_goes_through_the_server_with_the_port_of_the_settings(self):
        cu.generate_tool({"prompt": "x"}, self.ctx())
        from lutin import mcp

        connection = mcp.CONNECTIONS["trial:comfyui"]
        self.assertEqual(connection.serveur["env"]["COMFYUI_PORT"], str(self.port))
        self.assertEqual(connection.serveur["commande"], integration_trial.command("comfyui"))
        self.assertEqual(len(SERVICE["soumis"]), 1)


class TrialRunner(unittest.TestCase):
    """tools/integration_trial.py plays ComfyUI's ten tasks on both paths and reads the thresholds it can."""

    @classmethod
    def setUpClass(cls):
        cls.serveur = ThreadingHTTPServer(("127.0.0.1", 0), FauxComfy)
        threading.Thread(target=cls.serveur.serve_forever, daemon=True).start()
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "trial_runner", Path(__file__).resolve().parent.parent / "tools" / "integration_trial.py"
        )
        cls.runner = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.runner)

    @classmethod
    def tearDownClass(cls):
        integration_trial.close()
        cls.serveur.shutdown()
        cls.serveur.server_close()

    def test_the_set_runs_on_both_paths_and_the_saved_setting_stays(self):
        SERVICE.update(panne=False, soumis=[], histoire=0, refus=False, interrompu=0, erreur_historique=False)
        SERVICE.update(mode="checkpoints", sans_clip=False, refuses=[])
        cu.CACHE["modeles"] = (0, None)
        addons.save_settings(cu.IDENT, {"port": str(self.serveur.server_address[1]), "dossier": "", "modele": ""})
        addons.save_settings(cu.IDENT, {"chemin": "addon"})
        integration_trial.records_path().unlink(missing_ok=True)
        real_free, real_sleep, real_poll = _m.free_vram, time.sleep, cu_generate.POLL_S
        _m.free_vram = lambda *a, **k: None
        cu.time.sleep = lambda s: real_sleep(0.01)
        cu_generate.POLL_S = 0.01
        self.addCleanup(setattr, _m, "free_vram", real_free)
        self.addCleanup(setattr, cu.time, "sleep", real_sleep)
        self.addCleanup(setattr, cu_generate, "POLL_S", real_poll)
        tasks = self.runner.load_tasks("comfyui")
        self.assertEqual(len(tasks), 10, "ADR 0034: ten requests per service")

        def before_each(task):
            SERVICE.update(
                histoire=-(10**6) if task.get("setup") == "short_wait" else 0,
                refus=task.get("setup") == "unknown_node",
            )

        real_stream = addons.stream
        results = self.runner.play("comfyui", tasks, ["addon", "mcp"], before_each)
        for path in ("addon", "mcp"):
            done = results[path]["tasks"]
            self.assertEqual([(t["outcome"], t["approvals"]) for t in done], [(t["expect"], 1) for t in tasks], path)
        self.assertIs(addons.stream, real_stream, "the setup is put back")
        self.assertEqual(addons.settings(cu.IDENT).get("chemin"), "addon", "the saved setting is not changed")
        refused = [json.dumps(body) for body in SERVICE.get("refuses", [])]
        self.assertEqual(len(refused), 2, "one refused job per path")
        self.assertTrue(all("LutinTrialNodeThatDoesNotExist" in body for body in refused), "the unknown node was sent")
        lines = integration_trial.records()
        self.assertEqual([r["path"] for r in lines], ["addon"] * 10 + ["mcp"] * 10)
        verdicts = {c: v for c, v, _ in self.runner.judge("comfyui", results, lines)}
        self.assertEqual((verdicts["success"], verdicts["approvals"], verdicts["server RAM"]), ("pass", "pass", "pass"))


if __name__ == "__main__":
    unittest.main()
