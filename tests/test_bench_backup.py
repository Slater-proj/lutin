import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

import context  # noqa: F401
from lutin import bench, config, backup
from lutin.ollama_client import OllamaError


def installation(root):
    d = config.folders({"LUTIN_HOME": str(root)})
    config.prepare(d)
    (d["config"] / "config.json").write_text(json.dumps({"installe": True}), encoding="utf-8")
    (d["config"] / "appareils.json").write_text(json.dumps({"hash": {"nom": "Téléphone"}}), encoding="utf-8")
    (d["donnees"] / "conversations").mkdir(parents=True, exist_ok=True)
    (d["donnees"] / "conversations" / "abcd1234.json").write_text(
        json.dumps({"id": "abcd1234", "titre": "Une conversation", "messages": []}), encoding="utf-8"
    )
    (d["donnees"] / "conversations" / "abcd1234.json.bak").write_text("copie", encoding="utf-8")
    (d["donnees"] / "reglages.json").write_text(json.dumps({"modele": "qwen3:8b"}), encoding="utf-8")
    (d["donnees"] / "console.json").write_text(json.dumps({"jeton": "secret"}), encoding="utf-8")
    (d["donnees"] / "lutin.log").write_text("journal technique", encoding="utf-8")
    (d["donnees"] / "sauvegardes").mkdir(exist_ok=True)
    (d["donnees"] / "sauvegardes" / "gros.bin").write_bytes(b"x" * 1000)
    (d["memoire"] / "MEMOIRE.md").write_text("# Mémoire\nje préfère le thé\n", encoding="utf-8")
    (d["cache"] / "catalogue.json").write_text("{}", encoding="utf-8")
    return d


