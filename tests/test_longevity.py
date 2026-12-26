"""Lutin left without an update for months: what the engines, the catalogues and the models become in the meantime must
not stop it. Each test is a change that has happened, or will, on the side of the others."""

import copy
import io
import json
import sys
import tempfile
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import context  # noqa: F401, E402  (the test environment)

from lutin import (  # noqa: E402
    disk_room,
    locked_requirements,
    model_discovery,
    model_variants,
    ollama_client,
)
from lutin import cuda_support, ed25519, engine_catalog, engine_updates, engines, exllamav3, model_catalog, updates  # noqa: E402
from lutin import llamacpp_engine as ml  # noqa: E402

SEED = bytes(range(32))
RECENT = {"driver": (13, 1), "card": 8.9}
OLD_DRIVER = {"driver": (12, 4), "card": 8.9}
OLD_CARD = {"driver": (13, 0), "card": 6.1}


def release(tag, *names):
    return {
        "tag_name": tag,
        "assets": [
            {"name": name.format(tag), "browser_download_url": "https://x/" + name.format(tag)} for name in names
        ],
    }


CUDA_13 = ("llama-{}-bin-win-cuda-13.5-x64.zip", "cudart-llama-bin-win-cuda-13.5-x64.zip")
CUDA_12 = ("llama-{}-bin-win-cuda-12.4-x64.zip", "cudart-llama-bin-win-cuda-12.4-x64.zip")
VULKAN, PROCESSOR = "llama-{}-bin-win-vulkan-x64.zip", "llama-{}-bin-win-cpu-x64.zip"


def names(choice):
    return [asset["name"] for asset in choice[1]] if choice else None


class LlamaFiles(unittest.TestCase):
    """The day llama.cpp stops publishing for CUDA 12."""

    def test_the_next_cuda_is_taken_when_the_driver_accepts_it(self):
        releases = [release("b900", *CUDA_13, VULKAN, PROCESSOR)]
        self.assertEqual(
            names(ml.choose_files(releases, "windows", "amd64", "cuda", cuda=RECENT)),
            ["llama-b900-bin-win-cuda-13.5-x64.zip", "cudart-llama-bin-win-cuda-13.5-x64.zip"],
        )
        for facts in (OLD_DRIVER, OLD_CARD, None):
            self.assertIsNone(ml.choose_files(releases, "windows", "amd64", "cuda", cuda=facts), facts)

    def test_cuda_12_stays_first_as_long_as_it_is_published(self):
        releases = [release("b900", *CUDA_13, *CUDA_12)]
        self.assertIn("cuda-12.4", names(ml.choose_files(releases, "windows", "amd64", "cuda", cuda=RECENT))[0])

    def test_the_program_and_its_libraries_are_of_the_same_version(self):
        releases = [release("b900", CUDA_13[0], CUDA_12[1])]
        self.assertIsNone(ml.choose_files(releases, "windows", "amd64", "cuda", cuda=RECENT))

    def test_other_names_and_processors(self):
        releases = [
            release(
                "b900",
                "llama-{}-bin-linux-cuda-14.0-arm64.tar.xz",
                "cudart-llama-{}-bin-linux-cuda-14.0-arm64.tar.xz",
                "llama-{}-bin-linux-x64.tar.gz",
                "llama-{}-bin-win-vulkan-arm64.zip",
            )
        ]
        self.assertTrue(ml.choose_files(releases, "linux", "aarch64", "cuda", cuda={"driver": (14, 0), "card": 9.0}))
        self.assertTrue(ml.choose_files(releases, "linux", "x86_64", "cpu"))
        self.assertTrue(ml.choose_files(releases, "windows", "arm64", "vulkan"))

    def test_the_driver_and_the_card_are_read(self):
        old = "| NVIDIA-SMI 551.23      Driver Version: 551.23    CUDA Version: 12.4 |"
        new = "| NVIDIA-SMI 610.10  KMD Version: 610.10  CUDA UMD Version: 13.4 |"
        self.assertEqual((cuda_support.parse_driver(old), cuda_support.parse_driver(new)), ((12, 4), (13, 4)))
        self.assertIsNone(cuda_support.parse_driver("NVIDIA-SMI has failed"))
        self.assertEqual(cuda_support.parse_cards("8.9\n6.1\n"), 6.1)
        self.assertIsNone(cuda_support.parse_cards('Field "compute_cap" is not a valid field to query.'))


