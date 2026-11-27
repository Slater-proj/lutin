"""Machines (D7): pairing with a code, node token with a limited scope, four states, routing to the node, silent local fallback,
nothing sent to an unauthorised machine."""

import http.client
import json
import os
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from typing import ClassVar

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-machines-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
for d in ("projet", "donnees", "memoire"):
    (_TEMP / d).mkdir(exist_ok=True)

from lutin import core as A  # noqa: E402
from lutin import machines, engines  # noqa: E402
from lutin import security as S  # noqa: E402
import quiet_node  # noqa: E402  (what a node reads of this computer, replaced)


class FakeNode:
    """The engine of the machine that lends its own: counts the requests it receives."""

    id, nom = "ollama", "Ollama"

    def __init__(self):
        self.demandes = []
        self.actif = True

    def modeles(self):
        return {"actif": self.actif, "installes": ["m1", "m2", "qwen3:8b"]}

    def chat(self, corps, delai=60):
        self.demandes.append(corps)
        return {"message": {"role": "assistant", "content": "réponse du nœud"}, "done": True}

    def chat_flux(self, corps, delai=900):
        self.demandes.append(corps)
        stream = mock.MagicMock()
        stream.__enter__.return_value = iter(
            [{"message": {"content": "bon"}}, {"message": {"content": "jour"}}, {"done": True, "eval_count": 2}]
        )
        stream.__exit__.return_value = False
        return stream


