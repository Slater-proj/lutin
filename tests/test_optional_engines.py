"""Strata, Basalt and Basalt-Ada (`lutin.optional_engines`, 3.0 E.7, ADR 0060): which card each one takes, the folder of
Basalt, its server started and stopped with a fake `basalt` program, a GGUF converted into a separate file with a fake
converter. Hermetic: no real engine, no graphics card read, a port of its own."""

import json
import os
import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import test_engine as T

from lutin import core as _m
from lutin import local_ports, model_fit
from lutin import optional_engines as O

# `basalt serve --config FILE`: loads for a moment, then answers like the real one (its docs/running.md, docs/api.md).
SERVER = """
import http.server, json, pathlib, sys, time
if sys.argv[1:3] != ["serve", "--config"]:
    sys.exit("unknown command")
given = json.loads(pathlib.Path(sys.argv[3]).read_text("utf-8"))
pathlib.Path(__file__).with_name("seen.json").write_text(json.dumps(given), "utf-8")
if "broken" in given["models"][0]["alias"]:
    sys.exit("error: not a pack")
born = time.monotonic()
class Answer(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        ready = time.monotonic() - born > 0.4
        said = {"loaded": ready, "load": {"percent": 100 if ready else 42}}
        if self.path == "/v1/models":
            said = {"data": [{"id": given["models"][0]["alias"]}]}
        body = json.dumps(said).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def log_message(self, *_):
        pass
http.server.HTTPServer((given["server"]["host"], given["server"]["port"]), Answer).serve_forever()
"""

CONVERTER = """
import pathlib, sys, time
argv = sys.argv[1:]
source, out = pathlib.Path(argv[argv.index("--gguf") + 1]), pathlib.Path(argv[argv.index("--out") + 1])
pathlib.Path(__file__).with_name("argv.txt").write_text(chr(10).join(argv), "utf-8")
out.write_bytes(b"BASALTMF")
print("section 1 of 2", flush=True)
if "slow" in source.name:
    time.sleep(60)
if "bad" in source.name:
    sys.exit("unsupported architecture")
out.write_bytes(b"BASALTMF" + source.read_bytes())
"""


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class WhatFits(unittest.TestCase):
    def test_the_name_of_a_card_gives_its_generation(self):
        for name, expected in {
            "NVIDIA GeForce RTX 5070 Ti": 12.0,
            "NVIDIA RTX PRO 6000 Blackwell Workstation Edition": 12.0,
            "NVIDIA GeForce RTX 4080 SUPER": 8.9,
            "NVIDIA RTX 5000 Ada Generation": 8.9,
            "Quadro RTX 5000": 7.5,
            "NVIDIA RTX A5000": 8.6,
            "NVIDIA GeForce RTX 2060": 7.5,
            "NVIDIA GeForce GTX 1080": 6.1,
            "Something else": None,
        }.items():
            with self.subTest(name):
                self.assertEqual(O.level(name), expected)

    def test_each_engine_is_offered_only_where_its_card_is(self):
        def can(card, ident, system="windows", maker="nvidia", **more):
            return O.verdict(ident, [(card, maker)], system, **more)[0]

        cards = {
            "RTX 50": "NVIDIA GeForce RTX 5080",
            "RTX 40": "NVIDIA GeForce RTX 4070",
            "RTX 30": "NVIDIA GeForce RTX 3060",
        }
        seen = {short: [can(name, ident) for ident in O.KNOWN] for short, name in cards.items()}
        self.assertEqual(
            seen, {"RTX 50": [True, True, False], "RTX 40": [True, False, True], "RTX 30": [True, False, False]}
        )
        self.assertFalse(can(cards["RTX 50"], "basalt", system="macos"))
        self.assertFalse(can(cards["RTX 50"], "basalt", docker=True))
        self.assertTrue(can("Radeon RX 9070", "strata", maker="amd"))
        self.assertFalse(can("Radeon RX 9070", "basalt", maker="amd"))
        self.assertFalse(O.verdict("strata", [], "linux")[0])

    def test_an_unknown_card_is_not_refused_and_a_reason_names_the_card(self):
        possible, why = O.verdict("basalt", [("NVIDIA Next 1", "nvidia")], "linux")
        self.assertTrue(possible)
        self.assertIn("NVIDIA Next 1", why)
        self.assertIn("RTX 3060", O.verdict("basalt", [("GeForce RTX 3060", "nvidia")], "linux")[1])
        self.assertIn("essai", O.verdict("strata", [("GeForce GTX 1080", "nvidia")], "linux")[1])