class LlamaInstall(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="lutin-longevity-"))
        before = dict(engines.CONTEXT)
        self.addCleanup(engines.CONTEXT.update, before)
        engines.CONTEXT.update(
            donnees=lambda: self.folder, en_docker=lambda: False, hors_ligne=lambda: False, profil=lambda: None
        )
        self.engine = ml.LlamaCppEngine()
        for target, value in (
            ("lutin.llamacpp_engine.common._system", lambda: "windows"),
            ("lutin.llamacpp_engine._system", lambda: "windows"),
            ("platform.machine", lambda: "AMD64"),
        ):
            patch = mock.patch(target, value)
            patch.start()
            self.addCleanup(patch.stop)

    def attempt(self, pages, facts, installed="", wished="cuda"):
        """(what was asked for download, or None, the refusal) of an installation that stops at the download."""
        asked = []

        def http(url):
            number = int(url.rpartition("&page=")[2]) if "&page=" in url else 1
            return pages[number - 1] if number <= len(pages) else []

        def download(url, *rest, **options):
            asked.append(url.rpartition("/")[2])
            raise OSError("the test stops here")

        ml.configure("llamacpp", variante=wished, variante_installee=installed)
        with (
            mock.patch.object(cuda_support, "read", lambda *a: facts),
            mock.patch.object(ml.LlamaCppEngine, "server_installed", lambda one: Path("x") if installed else None),
            self.assertRaises(ml.EngineError) as refusal,
        ):
            self.engine.install(lambda *a: None, http_json=http, download=download)
        return (asked[0] if asked else None), str(refusal.exception)

    def test_an_update_never_leaves_the_card_without_a_word(self):
        pages = [[release("b900", *CUDA_13, VULKAN, PROCESSOR)]]
        asked, said = self.attempt(pages, OLD_DRIVER, installed="cuda")
        self.assertIsNone(asked)
        self.assertIn("pilote NVIDIA plus récent", said)
        asked, said = self.attempt([[release("b900", PROCESSOR)]], {}, installed="vulkan", wished="vulkan")
        self.assertIsNone(asked)
        self.assertIn("reste en place", said)

    def test_a_first_installation_takes_the_nearest_build(self):
        pages = [[release("b900", *CUDA_13, VULKAN, PROCESSOR)]]
        self.assertEqual(self.attempt(pages, OLD_CARD)[0], "llama-b900-bin-win-vulkan-x64.zip")
        self.assertEqual(self.attempt([[release("b900", PROCESSOR)]], OLD_CARD)[0], "llama-b900-bin-win-cpu-x64.zip")

    def test_files_missing_from_the_latest_versions_are_looked_for_further(self):
        pages = [[release("b900", PROCESSOR)], [release("b880", PROCESSOR)], [release("b870", *CUDA_12, PROCESSOR)]]
        self.assertEqual(self.attempt(pages, RECENT, installed="cuda")[0], "llama-b870-bin-win-cuda-12.4-x64.zip")

    def test_a_mac_with_an_intel_processor_is_sent_to_ollama(self):
        apple = release("b900", "llama-b900-bin-macos-arm64.tar.gz")
        with (
            mock.patch("lutin.llamacpp_engine.common._system", lambda: "macos"),
            mock.patch("platform.machine", lambda: "x86_64"),
        ):
            asked, said = self.attempt([[apple]], {}, wished="metal")
        self.assertIsNone(asked)
        self.assertIn("Utilise Ollama", said)
        self.assertNotIn("github.com", said)

    def test_the_update_is_still_offered_when_only_the_next_cuda_is_published(self):
        ml.configure("llamacpp", variante_installee="cuda")
        with (
            mock.patch.object(ml.LlamaCppEngine, "server_installed", lambda one: Path("x")),
            mock.patch.object(ml.LlamaCppEngine, "version", lambda one: "b800 (cuda)"),
        ):
            found = engine_updates._latest_llamacpp(self.engine, lambda url: [release("b900", *CUDA_13)])
        self.assertEqual(found, ("b800 (cuda)", "b900"))


