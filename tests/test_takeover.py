"""Taking back the data of another assistant: choice by category, nothing overwritten, safe archives, dangerous settings never taken back."""

import contextlib
import io
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-reprise-"))
for key, value in {
    "LUTIN_RACINE": str(_TEMP / "projet"),
    "LUTIN_DONNEES": str(_TEMP / "donnees"),
    "LUTIN_MEMOIRE": str(_TEMP / "memoire"),
    "LUTIN_SANS_DEMARRAGE": "1",
    "LUTIN_SANS_GARDE": "1",
    "OLLAMA_URL": "http://127.0.0.1:9",
}.items():
    os.environ.setdefault(key, value)
os.environ["LUTIN_CONFIG"] = str(_TEMP / "config" / "config.json")
for d in ("projet", "donnees", "memoire", "config"):
    (_TEMP / d).mkdir(exist_ok=True)
(_TEMP / "config" / "config.json").write_text(
    json.dumps(
        {
            "schema": 1,
            "installe": True,
            "emplacements": {"travail": str(_TEMP / "projet"), "travaux": [], "travail_actif": ""},
        }
    ),
    encoding="utf-8",
)

from lutin import cli, migrate, backup  # noqa: E402
from lutin import core as A  # noqa: E402


def conversation(ident, title="Une conversation", **extra):
    return dict(
        {
            "id": ident,
            "titre": title,
            "date": "2026-10-01T10:00:00",
            "maj": "2026-10-02T10:00:00.000",
            "resume": "",
            "messages": [{"role": "user", "content": "bonjour"}],
        },
        **extra,
    )


def old_assistant(base):
    """An assistant folder like the old one: donnees/, memoire/ and skills/ in the project folder, above it."""
    base = Path(base)
    project = base / "projet"
    assistant = project / "assistant"
    (assistant / "donnees" / "conversations").mkdir(parents=True)
    (assistant / "memoire").mkdir()
    (project / "skills").mkdir()
    c = assistant / "donnees" / "conversations"
    (c / "a1b2c3d4.json").write_text(
        json.dumps(conversation("a1b2c3d4", "Première", annulable={"fichiers": ["x"]}, travail="inconnu")),
        encoding="utf-8",
    )
    (c / "b2c3d4e5.json").write_text(json.dumps(conversation("b2c3d4e5", "Deuxième")), encoding="utf-8")
    (c / "b2c3d4e5.json.bak").write_text("{}", encoding="utf-8")
    (c / "cassee.json").write_text("{pas du json", encoding="utf-8")
    (c / "mauvais.json").write_text(json.dumps({"id": "../evil", "messages": []}), encoding="utf-8")
    (assistant / "donnees" / "reglages.json").write_text(
        json.dumps(
            {
                "modele": "huihui_ai/Qwen3.8-abliterated:27b",
                "num_ctx": 32768,
                "temperature": 0.7,
                "auto_ecriture": True,
                "auto_commandes": True,
                "avance": True,
                "tours_max": 20,
                "inconnu": 1,
            }
        ),
        encoding="utf-8",
    )
    (assistant / "memoire" / "CONTEXTE.md").write_text("# Mon contexte\nJe fais un jeu.\n", encoding="utf-8")
    (assistant / "memoire" / "MEMOIRE.md").write_text("# Notes\n- une note\n", encoding="utf-8")
    (project / "skills" / "univers.md").write_text("# Univers\n", encoding="utf-8")
    (project / "skills" / "regles.md").write_text("# Règles\n", encoding="utf-8")
    (project / "skills" / "pas-un-skill.txt").write_text("x", encoding="utf-8")
    return assistant