class Backup(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.d = installation(Path(self.t.name) / "a")

    def tearDown(self):
        self.t.cleanup()

    def names(self, archive):
        with zipfile.ZipFile(archive) as z:
            return set(z.namelist())

    def test_content_and_exclusions(self):
        buffer = io.BytesIO()
        summary = backup.export(self.d, buffer)
        names = self.names(buffer)
        self.assertIn("config/config.json", names)
        self.assertIn("donnees/conversations/abcd1234.json", names)
        self.assertIn("donnees/reglages.json", names)
        self.assertIn("memoire/MEMOIRE.md", names)
        self.assertIn(backup.MANIFEST, names)
        for never in (
            "config/appareils.json",
            "donnees/console.json",
            "donnees/lutin.log",
            "donnees/sauvegardes/gros.bin",
            "donnees/conversations/abcd1234.json.bak",
            "cache/catalogue.json",
        ):
            self.assertNotIn(never, names, never + " ne doit jamais être exporté")
        self.assertEqual(summary["fichiers"], len(names) - 1)

    def test_round_trip_to_another_installation(self):
        archive = Path(self.t.name) / "sauvegarde.zip"
        backup.export(self.d, archive)
        other = config.folders({"LUTIN_HOME": str(Path(self.t.name) / "b")})
        config.prepare(other)
        r = backup.restore(other, archive, other["cache"])
        self.assertGreaterEqual(r["fichiers"], 4)
        self.assertEqual(
            json.loads((other["donnees"] / "conversations" / "abcd1234.json").read_text(encoding="utf-8"))["titre"],
            "Une conversation",
        )
        self.assertIn("thé", (other["memoire"] / "MEMOIRE.md").read_text(encoding="utf-8"))
        self.assertFalse((other["config"] / "appareils.json").exists(), "les accès ne voyagent pas")
        self.assertTrue(list(other["cache"].glob("avant-restauration-*.zip")), "l'état précédent est gardé")

    def test_restore_replaces_and_keeps_old_in_backup_zip(self):
        archive = Path(self.t.name) / "s.zip"
        backup.export(self.d, archive)
        (self.d["memoire"] / "MEMOIRE.md").write_text("modifié après la sauvegarde", encoding="utf-8")
        r = backup.restore(self.d, archive, self.d["cache"])
        self.assertIn("thé", (self.d["memoire"] / "MEMOIRE.md").read_text(encoding="utf-8"))
        with zipfile.ZipFile(r["secours"]) as z:
            self.assertEqual(z.read("memoire/MEMOIRE.md").decode("utf-8"), "modifié après la sauvegarde")

    def test_the_access_level_of_another_pc_does_not_travel(self):
        file = self.d["config"] / "config.json"
        cfg = json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}
        cfg.update(securite={"niveau": "reseau", "port": 9000}, admin_a_distance=True, verifier_maj=False)
        file.write_text(json.dumps(cfg), encoding="utf-8")
        archive = Path(self.t.name) / "s.zip"
        backup.export(self.d, archive)
        other = config.folders({"LUTIN_HOME": str(Path(self.t.name) / "b")})
        config.prepare(other)  # no config.json there: the defaults, this machine only
        self.assertTrue(backup.restore(other, archive)["acces_garde"])
        now = config.load(other)
        self.assertEqual((now["securite"]["niveau"], now["securite"]["port"]), ("local", 8777))
        self.assertEqual((now["admin_a_distance"], now["verifier_maj"]), (False, False))

    def test_an_unreadable_configuration_is_refused_before_anything_is_written(self):
        archive = self.build({"memoire/MEMOIRE.md": "x", "config/config.json": "not json"})
        with self.assertRaises(backup.BackupError):
            backup.restore(self.d, archive, self.d["cache"])
        self.assertIn("thé", (self.d["memoire"] / "MEMOIRE.md").read_text(encoding="utf-8"))

    def build(self, members):
        path = Path(self.t.name) / "piege.zip"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr(backup.MANIFEST, "{}")
            for name, content in members.items():
                z.writestr(name, content)
        return path

    def test_trap_archives_refused_without_writing_anything(self):
        for name in (
            "../evil.txt",
            "config/../../evil.txt",
            "/etc/passwd",
            "C:/Windows/x",
            "config\\..\\x",
            "autre/fichier.txt",
            "config/inconnu.exe",
            "donnees/conversations/sous/x.json",
            "donnees/conversations/x.exe",
            "memoire/../../x",
            "config/",
            "donnees/lutin.log",
            "config/appareils.json",
        ):
            with self.subTest(name):
                archive = (
                    self.build({name: "x"})
                    if not name.endswith("/")
                    else self.build({"config/ok.json": "x", name + "../z": "y"})
                )
                before = sorted(str(p) for p in Path(self.t.name).rglob("*"))
                with self.assertRaises(backup.BackupError):
                    backup.restore(self.d, archive, self.d["cache"])
                self.assertEqual(
                    sorted(str(p) for p in Path(self.t.name).rglob("*")), before, "rien n'a été créé ni modifié"
                )

    def test_not_a_backup(self):
        fake = Path(self.t.name) / "faux.zip"
        fake.write_text("pas un zip", encoding="utf-8")
        with self.assertRaises(backup.BackupError):
            backup.verify(fake)
        no_manifest = Path(self.t.name) / "sans.zip"
        with zipfile.ZipFile(no_manifest, "w") as z:
            z.writestr("config/config.json", "{}")
        with self.assertRaises(backup.BackupError):
            backup.verify(no_manifest)

    def test_symlink_refused(self):
        path = Path(self.t.name) / "lien.zip"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr(backup.MANIFEST, "{}")
            info = zipfile.ZipInfo("memoire/lien.md")
            info.external_attr = 0o120777 << 16
            z.writestr(info, "/etc/passwd")
        with self.assertRaises(backup.BackupError):
            backup.verify(path)

    def test_verify_returns_manifest(self):
        archive = Path(self.t.name) / "s.zip"
        backup.export(self.d, archive)
        m = backup.verify(archive)
        self.assertIn("lutin", m)
        self.assertGreater(m["octets"], 0)