class ExLlamaGroup(unittest.TestCase):
    PROJECT = """
[project]
name = "tabbyAPI"
[project.optional-dependencies]
dev = ["ruff"]
cu12 = ["exllamav3 @ https://x/a.whl ; platform_system == 'Windows' and python_version == '3.12'"]
cu13 = [
  "exllamav3 @ https://x/b.whl ; platform_system == 'Windows' and python_version == '3.12'",
  "exllamav3 @ https://x/c.whl ; platform_system == 'Windows' and python_version == '3.14'",
]
"""

    def setUp(self):
        self.code = Path(tempfile.mkdtemp(prefix="lutin-tabby-"))
        (self.code / "pyproject.toml").write_text(self.PROJECT, encoding="utf-8")

    def test_the_group_that_has_a_file_for_this_python(self):
        self.assertEqual(exllamav3.dependency_group(self.code, (3, 12), RECENT), "cu12")
        self.assertEqual(exllamav3.dependency_group(self.code, (3, 14), RECENT), "cu13", "cu12 has nothing for 3.14")

    def test_a_driver_too_old_is_said_before_several_gigabytes(self):
        with self.assertRaisesRegex(ValueError, "CUDA 13"):
            exllamav3.dependency_group(self.code, (3, 14), OLD_DRIVER)

    def test_a_code_that_does_not_say_keeps_the_usual_group(self):
        (self.code / "pyproject.toml").write_text("[project]\nname = 'x'\n", encoding="utf-8")
        self.assertEqual(exllamav3.dependency_group(self.code, (3, 12), RECENT), "cu12")


class FutureModels(unittest.TestCase):
    """The model catalogue as a later Lutin will publish it, read by this one."""

    def setUp(self):
        self.shipped = json.loads(model_catalog.SHIPPED_FILE.read_text(encoding="utf-8"))
        future = copy.deepcopy(self.shipped)
        future["version"] += 5
        future["themes"] = {"new": "part"}
        first, second, third = future["modeles"][:3]
        first["capacites"] = [*first["capacites"], "audio"]
        first["notes"] = {**first["notes"], "voix": 9}
        first["phrase"] = "x" * 200
        second["notes"] = {"voix": 9}  # made for a role this version does not have
        third["go"] = "4 Go"
        future["modeles"].append(dict(copy.deepcopy(self.shipped["modeles"][3]), id="next-year:9b", nom="Next year"))
        self.future, self.left_out = future, {second["id"], third["id"]}
        self.folder = Path(tempfile.mkdtemp(prefix="lutin-catalogue-"))

    def test_the_new_models_arrive_and_the_unknown_is_left_out(self):
        answer = (200, {}, json.dumps(self.future).encode())
        self.assertEqual(updates.download_catalogue("https://x/m.json", self.folder, lambda *a: answer), "maj")
        read = model_catalog.load(self.folder / "catalogue.json")
        models = model_catalog.by_id(read)
        self.assertEqual(read["version"], self.future["version"])
        self.assertIn("next-year:9b", models)
        self.assertFalse(self.left_out & set(models))
        first = models[self.future["modeles"][0]["id"]]
        self.assertNotIn("audio", first["capacites"])
        self.assertNotIn("voix", first["notes"])
        self.assertLessEqual(len(first["phrase"]), 140)
        self.assertEqual(len(models), len(model_catalog.by_id(model_catalog.load())) - 2 + 1)

    def test_a_catalogue_without_one_usable_model_is_refused(self):
        for model in self.future["modeles"]:
            model.pop("notes")
        answer = (200, {}, json.dumps(self.future).encode())
        self.assertEqual(updates.download_catalogue("https://x/m.json", self.folder, lambda *a: answer), "echec")

    def test_the_shipped_copy_stays_strict(self):
        with self.assertRaises(model_catalog.CatalogError):
            model_catalog.validate(self.future)