class FakeLocal:
    id, nom = "ollama", "Ollama"

    def __init__(self):
        self.demandes = []

    def chat(self, corps, delai=60):
        self.demandes.append(corps)
        return {"message": {"role": "assistant", "content": "réponse locale"}, "done": True}

    def chat_flux(self, corps, delai=900):
        self.demandes.append(corps)
        stream = mock.MagicMock()
        stream.__enter__.return_value = iter([{"message": {"content": "local"}}, {"done": True}])
        stream.__exit__.return_value = False
        return stream

    def modeles(self):
        return {"actif": True, "installes": ["m1"]}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lutin-machines-t-"))
        quiet_node.quiet(self)
        machines.state.FOLDER = self.tmp
        machines.CODES.clear()
        machines.PROBES.clear()
        machines.LAST_STATE.clear()
        A.PIN_LIMITER.evenements.clear()
        machines.REGISTRY.update(t=0.0)
        self.node_engine = FakeNode()
        self.before = (A.SECURITY, A.DEVICES)
        A.SECURITY = S.Security()
        import lutin.server as server_module

        self.engine_patch = mock.patch.object(server_module.engines, "by_id", lambda ident: self.node_engine)
        self.settings_patch = mock.patch.object(server_module._m, "settings", lambda: dict(A.DEFAULT_SETTINGS))
        self.engine_patch.start()
        self.settings_patch.start()
        self.server = ThreadingHTTPServer(
            ("127.0.0.1", 0), A.Handler if hasattr(A, "Handler") else server_module.Handler
        )
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.port = self.server.server_address[1]
        self.address = "http://127.0.0.1:%d" % self.port
        self.addCleanup(self.finish)

    def finish(self):
        try:
            self.server.shutdown()
        except Exception:  # noqa: BLE001
            pass
        self.engine_patch.stop()
        self.settings_patch.stop()
        A.SECURITY, A.DEVICES = self.before
        machines.state.FOLDER = None

    def pair(self):
        machines.node_enable(True)
        code = machines.node_new_code()["code"]
        return machines.add(self.address, code, "Poste")

    def http(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request(
            method,
            path,
            body=json.dumps(body).encode() if body is not None else None,
            headers=dict({"Host": "127.0.0.1:%d" % self.port, "Content-Type": "application/json"}, **(headers or {})),
        )
        r = conn.getresponse()
        return r.status, r.read().decode("utf-8")


class Pairing(Base):
    def test_the_node_is_off_by_default_and_refuses_the_local_level(self):
        self.assertFalse(machines.node_active())
        with self.assertRaises(ValueError):
            machines.node_enable(True, niveau_local=True)
        self.assertFalse(machines.node_active())

    def test_a_code_is_for_single_use_and_expires(self):
        machines.node_enable(True)
        code = machines.node_new_code()["code"]
        machines.node_exchange(code, "Petit PC")
        with self.assertRaises(ValueError):
            machines.node_exchange(code, "Petit PC")
        other = machines.node_new_code()["code"]
        later = time.time() + machines.CODE_TTL_S + 5
        with mock.patch.object(machines.time, "time", lambda: later), self.assertRaises(ValueError):
            machines.node_exchange(other, "Petit PC")

    def test_a_switched_off_node_accepts_nobody(self):
        code = machines.node_new_code()["code"]
        with self.assertRaises(ValueError):
            machines.node_exchange(code, "Petit PC")

    def test_pairing_over_the_network_does_not_keep_the_token_in_the_view(self):
        m = self.pair()
        self.assertEqual(m["nom"], "Poste")
        self.assertNotIn("jeton", m)
        self.assertTrue(machines.read()[0]["jeton"], "le jeton est gardé, jamais montré")
        self.assertEqual(machines.read()[0]["id"], machines.node()["id"])

    def test_a_wrong_code_is_refused(self):
        machines.node_enable(True)
        with self.assertRaises(ValueError) as e:
            machines.add(self.address, "0000-0000", "X")
        self.assertIn("refusé", str(e.exception))
        self.assertEqual(machines.read(), [])

    def test_the_token_is_kept_hashed_on_the_node(self):
        m = self.pair()
        token = machines.read()[0]["jeton"]
        raw = (self.tmp / "noeud.json").read_text(encoding="utf-8")
        self.assertNotIn(token, raw)
        self.assertEqual(machines.node_token_valid(token), "Poste" if False else machines.node()["jetons"][0]["nom"])
        self.assertIsNotNone(m)

    def test_addresses(self):
        self.assertEqual(machines.normalize_address("192.168.1.20"), "http://192.168.1.20:8777")
        self.assertEqual(machines.normalize_address("https://poste:9000/x"), "https://poste:9000")
        for bad in ("", "ftp://a", "http://user:mdp@a", "http://"):
            with self.assertRaises(ValueError):
                machines.normalize_address(bad)


class Scope(Base):
    def test_the_node_token_opens_only_the_node(self):
        self.pair()
        token = machines.read()[0]["jeton"]
        status, _ = self.http("GET", "/api/noeud/etat", headers={"X-Noeud": token})
        self.assertEqual(status, 200)
        for path in ("/api/etat", "/api/machines", "/api/memoire", "/api/ressources"):
            status, _ = self.http("GET", path, headers={"X-Noeud": token})
            self.assertIn(status, (401, 403), path)

    def test_without_token_or_with_a_fake_token_nothing_passes(self):
        self.pair()
        self.assertEqual(self.http("GET", "/api/noeud/etat")[0], 401)
        self.assertEqual(self.http("GET", "/api/noeud/etat", headers={"X-Noeud": "faux"})[0], 401)
        self.assertEqual(self.http("POST", "/api/noeud/chat", {"corps": {"model": "m1", "messages": []}})[0], 401)
        self.assertEqual(self.node_engine.demandes, [])

    def test_revoking_cuts_the_access(self):
        self.pair()
        token = machines.read()[0]["jeton"]
        name = machines.node()["jetons"][0]["nom"]
        machines.node_revoke(name)
        self.assertEqual(self.http("GET", "/api/noeud/etat", headers={"X-Noeud": token})[0], 401)

    def test_the_body_is_reduced_to_what_the_node_transmits(self):
        r = machines.allowed_body(
            {"model": "m", "messages": [], "options": {"num_ctx": 4096}, "evil": "rm -rf", "images": ["x"]}
        )
        self.assertEqual(sorted(r), ["messages", "model", "options"])
        with self.assertRaises(ValueError):
            machines.allowed_body({"model": 3, "messages": []})


class States(Base):
    def test_operational(self):
        m = self.pair()
        r = machines.probe(machines.find(m["id"]), "m1", force=True)
        self.assertEqual(r["etat"], "operationnel")

    def test_reachable_if_the_model_is_missing(self):
        m = self.pair()
        r = machines.probe(machines.find(m["id"]), "inconnu", force=True)
        self.assertEqual(r["etat"], "joignable")
        self.assertIn("inconnu", r["detail"])

    def test_the_local_model_is_looked_up_only_on_the_chosen_machine(self):
        m = self.pair()
        state_of = lambda **kw: machines.states("inconnu", **kw)[0]["etat"]  # noqa: E731
        machines.PROBES.clear()
        self.assertEqual(state_of(), "operationnel")
        machines.PROBES.clear()
        self.assertEqual(state_of(choisie=m["id"]), "joignable")

    def test_the_machines_tab_follows_the_setting_or_the_paired_machines(self):
        self.assertFalse(machines.cluster_active(None))  # nothing paired, nothing lent: hidden
        self.assertTrue(machines.cluster_active(True))
        self.pair()
        self.assertTrue(machines.cluster_active(None))  # a paired machine: visible on its own
        self.assertFalse(machines.cluster_active(False))  # the explicit setting wins

    def test_a_machine_that_no_longer_answers_disappears_from_the_lists(self):
        m = self.pair()
        machines.REMOTES.update(
            t=machines.time.monotonic(), v=[{"id": m["id"], "nom": "x", "etat": "operationnel", "modeles": ["m1"]}]
        )
        machines.CONVERSATIONS.update(
            t=machines.time.monotonic(),
            v=[{"machine": m["id"], "machine_nom": "x", "id": "a" * 8, "titre": "T", "maj": "", "messages": 1}],
        )
        machines.LAST_STATE[m["id"]] = "operationnel"
        machines.PROBES[m["id"]] = (machines.time.monotonic(), {}, "")
        self.assertEqual(len(machines.remote_models()), 1)
        self.node_engine.actif = False
        machines.report_failure(machines.find(m["id"]))
        self.assertEqual(machines.remote_models(), [])
        self.assertEqual(machines.remote_conversations(), [])

    def test_a_switched_off_machine_with_nobody_to_probe_it_disappears_anyway(self):
        m = self.pair()
        machines.REMOTES.update(
            t=machines.time.monotonic(), v=[{"id": m["id"], "nom": "x", "etat": "operationnel", "modeles": ["m1"]}]
        )
        machines.CONVERSATIONS.update(
            t=machines.time.monotonic(),
            v=[{"machine": m["id"], "machine_nom": "x", "id": "a" * 8, "titre": "T", "maj": "", "messages": 1}],
        )
        machines.LAST_STATE[m["id"]] = "operationnel"
        machines.PROBES[m["id"]] = (
            machines.time.monotonic() - machines.FRESHNESS_S - 1,
            {},
            "",
        )  # last answer too old
        # nobody to probe it: no probe starts in the background during the check
        with mock.patch.object(machines.probing, "watch", lambda attente=False: None):
            self.assertEqual(machines.remote_models(), [])
            self.assertEqual(machines.remote_conversations(), [])
        machines.PROBES[m["id"]] = (machines.time.monotonic(), {}, "")  # it answers again
        self.assertEqual(len(machines.remote_models()), 1)

    def test_the_watch_probes_the_machines_without_the_machines_page(self):
        m = self.pair()
        machines.PROBES.clear()
        machines.watch(attente=True)
        self.assertIn(m["id"], machines.PROBES)
        self.assertEqual(machines.LAST_STATE[m["id"]], "operationnel")
        self.node_engine.actif = False
        machines.PROBES[m["id"]] = (machines.time.monotonic() - machines.FRESHNESS_S, {}, "")
        machines.watch(attente=True)
        self.assertEqual(machines.LAST_STATE[m["id"]], "joignable")

    def test_disabling_the_mode_empties_the_remote_lists(self):
        m = self.pair()
        machines.REMOTES.update(t=1.0, v=[{"id": m["id"], "nom": "x", "etat": "operationnel", "modeles": ["m1"]}])
        machines.CONVERSATIONS.update(t=1.0, v=[{"machine": m["id"]}])
        machines.clear_lists()
        self.assertEqual((machines.REMOTES["v"], machines.CONVERSATIONS["v"]), ([], []))

    def test_the_steps_of_a_machine(self):
        m = self.pair()
        h = machines.find(m["id"])
        machines.PROBES.clear()
        r = machines.probe(h, "", force=True)
        self.assertEqual(r["etape"], "synchro")  # it answers, but its models and conversations are not read yet
        machines._sync_done("modeles", [m["id"]])
        machines._sync_done("conv", [m["id"]])
        self.assertEqual(machines.probe(h, "", force=True)["etape"], "pret")
        self.node_engine.actif = False
        self.assertEqual(machines.probe(h, "", force=True)["etape"], "lutin")  # Lutin answers, the engine is stopped

    def test_the_shutdown_is_followed_then_the_machine_is_off(self):
        m = self.pair()
        h = machines.find(m["id"])
        machines.SHUTDOWN[m["id"]] = machines.time.monotonic()
        machines.SYNC[m["id"]] = {"modeles": True, "conv": True}
        r = machines.probe(h, "", force=True)
        self.assertEqual((r["etape"], 0 < r["dans_s"] <= 30), ("extinction", True))
        self.node_engine.actif = False
        machines.report_failure(h)

    def test_the_node_version_says_if_lutin_is_not_up_to_date(self):
        with mock.patch("lutin.core.VERSION", "0.38.0"):
            self.assertTrue(machines._update_available("0.36.1"))
            self.assertFalse(machines._update_available("0.38.0"))
            self.assertFalse(machines._update_available("0.40.0"))
            self.assertFalse(machines._update_available(""))

    def test_a_refused_connection_proves_the_machine_is_on(self):
        self.assertTrue(machines._host_on(machines.urllib.error.URLError(ConnectionRefusedError())))
        self.assertFalse(machines._host_on(machines.urllib.error.URLError(TimeoutError())))

    def test_reachable_if_the_engine_is_stopped(self):
        m = self.pair()
        self.node_engine.actif = False
        self.assertEqual(machines.probe(machines.find(m["id"]), "m1", force=True)["etat"], "joignable")

    def test_unreachable_when_the_machine_is_off(self):
        m = self.pair()
        self.server.shutdown()
        self.server.server_close()
        self.assertEqual(machines.probe(machines.find(m["id"]), "m1", force=True)["etat"], "injoignable")

    def test_another_machine_at_the_same_address_is_unreachable(self):
        m = self.pair()
        n = machines.node()
        n["id"] = "f" * 32
        machines._write("noeud.json", n)
        r = machines.probe(machines.find(m["id"]), "m1", force=True)
        self.assertEqual(r["etat"], "injoignable")
        self.assertIn("plus la même machine", r["detail"])

    def test_the_log_records_only_the_state_changes(self):
        m = self.pair()
        mm = machines.find(m["id"])
        for _ in range(3):
            machines.probe(mm, "m1", force=True)
        self.node_engine.actif = False
        machines.probe(mm, "m1", force=True)
        lines = [line for line in machines.read_log() if "Poste :" in line]
        self.assertEqual(len(lines), 2, lines)


class Routing(Base):
    BODY: ClassVar = {"model": "m1", "messages": [{"role": "user", "content": "salut"}], "options": {"num_ctx": 4096}}

    def test_the_request_goes_to_the_node_when_it_is_operational(self):
        m = self.pair()
        local = FakeLocal()
        routed = machines.route(local, {"machine": m["id"]})
        reply = routed.chat(dict(self.BODY), 20)
        self.assertEqual(reply["message"]["content"], "réponse du nœud")
        self.assertEqual(local.demandes, [])
        with routed.chat_flux(dict(self.BODY), 20) as stream:
            text = "".join((e.get("message") or {}).get("content", "") for e in stream)
        self.assertEqual(text, "bonjour")
        self.assertEqual(local.demandes, [])

    def test_the_node_stops_the_local_one_answers_without_any_error(self):
        m = self.pair()
        local = FakeLocal()
        routed = machines.route(local, {"machine": m["id"]})
        self.server.shutdown()
        self.server.server_close()
        machines.PROBES.clear()
        with routed.chat_flux(dict(self.BODY), 20) as stream:
            text = "".join((e.get("message") or {}).get("content", "") for e in stream)
        self.assertEqual(text, "local", "le repli local est silencieux")
        self.assertEqual(routed.chat(dict(self.BODY), 20)["message"]["content"], "réponse locale")

    def test_a_model_missing_from_the_node_stays_local(self):
        m = self.pair()
        local = FakeLocal()
        routed = machines.route(local, {"machine": m["id"]})
        routed.chat(dict(self.BODY, model="seulement-ici"), 20)
        self.assertEqual(len(local.demandes), 1)
        self.assertEqual(self.node_engine.demandes, [])

    def test_nothing_is_sent_to_a_machine_that_is_no_longer_the_paired_one(self):
        m = self.pair()
        n = machines.node()
        n["id"] = "e" * 32
        machines._write("noeud.json", n)
        local = FakeLocal()
        routed = machines.route(local, {"machine": m["id"]})
        routed.chat(dict(self.BODY), 20)
        self.assertEqual(self.node_engine.demandes, [], "aucune donnée n'est partie")
        self.assertEqual(len(local.demandes), 1)

    def test_without_a_chosen_machine_or_a_removed_one_the_local_engine_is_the_only_one(self):
        local = FakeLocal()
        self.assertIs(machines.route(local, {}), local)
        self.assertIs(machines.route(local, {"machine": "a" * 32}), local)

    def test_the_rest_of_the_engine_stays_local(self):
        m = self.pair()
        routed = machines.route(FakeLocal(), {"machine": m["id"]})
        self.assertEqual(routed.modeles()["installes"], ["m1"])
        self.assertEqual(routed.id, "ollama")


class Settings(Base):
    def test_a_file_held_for_a_moment_is_neither_read_empty_nor_impossible_to_replace(self):
        """On Windows, a file held for a moment (a read outside the lock during the replacement, an antivirus) cannot be read
        or replaced. _lire then returned the default ({}) to a change that rewrote the file without the rest; _ecrire failed
        (shared temporary name, no retry). Both now wait a moment."""
        machines._write("noeud.json", {"partage": True, "nom": "atelier"})
        real_read, real_replace, refused = Path.read_text, os.replace, []

        def held(path, *a, **k):
            if path.name == "noeud.json" and len(refused) < 2:
                refused.append(path)
                raise PermissionError(13, "Access is denied", str(path))
            return real_read(path, *a, **k)

        with mock.patch.object(Path, "read_text", held):
            self.assertEqual(machines._read("noeud.json", {}), {"partage": True, "nom": "atelier"})
        attempts = []

        def replace(source, target):
            attempts.append(target)
            if len(attempts) < 3:
                raise PermissionError(13, "Access is denied", str(target))
            return real_replace(source, target)

        with mock.patch.object(os, "replace", replace):
            machines._write("noeud.json", {"partage": False, "nom": "atelier"})
        self.assertEqual(machines._read("noeud.json", {}), {"partage": False, "nom": "atelier"})

    def test_choosing_an_unknown_machine_is_refused(self):
        from lutin import storage

        with self.assertRaises(ValueError):
            storage._save_settings({"machine": "a" * 32})

    def test_the_machines_page(self):
        m = self.pair()
        machines.LAST_STATE[m["id"]] = "operationnel"
        status, body = self.http("GET", "/api/v1/machines", None, {"X-Token": A.TOKEN})
        self.assertEqual(status, 200, body)
        view = json.loads(body)
        self.assertIn(
            view["machines"][0]["state"],
            ("unknown", "operational"),
            "its last known state: the list never waits for the network",
        )
        self.assertTrue(json.loads(self.http("GET", "/api/v1/node", None, {"X-Token": A.TOKEN})[1])["lending"])
        self.assertNotIn(machines.read()[0]["jeton"], body, "never the node token")
        self.assertTrue(engines is not None)


class Requests(Base):
    """A paired machine ASKS for a right; nothing is granted until the owner of the host has answered."""

    def prepare(self):
        m = self.pair()
        self.token = machines.find(m["id"])["jeton"]
        self.name = machines.node()["jetons"][0]["nom"]
        return m

    def ask(self, right, token=None):
        return self.http(
            "POST", "/api/noeud/demande", {"droit": right}, {"X-Noeud": self.token if token is None else token}
        )

    def test_a_request_grants_nothing_and_waits_for_the_answer(self):
        self.prepare()
        self.assertEqual(self.ask("piloter")[0], 200)
        v = machines.node_view()
        self.assertFalse(v["piloter"])
        self.assertEqual([d["droit"] for d in v["demandes"]], ["piloter"])

    def test_without_token_or_for_an_unknown_right_it_is_refused(self):
        self.prepare()
        self.assertEqual(self.ask("piloter", token="")[0], 401)
        self.assertEqual(self.ask("piloter", token="x" * 40)[0], 401)
        for right in ("skills", "tout", ""):
            self.assertEqual(self.ask(right)[0], 400, right)
        self.assertEqual(machines.node_view()["demandes"], [])

    def test_asking_again_makes_no_duplicate(self):
        self.prepare()
        for _ in range(3):
            self.ask("maj")
        self.assertEqual(len(machines.node_view()["demandes"]), 1)

    def test_accepting_activates_the_right_refusing_activates_nothing(self):
        self.prepare()
        self.ask("maj")
        self.ask("extinction")
        machines.node_answer_request(self.name, "maj", True)
        machines.node_answer_request(self.name, "extinction", False)
        v = machines.node_view()
        self.assertTrue(v["maj"])
        self.assertFalse(v["extinction"])
        self.assertEqual(v["demandes"], [])
        with self.assertRaises(ValueError):
            machines.node_answer_request(self.name, "maj", True)

    def test_a_right_already_granted_leaves_no_request(self):
        self.prepare()
        machines.node_allow_control(True)
        self.ask("piloter")
        self.assertEqual(machines.node_view()["demandes"], [])

    def test_the_state_shows_only_the_requests_of_the_one_asking(self):
        m = self.prepare()
        self.ask("piloter")
        _, body = self.http("GET", "/api/noeud/etat", None, {"X-Noeud": self.token})
        self.assertEqual(json.loads(body)["demandes"], ["piloter"])
        with machines.LOCK:
            n = machines.node()
            n["demandes"].append({"machine": "Autre", "droit": "extinction", "date": "x"})
            machines._write("noeud.json", n)
        _, body = self.http("GET", "/api/noeud/etat", None, {"X-Noeud": self.token})
        self.assertEqual(json.loads(body)["demandes"], ["piloter"])
        self.assertEqual(machines.probe(machines.find(m["id"]), "", force=True)["demandes"], ["piloter"])

    def test_the_main_machine_sends_the_request(self):
        m = self.prepare()
        self.assertEqual(machines.request_right(m["id"], "maj"), {"ok": True})
        self.assertEqual([d["droit"] for d in machines.node_view()["demandes"]], ["maj"])
        with self.assertRaises(ValueError):
            machines.request_right(m["id"], "skills")
        with self.assertRaises(ValueError):
            machines.request_right("0" * 32, "maj")

    def test_a_probe_of_a_machine_that_is_starting_is_redone_quickly(self):
        m = self.prepare()
        machines.PROBES[m["id"]] = (time.monotonic() - 3, {"etat": "injoignable"}, "")
        with mock.patch.object(machines.client, "_json", side_effect=OSError("x")) as j:
            machines.probe(machines.find(m["id"]), "")
        self.assertTrue(j.called, "un état « pas encore opérationnel » vieux de 3 s est resondé")


class Relay(Base):
    """A conversation run ON THE HOST: the turn runs there, the paired machine only passes the bytes. The right "piloter" (drive)
    is unticked by default."""

    def prepare(self, drive=True):
        m = self.pair()
        machines.node_allow_control(drive)
        self.token = machines.find(m["id"])["jeton"]
        conv = A.conv_new()
        conv["messages"] = [{"role": "user", "content": "bonjour"}, {"role": "assistant", "content": "salut"}]
        conv["titre"] = "Sur l'hôte"
        A.conv_write(conv)
        return m, conv

    def relay(self, method, path, body=None, token=None):
        return self.http(method, "/api/noeud/relais" + path, body, {"X-Noeud": self.token if token is None else token})

    def test_without_the_right_nothing_passes(self):
        _m, conv = self.prepare(drive=False)
        status, _ = self.relay("GET", "/api/conversation?id=" + conv["id"])
        self.assertEqual(status, 403)
        self.assertFalse(machines.node_view()["piloter"])

    def test_without_token_or_with_a_wrong_token_it_is_refused(self):
        _m, conv = self.prepare()
        self.assertEqual(self.relay("GET", "/api/conversation?id=" + conv["id"], token="")[0], 401)
        self.assertEqual(self.relay("GET", "/api/conversation?id=" + conv["id"], token="x" * 40)[0], 401)

    def test_the_conversation_is_read_without_cookie_or_page_token(self):
        _m, conv = self.prepare()
        status, body = self.relay("GET", "/api/conversation?id=" + conv["id"])
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["messages"][1]["content"], "salut")

    def test_only_an_allow_list_is_reachable_and_nothing_configures_the_host(self):
        _m, _conv = self.prepare()
        for path in (
            "/api/reglages",
            "/api/acces",
            "/api/mettre-a-jour",
            "/api/nouveau-pin",
            "/api/memoire",
            "/api/travaux-ajouter",
            "/api/machines",
        ):
            self.assertEqual(self.relay("POST", path, {"x": 1})[0], 404, path)
        for path in ("/api/etat", "/api/acces", "/api/machines", "/api/conversation?id=../../x", "/image/../x"):
            self.assertEqual(self.relay("GET", path)[0], 404, path)

    def test_the_relayed_turn_keeps_the_settings_of_the_host(self):
        _m, conv = self.prepare()
        received = {}

        def fake_turn(c, text, emit, r, stop, since, **kw):
            received.update(texte=text, modele=r["modele"], machine=r.get("machine"), identite=kw.get("identite"))
            emit({"type": "fin", "conversation": {"id": c["id"], "titre": c["titre"]}})

        with mock.patch("lutin.server._m.turn", fake_turn):
            status, body = self.relay(
                "POST",
                "/api/chat",
                {
                    "message": "salut",
                    "conversation": conv["id"],
                    "modele": "pirate:70b",
                    "machine": "a" * 32,
                    "options": {"auto_commandes": True, "auto_ecriture": True},
                },
            )
        self.assertEqual(status, 200, body)
        self.assertIn('"type": "fin"', body)
        self.assertNotEqual(received["modele"], "pirate:70b")
        self.assertFalse(received["machine"])
        self.assertTrue(str(received["identite"]).startswith("machine : "))
        self.assertFalse(
            A.options_read(conv["id"]).get("auto_commandes"),
            "une machine distante n'active pas les accords automatiques",
        )

    def test_from_this_page_the_bytes_pass_and_nothing_is_kept_here(self):
        m, conv = self.prepare()
        machines.LAST_STATE[m["id"]] = "operationnel"
        status, body = self.http(
            "GET", "/api/v1/machines/{}/conversations/{}".format(m["id"], conv["id"]), None, {"X-Token": A.TOKEN}
        )
        self.assertEqual(status, 200, body)
        self.assertEqual(json.loads(body)["title"], "Sur l'hôte")

    def test_the_streamed_turn_goes_through_the_page_and_the_host_errors_too(self):
        m, conv = self.prepare()
        machines.LAST_STATE[m["id"]] = "operationnel"

        def fake_turn(c, text, emit, r, stop, since, **kw):
            emit({"type": "texte", "texte": "voilà"})
            emit({"type": "fin", "conversation": {"id": c["id"], "titre": c["titre"]}})

        with mock.patch("lutin.server._m.turn", fake_turn):
            status, body = self.http(
                "POST",
                "/api/v1/machines/{}/conversations/{}/turns".format(m["id"], conv["id"]),
                {"message": "salut"},
                {"X-Token": A.TOKEN},
            )
        self.assertEqual(status, 200, body)
        events = [json.loads(line) for line in body.splitlines() if line.strip()]
        self.assertEqual([e["type"] for e in events], ["start", "text", "end"])
        status, body = self.http("POST", "/api/v1/machines/{}/images".format(m["id"]), None, {"X-Token": A.TOKEN})
        self.assertEqual(status, 400, "l'erreur de l'hôte est rendue telle quelle, pas déguisée en panne")
        machines.node_allow_control(False)
        status, body = self.http(
            "GET", "/api/v1/machines/{}/conversations/{}".format(m["id"], conv["id"]), None, {"X-Token": A.TOKEN}
        )
        self.assertEqual(status, 403)
        self.assertIn("conversations pilotées", json.loads(body)["error"]["message"])

    def test_a_machine_that_does_not_answer_gives_a_clear_message(self):
        m, conv = self.prepare()
        machines.LAST_STATE[m["id"]] = "injoignable"
        status, body = self.http(
            "GET", "/api/v1/machines/{}/conversations/{}".format(m["id"], conv["id"]), None, {"X-Token": A.TOKEN}
        )
        self.assertEqual(status, 503)
        self.assertIn("ne répond pas", json.loads(body)["error"]["message"])
        self.assertEqual(
            self.http(
                "GET", "/api/v1/machines/{}/conversations/{}".format("0" * 32, conv["id"]), None, {"X-Token": A.TOKEN}
            )[0],
            404,
        )

    def test_the_proposed_conversations_require_the_right_of_the_host(self):
        _m, conv = self.prepare(drive=False)
        with self.assertRaises(PermissionError):
            machines.node_share("conversations", {})
        machines.node_allow_control(True)
        self.assertIn(conv["id"], [c["id"] for c in machines.node_share("conversations", {})["conversations"]])

    def test_old_copies_never_continued_are_deleted(self):
        copy = A.conv_new()
        copy.update(messages=[{"role": "user", "content": "a"}], origine={"machine": "X", "messages_importes": 1})
        A.conv_write(copy)
        continued = A.conv_new()
        continued.update(
            messages=[{"role": "user", "content": "a"}, {"role": "user", "content": "suite"}],
            origine={"machine": "X", "messages_importes": 1},
        )
        A.conv_write(continued)
        machines.CLEANED_COPIES[0] = False
        self.assertEqual(machines.clean_imported_copies(), 1)
        ids = [c["id"] for c in A.conv_list()]
        self.assertNotIn(copy["id"], ids)
        self.assertIn(continued["id"], ids)


class MeasuresApi(Base):
    def test_the_page_reads_the_ranking_and_refuses_what_does_not_exist(self):
        status, body = self.http("GET", "/api/v1/engines/measures", None, {"X-Token": A.TOKEN})
        self.assertEqual(status, 200, body)
        view = json.loads(body)
        self.assertEqual(sorted(view), ["candidates", "count", "error", "measuring", "ranking", "running"])
        self.assertEqual(
            self.http("POST", "/api/v1/engines/inconnu/measure", {"model": "x"}, {"X-Token": A.TOKEN})[0], 404
        )
        self.assertEqual(
            self.http("POST", "/api/v1/engines/ollama/measure", {"model": "x", "mode": "danse"}, {"X-Token": A.TOKEN})[
                0
            ],
            400,
        )


if __name__ == "__main__":
    unittest.main()