class Fake:
    """Fake Ollama: answers according to the question, with known durations."""

    def __init__(self, good=True, tok_s=40.0, no_think=False, fail_on=None):
        self.good, self.tok_s, self.no_think, self.fail_on, self.calls = good, tok_s, no_think, fail_on, []

    def json(self, path, body=None, delay=5, method=None):
        self.calls.append(body)
        if self.no_think and "think" in body:
            raise OllamaError("does not support thinking")
        question = body["messages"][-1]["content"]
        if self.fail_on and self.fail_on in question:
            raise OllamaError("Ollama s'est arrêté")
        duration = {
            "load_duration": 2_000_000_000,
            "eval_count": 200,
            "eval_duration": int(200 / self.tok_s * 1e9),
            "prompt_eval_count": 30,
            "prompt_eval_duration": 100_000_000,
        }

        def r(content="", calls=None):
            m = {"role": "assistant", "content": content}
            if calls:
                m["tool_calls"] = calls
            return dict({"message": m, "done": True}, **duration)

        if "texte d'environ 150 mots" in question:
            return r("La mer " * 100)
        if body.get("tools"):
            if "notes.md" in question:
                return (
                    r(
                        "",
                        [{"function": {"name": "lire", "arguments": {"chemin": "docs/notes.md"}}}]
                        if self.good
                        else None,
                    )
                    if self.good
                    else r("Voici le fichier.")
                )
            if "connexion" in question:
                return (
                    r("", [{"function": {"name": "chercher", "arguments": json.dumps({"motif": "connexion"})}}])
                    if self.good
                    else r("Je ne sais pas.")
                )
            if "dossier docs" in question:
                return (
                    r("", [{"function": {"name": "lister", "arguments": {"dossier": "docs"}}}])
                    if self.good
                    else r("Je ne peux pas.")
                )
            if "pytest" in question:
                return (
                    r("", [{"function": {"name": "executer", "arguments": {"commande": "pytest -q"}}}])
                    if self.good
                    else r("Lance-les toi-même.")
                )
            if "capitale" in question:
                return r("Paris.")
            return r("Très bien, merci !")
        replies = {
            "x[0] * 10": "13",
            "sum(i * i": "14",
            "[::-1]": "<think>je réfléchis</think>CBA",
            "range(2, 10, 3)": "3",
            "len({1, 2, 2, 3})": "3",
            'split("-")': "b",
            "10 // 3": "4",
            "i != 2": "[2, 6]",
            "ciel est bleu": "Le ciel est bleu parce que la lumière du soleil est diffusée par l'atmosphère de la Terre.",
            "3 conseils": "- Couche-toi à heure fixe\n- Évite les écrans le soir\n- Garde la chambre fraîche",
            "objet JSON": '```json\n{"ville": "Paris", "pays": "France"}\n```',
            "Traduis en français": "Le chat dort sur le canapé.",
            "Corrige les fautes": "Les enfants mangent des pommes.",
            "oui ou non": "Oui.",
            "exactement trois mots": "Mer bleue infinie",
            "4 fruits": "1. Pomme\n2. Poire\n3. Banane\n4. Cerise",
        }
        for key, reply in replies.items():
            if key in question:
                return r(reply if self.good else "je ne sais pas, peut-être 42 ou 7 ou autre chose")
        return r("?")