class FutureEngines(unittest.TestCase):
    def setUp(self):
        before = dict(engine_catalog.PUBLIC_KEYS)
        self.addCleanup(engine_catalog.PUBLIC_KEYS.update, before)
        self.addCleanup(engine_catalog.PUBLIC_KEYS.clear)
        engine_catalog.PUBLIC_KEYS["test"] = ed25519.public_key(SEED).hex()
        self.cache = Path(tempfile.mkdtemp(prefix="lutin-engines-")) / "c.json"
        self.catalogue = copy.deepcopy(engine_catalog.read_file(engine_catalog.SHIPPED_FILE))
        self.catalogue.update(version=self.catalogue["version"] + 5, notes_de_version="a new field")
        external = next(one for one in self.catalogue["moteurs"] if one.get("type", "externe") == "externe")
        external.update(ports=[1234], plateformes=["windows", "bsd"])
        external["description"] = {**external["description"], "de": "Deutsch"}
        self.known = external["id"]
        self.catalogue["moteurs"] += [
            {"id": "other-protocol", "nom": "Other", "genre": "grpc", "description": {"fr": "Autre."}},
            {"id": "next-engine", "nom": "Next", "genre": "openai", "description": {"fr": "Suivant."}},
        ]

    def read(self, envelope):
        self.cache.write_text(json.dumps(envelope), encoding="utf-8")
        return {one["id"]: one for one in engine_catalog.load(self.cache)["moteurs"]}

    def test_the_new_engines_arrive_and_the_unknown_is_left_out(self):
        found = self.read(engine_catalog.sign(self.catalogue, SEED, "test"))
        self.assertIn("next-engine", found)
        self.assertNotIn("other-protocol", found)
        self.assertEqual(found[self.known]["plateformes"], ["windows"])
        self.assertNotIn("ports", found[self.known])
        self.assertNotIn("de", found[self.known]["description"])

    def test_the_signature_covers_what_is_left_out_too(self):
        envelope = engine_catalog.sign(self.catalogue, SEED, "test")
        envelope["catalogue"]["moteurs"][-2]["nom"] = "Changed"
        self.assertNotIn("next-engine", self.read(envelope))


CARD = """<li class="x"> <a href="/library/{name}" > <h2 title="{name}"><span>{name}</span></h2>
<span title="Updated December 19, 2026">1w</span> <span >tools</span> {sizes} <p >A model.</p> </a> </li>"""
TAG = """<a href="/library/{name}:{tag}" class="md:hidden flex"> {name}:{tag} <span>{weight}</span> </a>"""