class Basalt(unittest.TestCase):
    def setUp(self):
        self.data = Path(tempfile.mkdtemp(prefix="lutin-optional-"))
        self.folder = self.data / "basalt-v1"
        for name in ("bin", "models", "tools/convert", ".venv/Scripts" if os.name == "nt" else ".venv/bin"):
            (self.folder / name).mkdir(parents=True)
        (self.folder / "bin" / "server.py").write_text(SERVER, encoding="utf-8")
        self.script(self.folder / "bin" / ("basalt.cmd" if os.name == "nt" else "basalt"), "server.py")
        (self.folder / "tools" / "convert" / "convert.py").write_text(CONVERTER, encoding="utf-8")
        (self.folder / "models" / "small.basalt").write_bytes(b"x" * 100)
        self.gguf = self.data / "models" / "big.gguf"
        self.gguf.parent.mkdir()
        self.gguf.write_bytes(b"G" * 1000)
        self.freed = []
        port = free_port()
        for patch in (
            mock.patch.object(_m, "DATA", self.data),
            mock.patch.object(O, "PORT", port),
            mock.patch.object(O, "ADDRESS", f"http://127.0.0.1:{port}"),
            mock.patch.object(O.health, "__defaults__", (f"http://127.0.0.1:{port}",)),
            mock.patch.object(_m, "free_vram", lambda **more: self.freed.append(more)),
            mock.patch.object(O, "_python", lambda folder: Path(sys.executable)),
            mock.patch.object(local_ports, "REMEMBER_S", 0),
            mock.patch.object(O, "KEEP_FREE", 0),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(O.stop)
        self.addCleanup(O.ENDED.update, engine="", text="")

    def script(self, path, name):
        if os.name == "nt":
            path.write_text(f'@"{sys.executable}" -B "%~dp0{name}" %*\r\n', encoding="utf-8")
        else:
            path.write_text(f'#!/bin/sh\nexec "{sys.executable}" -B "{path.parent}/{name}" "$@"\n', encoding="utf-8")
            path.chmod(0o755)

    def until(self, done, what, seconds=60):  # ending a program can take Windows 15 s on a busy machine
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if done():
                return
            time.sleep(0.05)
        self.fail("never: " + what)

    def test_the_folder_is_kept_only_when_the_engine_is_in_it(self):
        with self.assertRaisesRegex(O.OptionalError, "basalt"):
            O.set_folder("basalt", str(self.data))
        with self.assertRaises(O.OptionalError):
            O.set_folder("basalt", "bin")
        with self.assertRaises(O.OptionalError):
            O.set_folder("strata", str(self.folder))
        O.set_folder("basalt", str(self.folder))
        self.assertEqual((O.folder_of("basalt"), O.folder_of("basalt-ada")), (self.folder, None))
        O.set_folder("basalt", "")
        self.assertIsNone(O.folder_of("basalt"))
        self.assertTrue(self.folder.is_dir(), "forgetting a folder removes nothing")

    def test_a_pack_in_parts_is_one_model_opened_by_its_first_part(self):
        for part, size in (("01", 10), ("02", 20)):
            (self.folder / "models" / f"huge-{part}.basalt").write_bytes(b"x" * size)
        (self.folder / "models" / "lost-02.basalt").write_bytes(b"x")
        seen = {one["name"]: one for one in O.packs(self.folder)}
        self.assertEqual(sorted(seen), ["huge", "small"], "a pack without its first part cannot run")
        self.assertEqual((seen["huge"]["bytes"], Path(seen["huge"]["path"]).name), (30, "huge-01.basalt"))

    def test_the_server_is_started_on_this_machine_only_followed_and_stopped(self):
        with self.assertRaises(O.OptionalError):
            O.start("basalt", "small")  # its folder is not known
        O.set_folder("basalt", str(self.folder))
        with self.assertRaises(O.OptionalError):
            O.start("basalt", "absent")
        O.start("basalt", "small", 4096)
        self.assertEqual(self.freed, [{"tout": True}], "the card is freed first")
        given = json.loads((self.folder / "bin" / "seen.json").read_text("utf-8"))
        self.assertEqual(given["server"], {"host": "127.0.0.1", "port": O.PORT})
        self.assertEqual(given["models"][0]["max-context"], O.WINDOW_LEAST, "never a window too small to work with")
        self.assertEqual(O.running_here(), "basalt")
        self.until(lambda: (O.health() or {}).get("loaded"), "loaded")
        with self.assertRaisesRegex(O.OptionalError, str(O.PORT)):
            O.start("basalt", "small")
        self.assertEqual(O.stop(), "Basalt")
        self.assertEqual((O.running_here(), O.stop()), ("", ""))
        self.until(lambda: O.health() is None, "the server is gone")

    def test_a_server_that_stops_at_once_says_why(self):
        (self.folder / "models" / "broken.basalt").write_bytes(b"x")
        O.set_folder("basalt", str(self.folder))
        with self.assertRaisesRegex(O.OptionalError, "not a pack"):
            O.start("basalt", "broken")
        self.assertEqual(O.running_here(), "")

    def test_a_server_that_ends_later_says_why_on_the_page(self):
        O.set_folder("basalt", str(self.folder))
        O.start("basalt", "small")
        shown = lambda: next(one for one in O.view()["engines"] if one["id"] == "basalt")  # noqa: E731
        self.assertEqual((shown()["started"], shown()["ended"]), (True, ""))
        from lutin.tools import kill_tree

        kill_tree(O.RUNNING["process"].pid)
        O.RUNNING["process"].wait(10)
        (O._home() / "basalt.log").write_text("CUDA out of memory", encoding="utf-8")
        self.assertIn("CUDA out of memory", shown()["ended"])
        self.assertFalse(shown()["started"])
        self.until(lambda: O.health() is None, "the server is gone")
        O.start("basalt", "small")
        self.assertEqual(shown()["ended"], "", "started again: what was said is over")

    def test_starting_it_never_cuts_an_answer(self):
        O.set_folder("basalt", str(self.folder))
        with mock.patch.dict(_m.ACTIVE_TURNS, {"c": object()}):
            T.appel("POST", "/optional-engines/basalt/start", {"pack": "small"}, attendu=409)
        self.assertEqual((self.freed, O.running_here()), ([], ""))

    def test_a_program_that_cannot_run_is_said(self):
        O.set_folder("basalt", str(self.folder))
        with (
            mock.patch.object(O.subprocess, "Popen", side_effect=PermissionError("denied")),
            self.assertRaisesRegex(O.OptionalError, "denied"),
        ):
            O.start("basalt", "small")

    def test_only_the_images_of_this_model_are_given(self):
        source = {"source": str(self.gguf)}
        self.assertEqual(O._images(source), ["--no-vision"])
        alone = self.gguf.with_name("mmproj-F16.gguf")
        alone.write_bytes(b"i")
        self.assertEqual(O._images(source), ["--mmproj", str(alone)], "the only model of the folder")
        self.gguf.with_name("other.gguf").write_bytes(b"G")
        self.assertEqual(O._images(source), ["--no-vision"], "it may belong to the other one")
        own = self.gguf.with_name("mmproj-big.gguf")
        own.write_bytes(b"i")
        self.assertEqual(O._images(source), ["--mmproj", str(own)])

    def test_a_file_that_is_held_does_not_block_the_next_conversion(self):
        O.set_folder("basalt", str(self.folder))
        real, held = Path.unlink, [True]

        def unlink(path, missing_ok=False):
            if held[0] and path.name.endswith(".partiel"):
                raise PermissionError("held")
            return real(path, missing_ok=missing_ok)

        source = self.gguf.with_name("bad.gguf")
        source.write_bytes(b"G")
        with mock.patch.object(Path, "unlink", unlink), mock.patch.object(O.time, "sleep", lambda _s: None):
            O.convert("basalt", str(source))
            end = time.monotonic() + 20
            while O.TASK["running"] and time.monotonic() < end:
                pass
            self.assertFalse(O.TASK["running"])
            self.assertIn("bad.basalt.partiel", O.TASK["error"])
            held[0] = False
            O.view()
        self.assertEqual(list((self.folder / "models").glob("*.partiel")), [], "removed as soon as it can be")

    def test_closing_lutin_ends_the_conversion_and_removes_what_it_wrote(self):
        O.set_folder("basalt", str(self.folder))
        source = self.gguf.with_name("slow.gguf")
        source.write_bytes(b"G")
        O.convert("basalt", str(source))
        self.until(lambda: O.TASK["text"], "begun")
        O.close()
        self.assertFalse(O.TASK["running"])
        self.assertEqual(list((self.folder / "models").glob("*.partiel")), [])

    def test_a_conversion_writes_beside_and_never_touches_the_gguf(self):
        O.set_folder("basalt", str(self.folder))
        asked = O.plan("basalt", str(self.gguf))
        self.assertEqual((asked["bytes"], asked["fits"], asked["exists"]), (1100, True, False))
        O.convert("basalt", str(self.gguf))
        self.until(lambda: not O.TASK["running"], "converted")
        self.assertEqual(O.TASK["error"], "")
        self.assertEqual((self.folder / "models" / "big.basalt").read_bytes(), b"BASALTMF" + b"G" * 1000)
        self.assertEqual(self.gguf.read_bytes(), b"G" * 1000)
        self.assertIn("--no-vision", (self.folder / "tools" / "convert" / "argv.txt").read_text("utf-8"))
        with self.assertRaisesRegex(O.OptionalError, "big.basalt"):
            O.convert("basalt", str(self.gguf))

    def test_a_conversion_that_fails_or_is_stopped_leaves_nothing(self):
        O.set_folder("basalt", str(self.folder))
        for name, act, said in (("bad", lambda: None, "unsupported"), ("slow", O.cancel, "rien n'a été gardé")):
            with self.subTest(name):
                source = self.gguf.with_name(name + ".gguf")
                source.write_bytes(b"G")
                O.convert("basalt", str(source))
                self.until(lambda: O.TASK["text"] or not O.TASK["running"], "begun")
                act()
                self.until(lambda: not O.TASK["running"], "ended")
                self.assertIn(said, O.TASK["error"])
                self.assertEqual([one["name"] for one in O.packs(self.folder)], ["small"])
                self.assertEqual(list((self.folder / "models").glob("*.partiel")), [])

    def test_a_conversion_without_room_does_not_start(self):
        O.set_folder("basalt", str(self.folder))
        with mock.patch.object(O, "KEEP_FREE", 10**18), self.assertRaisesRegex(O.OptionalError, "place"):
            O.convert("basalt", str(self.gguf))
        for wrong in ("", "big.gguf", str(self.folder / "models" / "small.basalt")):
            with self.subTest(wrong), self.assertRaises(O.OptionalError):
                O.plan("basalt", wrong)

    def test_the_page_reads_it_all_and_the_api_says_what_is_wrong(self):
        card = SimpleNamespace(nom="NVIDIA GeForce RTX 5080", fabricant="nvidia")
        with mock.patch.object(model_fit, "ready_profile", lambda: SimpleNamespace(gpus=[card])):
            seen = T.appel("PATCH", "/optional-engines/basalt", {"folder": str(self.folder)})
        shown = {one["id"]: one for one in seen["engines"]}
        self.assertEqual([one["possible"] for one in shown.values()][1:], [True, False])
        self.assertEqual([one["name"] for one in shown["basalt"]["packs"]], ["small"])
        self.assertTrue(shown["basalt"]["converts"])
        self.assertIsNone(seen["server"])
        T.appel("PATCH", "/optional-engines/other", {"folder": ""}, attendu=404)
        T.appel("POST", "/optional-engines/basalt/start", {"model": "small"}, attendu=400)
        T.appel("POST", "/optional-engines/basalt/start", {"pack": "absent"}, attendu=409)
        started = T.appel("POST", "/optional-engines/basalt/start", {"pack": "small"})
        self.assertTrue(started["server"]["basalt"])
        self.assertTrue(next(one for one in started["engines"] if one["id"] == "basalt")["started"])
        plan = T.appel("POST", "/optional-engines/basalt/conversion/plan", {"gguf": str(self.gguf)})
        self.assertTrue(plan["fits"])
        stopped = T.appel("POST", "/optional-engines/basalt/stop", {})
        self.assertFalse(any(one["started"] for one in stopped["engines"]))


if __name__ == "__main__":
    unittest.main()
