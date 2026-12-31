"""Long missions: a specification carried out turn after turn, alone, up to the final report; chosen autonomy, limits,
resumption, the model's questions."""

import json
import os
import tempfile
import threading
import unittest
from datetime import datetime
from unittest import mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-mission-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
}.items():
    os.environ.setdefault(key, value)
(_TEMP / "projet").mkdir(exist_ok=True)

from lutin import core as _m  # noqa: E402
from lutin import mission, store  # noqa: E402
from lutin import tasks  # noqa: E402

MODE, RECEIVED = {"v": "normal"}, []


def tool_call(name, **args):
    return {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": args}}]}


class FakeOllama(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        body = json.dumps({"models": [{"name": "qwen3.8:27b"}]}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        if self.path == "/api/show":
            d = json.dumps({"capabilities": ["completion", "tools"]}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Length", str(len(d)))
            self.end_headers()
            self.wfile.write(d)
            return
        RECEIVED.append(body)
        msgs = body.get("messages", [])
        last = msgs[-1] if msgs else {}
        names = {t["function"]["name"] for t in body.get("tools", [])}
        reply = {"role": "assistant", "content": "Étape faite."}
        if last.get("role") == "user" and last.get("content", "").startswith("MISSION") and MODE["v"] == "normal":
            reply = tool_call("ecrire", chemin="jeu.txt", contenu="version 1")
        elif last.get("role") == "user" and last.get("content", "").startswith("MISSION") and MODE["v"] == "hardline":
            # a command that always asks (hardline): harmless if it ever ran, a folder that does not exist
            reply = tool_call("executer", commande="rm -rf lutin-hardline-test-missing")
        elif (
            last.get("role") == "user"
            and last.get("content", "").startswith("Continue la mission")
            and MODE["v"] == "normal"
        ):
            reply = (
                tool_call("mission_terminer", bilan="Jeu écrit dans jeu.txt.")
                if "mission_terminer" in names
                else {"role": "assistant", "content": "pas d'outil de fin"}
            )
        elif (
            last.get("role") == "user"
            and last.get("content", "").startswith("Continue la mission")
            and MODE["v"] == "question"
        ):
            reply = tool_call("mission_bloquee", question="Quel moteur utiliser ?")
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        if not body.get("stream", True):
            self.wfile.write(json.dumps({"message": reply, "done": True}).encode("utf-8"))
            return
        self.wfile.write((json.dumps({"message": reply, "done": True}) + "\n").encode("utf-8"))


class Mission(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.real_ollama, _m.OLLAMA = _m.OLLAMA, "http://127.0.0.1:%d" % cls.server.server_address[1]
        cls.folder = _TEMP / "travail"
        cls.folder.mkdir()
        cls.real_config = _m.read_config
        _m.read_config = lambda: {"emplacements": {"travail": str(cls.folder)}}

    @classmethod
    def tearDownClass(cls):
        _m.OLLAMA, _m.read_config = cls.real_ollama, cls.real_config
        cls.server.shutdown()

    def setUp(self):
        MODE["v"] = "normal"
        RECEIVED.clear()
        _m.ACTIVE_TURNS.clear()
        _m.TURNS_ROOT.clear()
        for m in mission.read():
            mission.action("supprimer", {"id": m["id"]})
        for f in self.folder.glob("*"):
            f.unlink()

    def create_mission(self, **kw):
        return mission.create(
            kw.get("nom", "Jeu"),
            kw.get("cahier", "Crée un petit jeu."),
            "principal",
            kw.get("duree_h", 8),
            kw.get("autonome", True),
        )

    def test_an_autonomous_mission_works_alone_then_returns_its_report(self):
        m = self.create_mission()
        self.assertTrue(mission.one_step())  # turn 1: the plan then the file, without anyone accepting
        self.assertEqual((self.folder / "jeu.txt").read_text(encoding="utf-8"), "version 1")
        self.assertEqual(mission.find(m["id"])["etat"], "en_cours")
        self.assertTrue(mission.one_step())  # turn 2: the model declares the end
        finished = mission.find(m["id"])
        self.assertEqual(
            (finished["etat"], finished["bilan"], finished["tours"]), ("terminee", "Jeu écrit dans jeu.txt.", 2)
        )
        self.assertGreaterEqual(finished["actions"], 2)
        self.assertFalse(mission.one_step(), "une mission terminée ne tourne plus")
        self.assertTrue(finished["conv"])
        self.assertTrue(_m.conv_read(finished["conv"])["titre"].startswith("🎯"))

    def test_the_first_turn_starts_from_a_sheet_with_the_goal_and_the_budgets(self):
        from lutin import progress_sheet

        m = self.create_mission(nom="Jeu", duree_h=3)
        self.assertTrue(mission.one_step())
        sheet = progress_sheet.read(mission.find(m["id"])["conv"])
        self.assertEqual(sheet["objectif"][:1], ["Jeu"])
        self.assertEqual(sheet["budgets"][0], "durée maximale : 3 h")
        self.assertEqual(len(sheet["budgets"]), 2)

    def test_the_progress_of_a_turn_is_visible_while_it_runs(self):
        """During a turn (minutes on a small machine), the banner says what the model does and keeps the last actions: no more mute "turn 1 running..."."""
        m = self.create_mission()
        clock = {"t": 100.0}
        emit = mission.follow_turn(m["id"], now=lambda: clock["t"])
        emit({"type": "pensee", "texte": "a" * 120})
        self.assertIn("réfléchit", mission.find(m["id"])["message"])
        self.assertIn("120", mission.find(m["id"])["message"])
        clock["t"] += 1.0
        emit({"type": "pensee", "texte": "b" * 50})
        self.assertIn(
            "120",
            mission.find(m["id"])["message"],
            "pas de réécriture du fichier à chaque jeton : au plus toutes les 3 secondes",
        )
        clock["t"] += 5.0
        emit({"type": "texte", "texte": "voilà"})
        self.assertIn("écrit sa réponse", mission.find(m["id"])["message"])
        emit({"type": "outil", "nom": "executer", "args": {"commande": "ping -n 1 google.fr"}})
        emit({"type": "resultat", "nom": "executer", "texte": "Code de sortie 0." + chr(10) + "Réponse de google.fr"})
        emit({"type": "info", "texte": "Refusé (mission sans surveillance) : Lancer une commande"})
        log = mission.find(m["id"])["journal"]
        self.assertEqual(len(log), 3)
        self.assertTrue(log[0].startswith("⚙ executer") and "ping" in log[0])
        self.assertIn("Code de sortie 0.", log[1])
        for i in range(12):
            emit({"type": "info", "texte": "ligne %d" % i})
        self.assertEqual(len(mission.find(m["id"])["journal"]), mission.MAX_LOG, "les dernières actions seulement")
        self.assertIn("journal", mission.summary(mission.find(m["id"])), "la page le reçoit")
        emit({"type": "approbation", "titre": "x"})  # an event we do not follow breaks nothing

    def test_the_instruction_asks_for_a_progress_point_on_every_turn(self):
        m = self.create_mission()
        self.assertIn("point d'avancement", mission.turn_prompt(m))
        self.assertIn("point d'avancement", mission.turn_prompt(dict(m, tours=2)))

    def test_the_model_gets_the_mission_tools_and_the_instruction_only_during_a_mission(self):
        self.create_mission()
        mission.one_step()
        tools = {t["function"]["name"] for t in RECEIVED[0]["tools"]}
        self.assertTrue({"mission_terminer", "mission_bloquee", "suivi", "executer"} <= tools)
        self.assertIn("MISSION LONGUE", RECEIVED[0]["messages"][0]["content"])
        from lutin import agent

        self.assertNotIn("mission_terminer", {t["function"]["name"] for t in agent.mode_tools(_m.settings())})

    def test_without_autonomy_nothing_is_written(self):
        m = self.create_mission(autonome=False)
        mission.one_step()
        self.assertFalse((self.folder / "jeu.txt").exists())
        self.assertEqual(mission.find(m["id"])["etat"], "en_cours")

    def test_the_folder_is_kept_before_the_first_turn_and_can_be_put_back(self):
        """ADR 0026 point 6, decided on 2026-12-18: an autonomous mission takes a snapshot of its folder on its own
        thread, before its first turn writes anything; restoring it removes what the mission wrote (to the trash)."""
        from lutin import snapshots

        (self.folder / "avant.txt").write_text("before", encoding="utf-8")
        m = self.create_mission()
        self.assertTrue(m["instantane_a_prendre"], "taken on the missions' thread, not in the request that creates it")
        self.assertTrue(mission.one_step())
        after = mission.find(m["id"])
        self.assertFalse(after["instantane_a_prendre"])
        self.assertEqual(after["instantane_note"], "")
        kept = snapshots.read(after["instantane"])
        self.assertEqual(
            (kept["reason"], sorted(kept["files"])), ("mission", ["avant.txt"]), "taken before the turn wrote"
        )
        self.assertTrue(
            any("Instantané du dossier pris avant le premier tour (1 fichiers)" in line for line in after["journal"])
        )
        self.assertEqual((self.folder / "jeu.txt").read_text(encoding="utf-8"), "version 1")
        self.assertTrue(mission.one_step())
        self.assertEqual(mission.find(m["id"])["instantane"], after["instantane"], "taken once, not at every turn")
        done = snapshots.restore(after["instantane"])
        self.assertEqual((done["removed"], done["refused"]), (["jeu.txt"], []))
        self.assertEqual(sorted(f.name for f in self.folder.iterdir()), ["avant.txt"])

    def test_a_dry_run_and_a_team_worker_take_no_snapshot(self):
        """A dry run writes nothing; a team's worker works in an ephemeral copy that protects the original already."""
        dry = self.create_mission(autonome=False)
        self.assertFalse(dry["instantane_a_prendre"])
        mission.one_step()
        self.assertEqual(mission.find(dry["id"]).get("instantane", ""), "")
        worker = mission.create("Ouvrier", "Une part.", "principal", 1, True, extra={"equipe": "t-1"})
        self.assertFalse(worker["instantane_a_prendre"])

    def test_a_folder_that_cannot_be_kept_does_not_stop_the_mission_and_says_so(self):
        from lutin import snapshots

        m = self.create_mission()
        with mock.patch.object(snapshots, "max_bytes", return_value=0):
            (self.folder / "gros.txt").write_text("x" * 10, encoding="utf-8")
            self.assertTrue(mission.one_step(), "the mission goes on")
        after = mission.find(m["id"])
        self.assertEqual(after["instantane"], "")
        self.assertIn("Pas d'instantané du dossier avant la mission", after["instantane_note"])
        self.assertIn(after["instantane_note"], after["journal"])
        self.assertEqual((self.folder / "jeu.txt").read_text(encoding="utf-8"), "version 1")
        self.assertFalse(after["instantane_a_prendre"], "not tried again at every turn")

    def test_the_model_asks_a_question_and_the_answer_is_given_on_the_next_turn(self):
        m = self.create_mission()
        mission.one_step()
        MODE["v"] = "question"
        mission.one_step()
        x = mission.find(m["id"])
        self.assertEqual((x["etat"], x["question"]), ("bloquee", "Quel moteur utiliser ?"))
        self.assertFalse(mission.one_step(), "bloquée : elle attend")
        mission.action("repondre", {"id": m["id"], "texte": "Godot"})
        self.assertEqual(mission.find(m["id"])["etat"], "en_cours")
        MODE["v"] = "normal"
        mission.one_step()
        last = RECEIVED[-1]["messages"]
        self.assertTrue(any("Godot" in (x.get("content") or "") for x in last if x.get("role") == "user"))
        self.assertEqual(mission.find(m["id"])["note"], "")

    def test_without_a_free_slot_the_mission_waits_instead_of_turning_empty(self):
        self.create_mission()
        for i in range(_m.CONCURRENT_TURNS):
            _m.ACTIVE_TURNS["occupe%d" % i] = __import__("threading").Event()
        try:
            self.assertFalse(
                mission.one_step(), "aucune place : pas de tour, et un_pas() le dit pour que la boucle attende"
            )
            self.assertEqual(mission.read()[0]["tours"], 0)
        finally:
            _m.ACTIVE_TURNS.clear()
        self.assertTrue(mission.one_step(), "une place se libère : le tour a lieu")

    def test_a_mission_whose_folder_is_busy_does_not_block_the_next_one(self):
        first, second = self.create_mission(nom="A"), self.create_mission(nom="B")
        real = _m.activate_work
        calls = []

        def activate(conv, demande=""):
            calls.append(demande)
            if len(calls) == 1:
                raise ValueError("dossier occupé")
            return real(conv, demande)

        _m.activate_work = activate
        try:
            self.assertTrue(mission.one_step(), "la seconde mission a tourné")
        finally:
            _m.activate_work = real
        self.assertEqual(mission.find(first["id"])["tours"], 0)
        self.assertEqual(mission.find(second["id"])["tours"], 1)

    def test_a_mission_linked_to_a_conversation_follows_its_options_and_tells_the_page(self):
        """A mission linked to a conversation works in THAT conversation; its autonomy follows the conversation's ticks (reread on
        every turn); it is summarised per conversation and removed with it."""
        c = _m.conv_new()
        _m.conv_write(c)
        m = mission.create("Jeu", "Crée un petit jeu.", "principal", 2, False, c["id"])
        self.assertTrue(m["lie"] and m["conv"] == c["id"])
        self.assertEqual(mission.find_for_conversation(c["id"])["id"], m["id"])
        self.assertTrue(mission.one_step())  # without ticks: blank, nothing is written
        self.assertFalse((self.folder / "jeu.txt").exists())
        self.assertFalse(mission.find(m["id"])["autonome"])
        _m.options_write(c["id"], {"auto_ecriture": True, "auto_commandes": True})  # the user ticks both boxes
        self.assertTrue(mission.one_step())
        self.assertTrue(mission.find(m["id"])["autonome"], "l'autonomie suit les cases, relues à chaque tour")
        after = _m.conv_read(c["id"])
        self.assertEqual(mission.find(m["id"])["conv"], c["id"], "toujours la même conversation")
        self.assertTrue(
            any("Crée un petit jeu." in (x.get("content") or "") for x in after["messages"] if x.get("role") == "user"),
            "le cahier des charges est dans la conversation",
        )
        mission.forget_conversation(c["id"])
        self.assertIsNone(mission.find_for_conversation(c["id"]))

    def test_stopping_the_current_answer_pauses_the_mission(self):
        c = _m.conv_new()
        _m.conv_write(c)
        m = mission.create("Jeu", "Crée un petit jeu.", "principal", 2, True, c["id"])
        real_turn = _m.turn

        def stopped_turn(conv, text, emit, r, stop, *a, **k):
            stop.set()  # the user clicks Stop during the turn
            return real_turn(conv, text, emit, r, stop, *a, **k)

        _m.turn = stopped_turn
        try:
            mission.one_step()
        finally:
            _m.turn = real_turn
        x = mission.find(m["id"])
        self.assertEqual(x["etat"], "pause")
        self.assertIn("Arrêtée par toi", x["message"])
        self.assertFalse(mission.one_step(), "en pause : plus de tour")
        mission.action("reprendre", {"id": m["id"]})
        self.assertEqual(mission.find(m["id"])["etat"], "en_cours")

    def test_the_owner_is_warned_by_telegram_when_the_mission_ends_or_blocks(self):
        from lutin import addons, addons_telegram

        sent = []
        real_active, real_notify = addons.actif, addons_telegram.notify_owners
        addons.actif = lambda ident: ident == "telegram"
        addons_telegram.notify_owners = lambda text: sent.append(text)
        try:
            self.create_mission()
            mission.one_step()
            mission.one_step()  # the model declares the end
            self.assertEqual(len(sent), 1)
            self.assertIn("Jeu", sent[0])
            self.assertIn("terminée", sent[0])
            MODE["v"] = "question"
            m2 = self.create_mission(nom="Autre")
            mission.one_step()
            mission.one_step()
            self.assertEqual(mission.find(m2["id"])["etat"], "bloquee")
            self.assertTrue(any("a besoin de toi" in x for x in sent[1:]))
            addons.actif = lambda ident: False  # Telegram is not enabled: no notification, no error
            before = len(sent)
            mission.report(m2["id"], "terminee", "fini")
            self.assertEqual(len(sent), before)
        finally:
            addons.actif, addons_telegram.notify_owners = real_active, real_notify

    def test_pause_resume_stop(self):
        m = self.create_mission()
        mission.action("pause", {"id": m["id"]})
        self.assertFalse(mission.one_step())
        mission.action("reprendre", {"id": m["id"]})
        self.assertEqual(mission.find(m["id"])["etat"], "en_cours")
        mission.action("arreter", {"id": m["id"]})
        self.assertEqual(mission.find(m["id"])["etat"], "terminee")

    def test_three_answers_without_any_action_ask_for_help(self):
        MODE["v"] = "muet"
        m = self.create_mission()
        for _ in range(mission.MAX_IDLE_TURNS):
            mission.one_step()
        x = mission.find(m["id"])
        self.assertEqual(x["etat"], "bloquee")
        self.assertIn("n'avance plus", x["question"])

    def test_an_action_nobody_can_approve_blocks_the_mission_with_its_reason(self):
        """L-8 (SECURITY-014): an unattended mission meets a command that always asks. It is not run, and the mission does
        not go on as if nothing happened: it is blocked, says which action waits, and the owner is told."""
        MODE["v"] = "hardline"
        m = self.create_mission()
        with mock.patch.object(mission, "notify") as notify:
            mission.one_step()
        x = mission.find(m["id"])
        self.assertEqual(x["etat"], "bloquee")
        self.assertIn("rm -rf lutin-hardline-test-missing", x["question"])
        self.assertIn("accord", x["question"])
        notify.assert_called_once()
        self.assertIn("rm -rf", notify.call_args[0][1])
        if tasks.available():
            waiting = [
                e["detail"] for e in tasks.events(tasks.task_id("mission", m["id"])) if e["type"] == "approval_needed"
            ]
            self.assertEqual(len(waiting), 1)
            self.assertIn("rm -rf lutin-hardline-test-missing", waiting[0]["actions"][0])
        self.assertFalse(mission.one_step(), "a blocked mission waits for its owner")

    def test_the_maximum_duration_stops_the_mission(self):
        m = self.create_mission()
        mission.modify(m["id"], debut=0)
        mission.one_step()
        self.assertEqual(mission.find(m["id"])["etat"], "terminee")

    def test_the_time_a_mission_waits_is_not_taken_from_its_hours(self):
        """Paused at night (or waiting for an answer) and resumed in the morning, it ended at once with no turn."""
        for stop, resume in (("pause", "reprendre"), ("bloquee", "repondre"), ("old", "reprendre")):
            with self.subTest(stop):
                m = self.create_mission(nom="Nuit " + stop, duree_h=2)
                with mock.patch.object(mission.time, "time", return_value=m["debut"] + 3600):
                    if stop == "pause":
                        mission.action("pause", {"id": m["id"]})
                    else:
                        mission.modify(m["id"], etat="bloquee")
                if stop == "old":  # paused by a version that did not note when: its conversation says it
                    conv = dict(_m.conv_new(), maj=datetime.fromtimestamp(m["debut"] + 3600).isoformat())
                    store.write(conv)
                    mission.modify(m["id"], arret=0, conv=conv["id"])
                night = m["debut"] + 12 * 3600
                with mock.patch.object(mission.time, "time", return_value=night):
                    mission.action(resume, {"id": m["id"], "texte": "oui"})
                with mock.patch.object(mission, "_turn", return_value=True) as turn:
                    with mock.patch.object(mission.time, "time", return_value=night + 3000):
                        self.assertIs(mission.advance(mission.find(m["id"])), True)
                    turn.assert_called_once()
                    with mock.patch.object(mission.time, "time", return_value=night + 3700):
                        self.assertEqual(mission.advance(mission.find(m["id"])), mission.STOPPED, "its two hours")
                self.assertEqual(mission.find(m["id"])["debut"], m["debut"], "when it began stays true")

    def test_the_fields_are_checked(self):
        for kw in ({"nom": ""}, {"cahier": ""}, {"cahier": "x" * (mission.MAX_NOTEBOOK + 1)}):
            with self.assertRaises(ValueError):
                self.create_mission(**kw)
        with self.assertRaises(ValueError):
            mission.create("x", "y", "dossier-inconnu")
        self.assertEqual(self.create_mission(duree_h=500)["duree_h"], mission.DURATION_MAX_H)
        for _ in range(mission.MAX_MISSIONS - 1):
            self.create_mission()
        with self.assertRaises(ValueError):
            self.create_mission()

    def test_a_mission_is_resumed_after_a_restart(self):
        m = self.create_mission()
        mission.one_step()
        before = mission.find(m["id"])["conv"]
        mission.ALIVE["arrets"].clear()  # "restart": only the state file remains
        mission.one_step()
        self.assertEqual(mission.find(m["id"])["conv"], before, "même conversation")
        self.assertEqual(mission.find(m["id"])["etat"], "terminee")

    # --- ADR 0028 gap G-5: a mission that ended is not "completed" whatever ended it
    def task_state(self, ident):
        return tasks.find(tasks.task_id("mission", ident))["state"]

    def test_a_mission_stopped_by_its_budget_does_not_end_like_a_success(self):
        hours = self.create_mission(nom="Budget heures", duree_h=2)
        mission.modify(hours["id"], debut=0)
        mission.one_step()
        stopped = mission.find(hours["id"])
        self.assertEqual((stopped["etat"], stopped["end_reason"]), ("terminee", "budget"))
        self.assertEqual(mission.end_reason(stopped), "budget")
        self.assertEqual(self.task_state(hours["id"]), "failed", "a spent budget is never `completed`")
        self.assertEqual(mission.summary(stopped)["end_reason"], "budget")
        turns = self.create_mission(nom="Budget tours")
        mission.modify(turns["id"], tours=mission.MAX_TURNS)
        mission.one_step()
        self.assertEqual(mission.find(turns["id"])["end_reason"], "budget")
        self.assertEqual(self.task_state(turns["id"]), "failed")

    def test_a_mission_that_says_it_is_done_ends_done_and_a_stop_by_the_person_ends_stopped(self):
        m = self.create_mission(nom="Fini")
        mission.one_step()
        mission.one_step()
        finished = mission.find(m["id"])
        self.assertEqual((finished["etat"], finished["end_reason"]), ("terminee", "done"))
        self.assertEqual(self.task_state(m["id"]), "completed")
        other = self.create_mission(nom="Arrêtée")
        mission.action("arreter", {"id": other["id"]})
        self.assertEqual(mission.find(other["id"])["end_reason"], "stopped")
        self.assertEqual(self.task_state(other["id"]), "cancelled")

    def test_end_reason_of_older_records_and_of_missions_still_running(self):
        self.assertEqual(mission.end_reason({"etat": "en_cours"}), "")
        self.assertEqual(mission.end_reason({"etat": "pause"}), "")
        self.assertEqual(mission.end_reason({"etat": "terminee"}), "done", "a record written before the field existed")
        self.assertEqual(mission.end_reason({"etat": "terminee", "end_reason": "nonsense"}), "done")
        self.assertEqual(tasks.state_of("mission", {"etat": "terminee"}), "completed")
        self.assertEqual(tasks.state_of("mission", {"etat": "terminee", "end_reason": "error"}), "failed")
        self.assertEqual(mission.END_REASONS, ("done", "budget", "stopped", "error"))

    # --- V2 L-2: budgets in one place and recovery after a hard stop (ADR 0025 points 2 and 6, RUNTIME-009, -010)
    def budget_events(self, ident):
        return [e["detail"] for e in tasks.events(tasks.task_id("mission", ident)) if e["type"] == "budget"]

    def test_each_budget_of_a_mission_stops_cleanly_and_is_reported(self):
        hours = self.create_mission(nom="Heures", duree_h=2)
        mission.modify(hours["id"], debut=0)
        turns = self.create_mission(nom="Tours")
        mission.modify(turns["id"], tours=mission.MAX_TURNS)
        mission.one_step()
        for m, budget in ((hours, "hours"), (turns, "turns")):
            x = mission.find(m["id"])
            self.assertEqual(x["etat"], "terminee", budget)
            self.assertTrue(x["bilan"], "a report of what was done")
            (detail,) = self.budget_events(m["id"])
            self.assertEqual((detail["budget"], detail["effect"]), (budget, "stop"))
        self.assertEqual(self.budget_events(turns["id"])[0]["limit"], mission.MAX_TURNS)
        self.assertEqual(self.budget_events(hours["id"])[0]["limit"], 2)

    def test_errors_in_a_row_pause_and_idle_turns_block_with_their_report(self):
        failing = self.create_mission(nom="Erreurs")
        with mock.patch.object(mission, "turn_prompt", side_effect=RuntimeError("moteur absent")):
            for _ in range(mission.MAX_CONSECUTIVE_ERRORS):
                mission.one_step()
        x = mission.find(failing["id"])
        self.assertEqual(x["etat"], "pause")
        self.assertIn("moteur absent", x["message"])
        (detail,) = self.budget_events(failing["id"])
        self.assertEqual(
            (detail["budget"], detail["used"], detail["effect"]), ("errors", mission.MAX_CONSECUTIVE_ERRORS, "pause")
        )
        mission.action("supprimer", {"id": failing["id"]})
        MODE["v"] = "muet"
        idle = self.create_mission(nom="Muette")
        for _ in range(mission.MAX_IDLE_TURNS):
            mission.one_step()
        self.assertEqual(mission.find(idle["id"])["etat"], "bloquee")
        (detail,) = self.budget_events(idle["id"])
        self.assertEqual((detail["budget"], detail["effect"]), ("idle_turns", "block"))

    def stored_call(self, name, **arguments):
        """A conversation as a hard stop leaves it: the call is stored (written before the tool runs), its result is not."""
        conv = _m.conv_new()
        conv["messages"] = [
            {"role": "user", "content": "MISSION : continue"},
            {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": arguments}}]},
        ]
        _m.conv_write(conv)
        return conv["id"]

    def test_after_a_hard_stop_an_uncertain_action_asks_and_a_safe_step_resumes(self):
        safe = self.create_mission(nom="Sure")
        mission.one_step()  # one turn done: every call has its result
        self.assertEqual(mission.find(safe["id"])["etat"], "en_cours")
        uncertain = self.create_mission(nom="Incertaine")
        cut = self.stored_call("executer", commande="git push")
        mission.modify(uncertain["id"], conv=cut)
        sent = len(RECEIVED)
        mission.recover()
        self.assertEqual(mission.find(safe["id"])["etat"], "en_cours", "a safe step resumes by itself")
        x = mission.find(uncertain["id"])
        self.assertEqual(x["etat"], "bloquee", "an action that may have happened asks")
        self.assertIn("executer", x["question"])
        self.assertEqual(len(RECEIVED), sent, "nothing was sent to the model")
        self.assertEqual(len(_m.conv_read(cut)["messages"]), 2, "nothing ran again")
        recovered = {
            m["id"]: [e["detail"] for e in tasks.events(tasks.task_id("mission", m["id"])) if e["type"] == "recovered"]
            for m in (safe, uncertain)
        }
        self.assertEqual(recovered[safe["id"]], [{"resumed": True}])
        self.assertEqual(recovered[uncertain["id"]], [{"resumed": False, "uncertain": ["executer"]}])
        # the person answers: the mission continues, and its next turn reads the call as interrupted
        mission.action("repondre", {"id": uncertain["id"], "texte": "Le push est fait, continue."})
        self.assertEqual(mission.find(uncertain["id"])["etat"], "en_cours")

    def test_the_mission_thread_recovers_once_at_its_start(self):
        with mock.patch.object(mission, "recover") as recover, mock.patch.object(mission, "one_step", lambda: False):
            mission.start()
            mission.start()
            mission.stop_mission()
            mission.ALIVE["fil"].join(5)
        recover.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