class Library(unittest.TestCase):
    """ollama.com changes its pages without warning; these are the ones of December 2026."""

    def setUp(self):
        for cache in (model_discovery.CACHE, model_variants.CACHE):
            cache.clear()
            self.addCleanup(cache.clear)
        self.asked = []

    def site(self, pages, tags=None):
        def http(address, headers=None):
            self.asked.append((address, dict(headers or {})))
            if address.endswith("/tags"):
                return 200, {}, (tags or {}).get(address.split("/")[-2], "").encode()
            number = int(address.rpartition("page=")[2].split("&")[0])
            return 200, {}, pages[min(number, len(pages)) - 1].encode()

        return http

    def test_a_model_without_sizes_in_the_list_is_completed_from_its_own_page(self):
        tags = "".join(
            TAG.format(name="big-5", tag=tag, weight=weight)
            for tag, weight in (
                ("latest", "53GB - 54GB"),
                ("95b-a7b", "53GB - 54GB"),
                ("95b-a7b-q4_K_M", "53GB"),
                ("270m", "300MB"),
            )
        )
        page = CARD.format(name="big-5", sizes="") + CARD.format(name="small", sizes="<span>4b</span>")
        page += CARD.format(name="one-tag", sizes="")
        http = self.site([page], {"big-5": tags, "one-tag": TAG.format(name="one-tag", tag="latest", weight="96GB")})
        found = {one["nom"]: one for one in model_discovery.search(http=http)["modeles"]}
        self.assertEqual(found["big-5"]["tailles"], ["270m", "95b-a7b"])
        self.assertEqual(found["one-tag"]["go"], {"latest": 96.0})
        self.assertEqual(found["small"]["tailles"], ["4b"])
        judged = {
            one["nom"]: one
            for one in model_discovery.evaluate_sizes(list(found.values()), lambda gb: {"niveau": "bien", "texte": ""})
        }
        self.assertEqual(judged["big-5"]["evaluations"]["95b-a7b"]["go"], 53.0, "the real weight, not an estimate")
        self.assertEqual(len([one for one in self.asked if one[0].endswith("/tags")]), 2, "small says its sizes")

    def test_the_next_page_is_asked_the_way_the_site_gives_it(self):
        first = CARD.format(name="a", sizes="<span>4b</span>") + '<li hx-get="/search?page=2"></li>'
        second = CARD.format(name="b", sizes="<span>4b</span>")
        http = self.site([first, second])
        self.assertTrue(model_discovery.search(http=http)["suite"])
        found = model_discovery.search(page=2, http=http)
        self.assertEqual(([one["nom"] for one in found["modeles"]], found["suite"]), (["b"], False))
        self.assertEqual(self.asked[-1][1], {"HX-Request": "true"})

    def test_a_site_that_repeats_its_first_page_ends_the_list(self):
        page = CARD.format(name="a", sizes="<span>4b</span>") + '<div data-has-more="true"></div>'
        http = self.site([page])
        model_discovery.search(http=http)
        self.assertEqual(model_discovery.search(page=2, http=http), {"modeles": [], "suite": False})

    def test_words_are_searched_by_relevance(self):
        model_discovery.search("qwen", "newest", http=self.site([CARD.format(name="qwen4", sizes="<span>4b</span>")]))
        self.assertIn("o=popular", self.asked[0][0])


class Server:
    """A file server: `script` says, for each request, how many bytes it gives before it closes (None: all of them)."""

    def __init__(self, content, script, etags=("one",)):
        self.content, self.script, self.etags, self.ranges = content, list(script), list(etags), []

    def __call__(self, request, timeout=0):
        start = int((request.get_header("Range") or "bytes=0-")[6:-1])
        self.ranges.append(start)
        if start >= len(self.content):
            raise urllib.error.HTTPError(
                request.full_url, 416, "range", {"Content-Range": f"bytes */{len(self.content)}"}, io.BytesIO()
            )
        given = self.script.pop(0) if self.script else None
        etag = self.etags.pop(0) if len(self.etags) > 1 else self.etags[0]
        body = self.content[start:]
        answer = io.BytesIO(body if given is None else body[:given])
        answer.status = 206 if start else 200
        answer.headers = {"Content-Length": str(len(body)), "ETag": etag}
        return answer