class Bench(unittest.TestCase):
    def test_perfect_model(self):
        m = bench.run(Fake(True, 40.0), "qwen3:8b", resume_machine="PC test")
        r = m["resultats"]
        self.assertEqual(
            (r["outils"]["points"], r["code"]["points"], r["francais"]["points"], r["consignes"]["points"]),
            (6, 8, 4, 4),
        )
        self.assertEqual(r["vitesse"]["tok_s"], 40.0)
        self.assertEqual(r["vitesse"]["charge_s"], 2.0)
        self.assertEqual(m["notes"], {"code": 10, "creatif": 10, "polyvalent": 10, "rapide": 8})
        self.assertTrue(m["complet"] and "erreur" not in m)
        self.assertIn("40 jetons/s", bench.summary(m))

    def test_bad_model(self):
        m = bench.run(Fake(False, 5.0), "petit")
        self.assertEqual(m["resultats"]["code"]["points"], 0)
        self.assertEqual(m["resultats"]["outils"]["points"], 2, "seules les deux questions sans outil sont réussies")
        details = m["resultats"]["outils"]["details"]
        self.assertEqual(
            [d["ok"] for d in details], [False, False, False, False, True, True], "le détail dit LESQUELLES ont échoué"
        )
        self.assertTrue(all(d["test"] for d in m["resultats"]["code"]["details"]))
        self.assertLessEqual(m["notes"]["rapide"], 2)
        self.assertLess(m["notes"]["polyvalent"], 4)

    def test_fast_model_without_tools_is_capped(self):
        m = bench.run(Fake(False, 120.0), "rapide-sans-outils")
        self.assertEqual(m["notes"]["rapide"], 4, "très rapide, mais inutilisable pour Lutin sans appel d'outils")

    def test_fast_mode_only_measures_speed(self):
        fake = Fake(True, 40.0)
        m = bench.run(fake, "m", rapide=True)
        self.assertEqual(list(m["resultats"]), ["vitesse"])
        self.assertFalse(m["complet"])
        self.assertEqual(list(m["notes"]), ["rapide"])
        self.assertEqual(len(fake.calls), 1)

    def test_model_refusing_think_is_retried_without_it(self):
        fake = Fake(True, no_think=True)
        m = bench.run(fake, "ancien")
        self.assertNotIn("erreur", m)
        self.assertEqual(m["resultats"]["code"]["points"], 8)
        self.assertTrue(all("think" not in c for c in fake.calls[1:]))

    def test_failure_midway_keeps_what_was_measured(self):
        m = bench.run(Fake(True, fail_on="ciel est bleu"), "tombe")
        self.assertIn("Français", m["erreur"])
        self.assertIn("vitesse", m["resultats"])
        self.assertIn("code", m["resultats"])
        self.assertNotIn("francais", m["resultats"])
        self.assertNotIn("polyvalent", m["notes"], "pas de note globale sur une mesure incomplète")

    def test_progression(self):
        seen = []
        bench.run(Fake(), "m", progression=lambda name, i, n: seen.append((name, i, n)))
        self.assertEqual(seen[0], ("Vitesse", 0, 5))
        self.assertEqual(seen[-1][1:], (4, 5))

    def test_no_model_code_is_executed(self):
        import inspect

        source = inspect.getsource(bench)
        for forbidden in ("exec(", "eval(", "subprocess", "os.system", "compile("):
            self.assertNotIn(forbidden, source)

    def test_pure_checks(self):
        self.assertTrue(bench.exact_reply("La valeur est 13", "13"))
        self.assertTrue(bench.exact_reply("```\n13\n```", "13"))
        self.assertFalse(bench.exact_reply("113", "13"))
        self.assertFalse(bench.exact_reply("13.5", "13"))
        self.assertFalse(bench.exact_reply("x" * 500 + " 13", "13"))
        self.assertTrue(bench.exact_reply("Le résultat est 14.", "14"), "un point final ne compte pas")
        self.assertTrue(
            bench.exact_reply("14" + chr(10) + chr(10) + "Explication : on additionne les carrés de 0 à 3.", "14"),
            "la valeur en première ligne, suivie d'une explication",
        )
        self.assertFalse(bench.exact_reply("Le résultat est 14.5", "14"))
        self.assertFalse(bench.exact_reply("Je pense à 140.", "14"))
        self.assertTrue(bench.exact_reply("[2, 6].", "[2, 6]"))
        self.assertTrue(bench.exact_reply("<think>peut-être 7</think>CBA", "cba"))
        self.assertTrue(bench.is_french("Le ciel est bleu parce que la lumière est diffusée dans l'air."))
        self.assertFalse(bench.is_french("The sky is blue because of the way light is scattered in the air."))
        self.assertTrue(bench.three_bullets("- a\n- b\n- c"))
        self.assertFalse(bench.three_bullets("Voici :\n- a\n- b\n- c\n- d"))
        self.assertFalse(bench.three_bullets("Intro\nSuite\n- a\n- b\n- c"))
        self.assertTrue(bench.valid_json('```json\n{"ville": "Paris", "pays": "France"}\n```'))
        self.assertFalse(bench.valid_json('Voici : {"ville": "Paris"}'))
        self.assertEqual([bench.grade_speed(x) for x in (3, 10, 20, 40, 100)], [2, 4, 6, 8, 10])

    def test_save_read_export(self):
        with tempfile.TemporaryDirectory() as t:
            f = Path(t) / "cache" / "bench.json"
            self.assertEqual(bench.read(f), {})
            m = bench.run(Fake(), "qwen3:8b", resume_machine="PC test")
            bench.save(f, m)
            bench.save(f, dict(m, modele="autre"))
            self.assertEqual(set(bench.read(f)), {"qwen3:8b", "autre"})
            f.write_text("{pas du json", encoding="utf-8")
            self.assertEqual(bench.read(f), {})
            exported = json.loads(bench.export(m))
            self.assertEqual((exported["modele"], exported["machine"]), ("qwen3:8b", "PC test"))
            self.assertNotIn(str(Path(t)), bench.export(m))


if __name__ == "__main__":
    unittest.main()