class Base(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.assistant = old_assistant(self.t.name)
        self.lutin = Path(self.t.name) / "lutin"
        self.folders = {
            "config": self.lutin / "config",
            "donnees": self.lutin / "donnees",
            "memoire": self.lutin / "memoire",
            "cache": self.lutin / "cache",
        }
        for d in self.folders.values():
            d.mkdir(parents=True)
        (self.folders["config"] / "config.json").write_text("{}", encoding="utf-8")
        self.work = Path(self.t.name) / "travail"
        self.work.mkdir()

    def tearDown(self):
        self.t.cleanup()

    def reprendre(self, source=None, choix=migrate.CATEGORIES, **kw):
        with migrate.open_source(source or self.assistant) as d:
            return migrate.import_all(
                d, self.folders, choix, racine_travail=self.work, workspaces=kw.pop("workspaces", ()), **kw
            )


class Detection(Base):
    def test_what_is_found(self):
        with migrate.open_source(self.assistant) as d:
            self.assertEqual(
                migrate.describe(d),
                {"conversations": 4, "memoire": ["CONTEXTE.md", "MEMOIRE.md"], "skills": 2, "reglages": True},
            )
            self.assertTrue(d["dossier_skills"].endswith("skills"))

    def test_one_can_give_the_data_folder_or_a_skills_folder(self):
        with migrate.open_source(self.assistant / "donnees") as d:
            self.assertEqual(migrate.describe(d)["conversations"], 4)
            self.assertEqual(migrate.describe(d)["skills"], 2, "les skills sont cherchés au-dessus de l'assistant")
        other = Path(self.t.name) / "mes-skills"
        other.mkdir()
        (other / "a.md").write_text("# a", encoding="utf-8")
        with migrate.open_source(self.assistant, str(other)) as d:
            self.assertEqual(migrate.describe(d)["skills"], 1)

    def test_nothing_to_take_back_or_bad_source(self):
        empty = Path(self.t.name) / "vide"
        empty.mkdir()
        with self.assertRaisesRegex(migrate.MigrationError, "Rien à reprendre"):
            migrate.open_source(empty).__enter__()
        with self.assertRaisesRegex(migrate.MigrationError, "n'existe pas"):
            migrate.open_source(Path(self.t.name) / "absent").__enter__()
        texte = Path(self.t.name) / "a.txt"
        texte.write_text("x", encoding="utf-8")
        with self.assertRaisesRegex(migrate.MigrationError, "archive .zip"):
            migrate.open_source(texte).__enter__()


class Import(Base):
    def test_take_back_everything(self):
        r = self.reprendre()
        self.assertEqual(r["conversations"], {"importees": 2, "deja_presentes": 0, "illisibles": 2})
        c = json.loads((self.folders["donnees"] / "conversations" / "a1b2c3d4.json").read_text(encoding="utf-8"))
        self.assertEqual(c["titre"], "Première")
        self.assertEqual(
            c["maj"],
            "2026-10-02T10:00:00.000",
            "les dates d'origine sont gardées : l'ordre des conversations ne change pas",
        )
        self.assertNotIn("annulable", c)
        self.assertNotIn("travail", c, "un dossier de travail inconnu ici est oublié")
        self.assertFalse((self.folders["donnees"] / "conversations" / "b2c3d4e5.json.bak").exists())
        self.assertEqual(sorted(p.name for p in (self.work / "skills").iterdir()), ["regles.md", "univers.md"])
        self.assertEqual(
            (self.folders["memoire"] / "CONTEXTE.md").read_text(encoding="utf-8"), "# Mon contexte\nJe fais un jeu.\n"
        )
        self.assertTrue(Path(r["sauvegarde"]).is_file())
        with zipfile.ZipFile(r["sauvegarde"]) as z:
            self.assertIn("manifeste.json", z.namelist())

    def test_a_known_work_folder_is_kept(self):
        (self.assistant / "donnees" / "conversations" / "a1b2c3d4.json").write_text(
            json.dumps(conversation("a1b2c3d4", travail="principal")), encoding="utf-8"
        )
        self.reprendre(choix=("conversations",), workspaces=("principal",))
        imported = self.folders["donnees"] / "conversations" / "a1b2c3d4.json"
        self.assertEqual(json.loads(imported.read_text(encoding="utf-8"))["travail"], "principal")

    def test_dangerous_settings_are_never_taken_back(self):
        r = self.reprendre(choix=("reglages",))
        settings = json.loads((self.folders["donnees"] / "reglages.json").read_text(encoding="utf-8"))
        self.assertEqual(settings, {"num_ctx": 32768, "temperature": 0.7, "tours_max": 20})
        self.assertEqual(sorted(r["reglages"]["laisses"]), ["auto_commandes", "auto_ecriture", "avance", "modele"])

    def test_existing_settings_are_completed_not_replaced(self):
        (self.folders["donnees"] / "reglages.json").write_text(
            json.dumps({"modele": "qwen3:8b", "web": False}), encoding="utf-8"
        )
        self.reprendre(choix=("reglages",))
        settings = json.loads((self.folders["donnees"] / "reglages.json").read_text(encoding="utf-8"))
        self.assertEqual((settings["modele"], settings["web"], settings["num_ctx"]), ("qwen3:8b", False, 32768))

    def test_only_what_is_chosen(self):
        r = self.reprendre(choix=("skills",))
        self.assertEqual(list(r), ["choix", "sauvegarde", "skills"])
        self.assertEqual(list(self.folders["donnees"].glob("conversations/*")), [])
        self.assertFalse((self.folders["memoire"] / "CONTEXTE.md").exists())
        with self.assertRaisesRegex(migrate.MigrationError, "Rien n'est choisi"):
            self.reprendre(choix=())

    def test_nothing_is_overwritten_without_saying(self):
        self.reprendre()
        (self.folders["donnees"] / "conversations" / "a1b2c3d4.json").write_text(
            json.dumps(conversation("a1b2c3d4", "Modifiée ici")), encoding="utf-8"
        )
        (self.work / "skills" / "univers.md").write_text("# Mon univers à moi", encoding="utf-8")
        (self.folders["memoire"] / "MEMOIRE.md").write_text("# Notes de Lutin\n- autre chose\n", encoding="utf-8")
        r = self.reprendre()
        self.assertEqual(r["conversations"]["deja_presentes"], 2)
        self.assertEqual(
            json.loads((self.folders["donnees"] / "conversations" / "a1b2c3d4.json").read_text(encoding="utf-8"))[
                "titre"
            ],
            "Modifiée ici",
        )
        self.assertEqual((self.work / "skills" / "univers.md").read_text(encoding="utf-8"), "# Mon univers à moi")
        self.assertEqual(len(r["memoire"]["a_cote"]), 1)
        self.assertEqual(
            (self.folders["memoire"] / "MEMOIRE.md").read_text(encoding="utf-8"), "# Notes de Lutin\n- autre chose\n"
        )
        self.assertTrue(any(p.name.startswith("MEMOIRE.importe-") for p in self.folders["memoire"].iterdir()))
        r = self.reprendre(ecraser=True)
        self.assertEqual(
            json.loads((self.folders["donnees"] / "conversations" / "a1b2c3d4.json").read_text(encoding="utf-8"))[
                "titre"
            ],
            "Première",
        )
        self.assertEqual((self.work / "skills" / "univers.md").read_text(encoding="utf-8"), "# Univers\n")

    def test_the_untouched_starting_memory_is_replaced_without_loss(self):
        from lutin import config as _config

        _config.prepare(self.folders)
        self.assertIn("Mémoire de Lutin", (self.folders["memoire"] / "MEMOIRE.md").read_text(encoding="utf-8"))
        r = self.reprendre(choix=("memoire",))
        self.assertEqual(sorted(r["memoire"]["posees"]), ["CONTEXTE.md", "MEMOIRE.md"])
        self.assertEqual(r["memoire"]["a_cote"], [])
        self.assertIn("Je fais un jeu", (self.folders["memoire"] / "CONTEXTE.md").read_text(encoding="utf-8"))

    def test_skills_refused_without_work_folder_and_dangerous_names(self):
        with (
            migrate.open_source(self.assistant) as d,
            self.assertRaisesRegex(migrate.MigrationError, "Pas de dossier de travail"),
        ):
            migrate.import_all(d, self.folders, ("skills",), racine_travail=None)
        self.assertEqual(migrate.RE_MD_NAME.match("../x.md"), None)
        self.assertEqual(migrate.RE_MD_NAME.match("a/b.md"), None)
        self.assertIsNotNone(migrate.RE_MD_NAME.match("mon skill-2.md"))


class Archives(Base):
    def test_a_lutin_backup_is_taken_back(self):
        self.reprendre(choix=("conversations", "memoire", "reglages"))
        archive = Path(self.t.name) / "sauvegarde.zip"
        backup.export({k: self.folders[k] for k in ("config", "donnees", "memoire")}, str(archive))
        elsewhere = Path(self.t.name) / "ailleurs"
        self.folders = {k: elsewhere / k for k in ("config", "donnees", "memoire", "cache")}
        for d in self.folders.values():
            d.mkdir(parents=True)
        (elsewhere / "config" / "config.json").write_text("{}", encoding="utf-8")
        with migrate.open_source(archive) as d:
            self.assertEqual(migrate.describe(d)["conversations"], 2)
            r = migrate.import_all(d, self.folders, ("conversations", "memoire"), racine_travail=self.work)
        self.assertEqual(r["conversations"]["importees"], 2)
        self.assertTrue((elsewhere / "memoire" / "MEMOIRE.md").is_file())

    def test_an_archive_leaving_its_folders_is_refused(self):
        mauvaise = Path(self.t.name) / "mauvaise.zip"
        with zipfile.ZipFile(mauvaise, "w") as z:
            z.writestr("donnees/conversations/a1b2c3d4.json", json.dumps(conversation("a1b2c3d4")))
            z.writestr("../evil.md", "x")
        with self.assertRaisesRegex(migrate.MigrationError, "sortirait"):
            migrate.open_source(mauvaise).__enter__()
        absolute = Path(self.t.name) / "absolue.zip"
        with zipfile.ZipFile(absolute, "w") as z:
            z.writestr("/etc/passwd", "x")
        with self.assertRaisesRegex(migrate.MigrationError, "sortirait"):
            migrate.open_source(absolute).__enter__()
        broken = Path(self.t.name) / "cassee.zip"
        broken.write_bytes(b"pas un zip")
        with self.assertRaisesRegex(migrate.MigrationError, "pas lisible"):
            migrate.open_source(broken).__enter__()


class EngineAndCommandLine(Base):
    def test_engine_functions(self):
        found = A.resume_detect(str(self.assistant))
        self.assertEqual((found["conversations"], found["skills"]), (4, 2))
        before = A.ROOT
        try:
            A.set_root(str(self.work))
            r = A.resume_import(str(self.assistant), ["skills", "conversations"])
        finally:
            A.set_root(str(before))
        self.assertEqual(len(r["skills"]["importes"]), 2)
        self.assertEqual(r["conversations"]["importees"], 2)
        self.assertTrue(any("Conversations" in line for line in r["resume"]))
        self.assertTrue((_TEMP / "donnees" / "conversations" / "a1b2c3d4.json").is_file())

    def run_cli(self, *argv, answer=None):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            if answer is None:
                code = cli.main(list(argv))
            else:
                args = cli.parser().parse_args(list(argv))
                code = cli.command_takeover(args, read_input=lambda prompt: answer)
        return code, output.getvalue()

    def test_command_line(self):
        with mock.patch.dict(os.environ, {"LUTIN_HOME": str(Path(self.t.name) / "home"), "LUTIN_LANGUE": "fr"}):
            os.environ.pop("LUTIN_CONFIG", None)
            code, output = self.run_cli("reprendre", str(self.assistant), "--skills")
            self.assertEqual(code, 2, "pas de dossier de travail : refusé avant d'écrire quoi que ce soit")
            self.assertEqual(list((Path(self.t.name) / "home").rglob("conversations/*.json")), [])
            self.assertEqual(self.run_cli("travaux", "ajouter", str(self.work))[0], 0)
            code, output = self.run_cli("reprendre", str(self.assistant), "--conversations", "--skills")
            self.assertEqual(code, 0, output)
            self.assertIn("Conversations : 2 reprises", output)
            self.assertIn("Skills : 2 repris", output)
            code, output = self.run_cli("reprendre", str(self.assistant), answer="3")
            self.assertEqual(code, 0, output)
            self.assertIn("déjà présents", output, "seuls les skills (3) ont été demandés : déjà là")
            self.assertNotIn("Conversations : ", output.split("Trouvé dans")[1].split("Skills : ")[-1])
            code, output = self.run_cli("reprendre", str(self.assistant), "--tout")
            self.assertEqual(code, 0, output)
            self.assertIn("Réglages : ", output)
            code, output = self.run_cli("reprendre", str(Path(self.t.name) / "absent"), "--tout")
            self.assertEqual(code, 2)
        with mock.patch.dict(os.environ, {"LUTIN_HOME": str(Path(self.t.name) / "home"), "LUTIN_LANGUE": "en"}):
            os.environ.pop("LUTIN_CONFIG", None)
            code, output = self.run_cli("reprendre", str(self.assistant), "--memoire")
            self.assertIn("Memory: ", output)
            self.assertIn("Before the import, Lutin's state was kept in", output)


class WhereIsTheData(Base):
    """The person can give the project folder, the assistant's, or donnees/, memoire/ or skills/ directly: the right place is found, and it is said."""

    # 4 .json files in the old folder: 2 conversations, one broken file, one with a forbidden identifier (the import sets it aside and says so)
    def count(self, path):
        with migrate.open_source(path) as d:
            return (
                len(d["conversations"]),
                [m.name for m in d["memoire"]],
                len(d["skills"]),
                bool(d["reglages"]),
                Path(d["dossier_utilise"]),
            )

    def test_the_assistant_folder(self):
        self.assertEqual(self.count(self.assistant)[:4], (4, ["CONTEXTE.md", "MEMOIRE.md"], 2, True))

    def test_the_project_folder_containing_it(self):
        r = self.count(self.assistant.parent)
        self.assertEqual(
            r[:4],
            (4, ["CONTEXTE.md", "MEMOIRE.md"], 2, True),
            "rien n'est raté parce qu'on a donné le dossier au-dessus",
        )
        self.assertEqual(r[4], self.assistant, "l'écran dit quel dossier a été retenu")

    def test_data_itself(self):
        r = self.count(self.assistant / "donnees")
        self.assertEqual(
            r[:3], (4, ["CONTEXTE.md", "MEMOIRE.md"], 2), "la mémoire et les skills voisins sont retrouvés aussi"
        )

    def test_memory_itself(self):
        r = self.count(self.assistant / "memoire")
        self.assertEqual(r[:3], (4, ["CONTEXTE.md", "MEMOIRE.md"], 2))

    def test_skills_themselves(self):
        r = self.count(self.assistant.parent / "skills")
        self.assertEqual(r[:3], (4, ["CONTEXTE.md", "MEMOIRE.md"], 2), "l'assistant voisin est retrouvé")

    def test_an_empty_folder_says_there_is_nothing(self):
        empty = Path(self.t.name) / "vide"
        empty.mkdir()
        with self.assertRaisesRegex(migrate.MigrationError, "Rien à reprendre"):
            self.count(empty)

    def test_a_folder_that_does_not_exist_gives_a_precise_sentence(self):
        with self.assertRaisesRegex(migrate.MigrationError, "n'existe pas"):
            self.count(Path(self.t.name) / "absent")

    def test_an_unfound_network_share_says_what_to_check(self):
        network = Path(chr(92) * 2 + "nas" + chr(92) + "partage")
        with (
            mock.patch.object(
                migrate.workspaces_module, "with_timeout", side_effect=[(True, False), (True, (False, False, False))]
            ),
            self.assertRaisesRegex(migrate.MigrationError, "réseau.*compte Windows"),
        ):
            self.count(network)


if __name__ == "__main__":
    unittest.main()