class BigDownload(unittest.TestCase):
    CONTENT = bytes(range(256)) * 40

    def setUp(self):
        self.target = Path(tempfile.mkdtemp(prefix="lutin-big-")) / "model.gguf"
        self.waits = []

    def take(self, server):
        ollama_client.download_file(
            "https://x/model.gguf", self.target, opener=server, taille_min=1, sleeper=self.waits.append
        )
        self.assertEqual(self.target.read_bytes(), self.CONTENT)
        self.assertEqual([one.name for one in self.target.parent.iterdir()], ["model.gguf"], "nothing is left beside")

    def test_as_many_cuts_as_it_takes_while_it_goes_forward(self):
        server = Server(self.CONTENT, [1000] * 9)
        self.take(server)
        self.assertEqual(server.ranges, [1000 * n for n in range(10)])
        self.assertEqual(set(self.waits), {3}, "each piece received gives the patience back")

    def test_a_network_that_gives_nothing_more_is_said(self):
        server = Server(self.CONTENT, [1000, 0, 0, 0, 0])
        with self.assertRaisesRegex(ollama_client.OllamaError, "interrompu"):
            self.take(server)
        self.assertEqual(self.waits, [3, 8])
        self.take(Server(self.CONTENT, []))

    def test_stopped_just_before_the_end(self):
        self.target.with_name("model.gguf.part").write_bytes(self.CONTENT)
        self.take(Server(self.CONTENT, []))

    def test_a_part_longer_than_the_file_is_taken_again(self):
        self.target.with_name("model.gguf.part").write_bytes(self.CONTENT + b"more")
        self.take(Server(self.CONTENT, []))

    def test_a_file_replaced_on_the_server_is_never_mixed_with_the_old_one(self):
        self.target.with_name("model.gguf.part").write_bytes(b"old" * 500)
        self.target.with_name("model.gguf.etag").write_text("before", encoding="utf-8")
        server = Server(self.CONTENT, [])
        self.take(server)
        self.assertEqual(server.ranges, [1500, 0])

    def test_nothing_starts_without_the_room(self):
        with (
            mock.patch.object(disk_room, "free", lambda folder: disk_room.KEPT + 5000),
            self.assertRaisesRegex(ollama_client.OllamaError, "pas assez de place"),
        ):
            self.take(Server(self.CONTENT, []))
        self.assertEqual(self.waits, [], "waiting changes nothing to a full disk")

    def test_a_disk_that_fills_up_on_the_way_is_named(self):
        def full(request, timeout=0):
            raise OSError(28, "No space left on device")

        with self.assertRaisesRegex(ollama_client.OllamaError, "est plein"):
            self.take(full)
        self.assertEqual(self.waits, [])

    def test_a_model_in_several_files_is_measured_whole(self):
        before = dict(engines.CONTEXT)
        self.addCleanup(engines.CONTEXT.update, before)
        folder = self.target.parent
        engines.CONTEXT.update(donnees=lambda: folder, en_docker=lambda: False, hors_ligne=lambda: False)
        engine = ml.LlamaCppEngine()
        names = [f"Big-Q4_K_M-0000{n}-of-00002.gguf" for n in (1, 2)]
        listing = [{"type": "file", "path": name, "size": 60_000_000_000} for name in names]
        with (
            mock.patch.object(disk_room, "free", lambda folder: 100_000_000_000),
            self.assertRaisesRegex(ml.EngineError, r"120[.,]0 Go"),
        ):
            engine.download_model(
                "a/Big-GGUF", names[0], lambda *a: None, download=self.fail, http_json=lambda url: listing
            )


class NewerOllama(unittest.TestCase):
    def test_the_refusals_of_ollama_are_recognised(self):
        for said in (
            "pull model manifest: 412: The model you are attempting to pull requires a newer version of Ollama.",
            "error loading model: this model may be incompatible with your version of Ollama.",
            "unknown model architecture: 'next-moe'",
        ):
            self.assertTrue(ollama_client.needs_newer(said), said)
        self.assertFalse(ollama_client.needs_newer("pull model manifest: file does not exist"))
        self.assertIn("Mets Ollama à jour", ollama_client.newer_needed("next:9b"))


class NewerPython(unittest.TestCase):
    def wheel(self, requires):
        path = Path(tempfile.mkdtemp(prefix="lutin-wheel-")) / "lutin-9.0.0-py3-none-any.whl"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("lutin-9.0.0.dist-info/METADATA", f"Name: lutin\nRequires-Python: {requires}\n\nText")
        return path

    def test_a_version_that_needs_a_later_python_is_said_before_pip(self):
        self.assertEqual(locked_requirements.python_too_old(self.wheel(">=3.14"), (3, 12)), "3.14")
        self.assertEqual(locked_requirements.python_too_old(self.wheel(">=3.12"), (3, 12)), "")
        self.assertEqual(locked_requirements.python_too_old("https://x/lutin.whl"), "")


if __name__ == "__main__":
    unittest.main()
