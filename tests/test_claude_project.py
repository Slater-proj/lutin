"""A Claude project (CLAUDE.md, .claude/) as context: detection, imports, copy, model instructions, reminder, API and command line."""

import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import context  # noqa: F401

_TEMP = Path(tempfile.mkdtemp(prefix="lutin-claude-"))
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

from lutin import cli, config, claude_project  # noqa: E402
from lutin import core as A  # noqa: E402


def make_repo(root):
    """A « homelab » repo: CLAUDE.md with an import, a skill, commands (one in a subfolder), an agent, a rule, a heavy folder and a .git."""
    root = Path(root)
    (root / ".claude" / "skills" / "deploy").mkdir(parents=True)
    (root / ".claude" / "commands" / "infra").mkdir(parents=True)
    (root / ".claude" / "agents").mkdir(parents=True)
    (root / ".claude" / "rules").mkdir(parents=True)
    (root / "docs").mkdir()
    (root / "node_modules" / "x").mkdir(parents=True)
    (root / ".git").mkdir()
    (root / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (root / "CLAUDE.md").write_text(
        "# Homelab\nTout tourne sous Proxmox.\n@docs/reseau.md\n@../secret.md\n", encoding="utf-8"
    )
    (root / "docs" / "reseau.md").write_text("Le LAN est en 192.168.1.0/24.", encoding="utf-8")
    (_TEMP / "secret.md").write_text("MOT DE PASSE", encoding="utf-8")
    (root / ".claude" / "skills" / "deploy" / "SKILL.md").write_text(
        "---\nname: deploiement\ndescription: >\n  Déployer un service\n  sur le cluster\n---\nÉtapes...\n",
        encoding="utf-8",
    )
    (root / ".claude" / "commands" / "sauvegarde.md").write_text(
        "---\ndescription: Lancer la sauvegarde\n---\nFais la sauvegarde de $ARGUMENTS", encoding="utf-8"
    )
    (root / ".claude" / "commands" / "infra" / "dns.md").write_text("# Mettre à jour le DNS\n", encoding="utf-8")
    (root / ".claude" / "agents" / "revue.md").write_text(
        "---\nname: revue\ndescription: Relit les changements\n---\n", encoding="utf-8"
    )
    (root / ".claude" / "rules" / "style.md").write_text("Pas de tabulations.", encoding="utf-8")
    (root / "node_modules" / "x" / "gros.js").write_text("x" * 1000, encoding="utf-8")
    return root


class Detection(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.depot = make_repo(Path(self.t.name) / "homelab")

    def tearDown(self):
        self.t.cleanup()

    def test_markdown_front_matter(self):
        self.assertEqual(
            claude_project.frontmatter('---\nname: a\ndescription: "Un texte"\n---\ncorps'),
            {"name": "a", "description": "Un texte"},
        )
        self.assertEqual(
            claude_project.frontmatter("---\ndescription: >\n  deux\n  lignes\n---\n")["description"], "deux lignes"
        )
        self.assertEqual(claude_project.frontmatter("pas d'en-tête"), {})
        self.assertEqual(claude_project.frontmatter("---\nnon refermé"), {"non refermé": ""} if False else {})

    def test_detects_everything_useful(self):
        d = claude_project.detect(self.depot)
        self.assertEqual(d["contexte"], ["CLAUDE.md"])
        self.assertEqual(
            [(s["nom"], s["description"], s["chemin"]) for s in d["skills"]],
            [("deploiement", "Déployer un service sur le cluster", ".claude/skills/deploy/SKILL.md")],
        )
        self.assertEqual(
            {c["nom"]: c["description"] for c in d["commandes"]},
            {"sauvegarde": "Lancer la sauvegarde", "infra:dns": "Mettre à jour le DNS"},
        )
        self.assertEqual([a["nom"] for a in d["agents"]], ["revue"])
        self.assertEqual(d["regles"], [".claude/rules/style.md"])
        self.assertEqual(claude_project.summary(d), "CLAUDE.md, 1 skill(s), 2 commande(s), 1 agent(s), 1 règle(s)")

    def test_ordinary_folder_is_not_a_claude_project(self):
        empty = Path(self.t.name) / "vide"
        empty.mkdir()
        self.assertTrue(claude_project.is_empty(claude_project.detect(empty)))
        self.assertTrue(claude_project.is_empty(claude_project.detect(Path(self.t.name) / "absent")))
        self.assertEqual(claude_project.prompt_block(empty), "")

    def test_imports_stay_in_project(self):
        text = claude_project.context_text(self.depot)
        self.assertIn("Tout tourne sous Proxmox.", text)
        self.assertIn("[docs/reseau.md]\nLe LAN est en 192.168.1.0/24.", text)
        self.assertNotIn("MOT DE PASSE", text, "un import qui sort du projet est ignoré")
        self.assertLessEqual(len(claude_project.context_text(self.depot, 40)), 40)

    def test_instruction_block_in_both_languages(self):
        fr = claude_project.prompt_block(self.depot)
        self.assertIn("# PROJET CLAUDE", fr)
        self.assertIn(".claude/skills/deploy/SKILL.md (deploiement) : Déployer un service sur le cluster", fr)
        self.assertIn("(infra:dns)", fr)
        with mock.patch.dict(os.environ, {"LUTIN_LANGUE": "en"}):
            en = claude_project.prompt_block(self.depot)
        self.assertIn("# CLAUDE PROJECT", en)
        self.assertIn("## Commands (.claude/commands)", en)
        self.assertNotIn("PROJET CLAUDE", en)


class Commands(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.depot = make_repo(Path(self.t.name) / "homelab")
        c = self.depot / ".claude" / "commands"
        (c / "dire.md").write_text(
            "---\ndescription: Dire bonjour\n---\nDis bonjour à $1 puis à $2. Tout : $ARGUMENTS. Troisième : [$3]\n",
            encoding="utf-8",
        )
        (c / "etat.md").write_text("Fais le point.\n!git status\nPuis résume.", encoding="utf-8")

    def tearDown(self):
        self.t.cleanup()

    def test_arguments_replace_ARGUMENTS_and_numbers(self):
        self.assertEqual(
            claude_project.command(self.depot, "dire", "Alice Bob"),
            "Dis bonjour à Alice puis à Bob. Tout : Alice Bob. Troisième : []",
        )
        self.assertEqual(claude_project.command(self.depot, "dire"), "Dis bonjour à  puis à . Tout : . Troisième : []")
        self.assertEqual(
            claude_project.command(self.depot, "sauvegarde", "x"),
            "Fais la sauvegarde de x",
            "l'en-tête n'est jamais envoyé",
        )

    def test_command_in_subfolder_and_unknown(self):
        self.assertEqual(claude_project.command(self.depot, "infra:dns"), "# Mettre à jour le DNS")
        for bad in ("inconnue", "../../CLAUDE", "", "infra/dns"):
            with self.assertRaisesRegex(ValueError, "inconnue"):
                claude_project.command(self.depot, bad)

    def test_command_lines_are_not_run_and_it_says_so(self):
        text = claude_project.command(self.depot, "etat")
        self.assertIn("!git status", text)
        self.assertIn("ne sont pas exécutées toutes seules", text)
        with mock.patch.dict(os.environ, {"LUTIN_LANGUE": "en"}):
            self.assertIn("are not run on their own", claude_project.command(self.depot, "etat"))
        self.assertNotIn("ne sont pas exécutées", claude_project.command(self.depot, "dire", "a b"))


class Copy(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.depot = make_repo(Path(self.t.name) / "homelab")

    def tearDown(self):
        self.t.cleanup()

    def test_copy_keeps_history_and_skips_heavy_folders(self):
        dest = Path(self.t.name) / "copie"
        claude_project.copy(self.depot, dest)
        self.assertTrue((dest / "CLAUDE.md").is_file())
        self.assertTrue((dest / ".claude" / "skills" / "deploy" / "SKILL.md").is_file())
        self.assertTrue((dest / ".git" / "HEAD").is_file())
        self.assertFalse((dest / "node_modules").exists())
        self.assertTrue((self.depot / "node_modules" / "x" / "gros.js").is_file(), "l'original n'est pas touché")

    def test_clear_refusals(self):
        base = Path(self.t.name)
        (base / "plein").mkdir()
        (base / "plein" / "a.txt").write_text("a", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "pas vide"):
            claude_project.copy(self.depot, base / "plein")
        with self.assertRaisesRegex(ValueError, "dans le projet"):
            claude_project.copy(self.depot, self.depot / "sous" / "copie")
        with self.assertRaisesRegex(ValueError, "dans le projet"):
            claude_project.copy(self.depot, base)
        with self.assertRaisesRegex(ValueError, "n'existe pas"):
            claude_project.copy(base / "absent", base / "x")
        with (
            mock.patch.object(claude_project, "COPY_MAX_BYTES", 100),
            self.assertRaisesRegex(ValueError, "trop gros"),
        ):
            claude_project.copy(self.depot, base / "gros")
        self.assertFalse((base / "gros").exists())


class InEngine(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.depot = make_repo(Path(self.t.name) / "homelab")
        self.before = A.ROOT
        A.set_root(str(self.depot))

    def tearDown(self):
        A.set_root(str(self.before))
        self.t.cleanup()

    def test_model_instructions_contain_project(self):
        instructions = A.system_instructions(A.settings())
        self.assertIn("# PROJET CLAUDE", instructions)
        self.assertIn("Tout tourne sous Proxmox.", instructions)
        self.assertIn("Déployer un service sur le cluster", instructions)

    def test_recall_searches_claude_md_and_claude_folder(self):
        base = (
            self.depot.resolve()
        )  # Windows: the temporary folder can be written with a short (RUNNER~1) or a long name
        names = {p.resolve().relative_to(base).as_posix() for p in A.recall_sources() if base in p.resolve().parents}
        self.assertTrue(
            {"CLAUDE.md", ".claude/skills/deploy/SKILL.md", ".claude/commands/sauvegarde.md", ".claude/rules/style.md"}
            <= names,
            names,
        )

    def test_model_can_read_project_skill(self):
        self.assertIn("Étapes...", A.read_tool(".claude/skills/deploy/SKILL.md"))

    def test_import_in_place_then_copy_by_api(self):
        other = make_repo(Path(self.t.name) / "autre")
        r = A.import_claude_project(str(other), "ici")
        self.assertEqual((r["mode"], r["actif"], Path(r["chemin"]).resolve()), ("ici", True, other.resolve()))
        self.assertEqual(Path(A.ROOT).resolve(), other.resolve())
        self.assertIn("1 skill(s)", r["resume"])
        copied = Path(self.t.name) / "ma-copie"
        r = A.import_claude_project(str(self.depot), "copie", str(copied), "Copie du homelab")
        self.assertEqual(Path(r["chemin"]).resolve(), copied.resolve())
        self.assertTrue((copied / "CLAUDE.md").is_file())
        self.assertIn("Copie du homelab", [t["nom"] for t in r["travaux"]["liste"]])
        self.assertEqual(Path(A.ROOT).resolve(), copied.resolve(), "le dossier copié devient le dossier actif")

    def test_api_refusals(self):
        with self.assertRaisesRegex(ValueError, "n'existe pas"):
            A.import_claude_project(str(Path(self.t.name) / "absent"), "ici")
        ordinary = Path(self.t.name) / "ordinaire"
        ordinary.mkdir()
        with self.assertRaisesRegex(ValueError, "pas un projet Claude"):
            A.import_claude_project(str(ordinary), "ici")
        with self.assertRaisesRegex(ValueError, "Mode inconnu"):
            A.import_claude_project(str(self.depot), "fusion")


class CommandLine(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"LUTIN_HOME": str(Path(self.t.name) / "home"), "LUTIN_LANGUE": "fr"})
        self.env.start()
        os.environ.pop("LUTIN_CONFIG", None)
        self.depot = make_repo(Path(self.t.name) / "homelab")

    def tearDown(self):
        self.env.stop()
        self.t.cleanup()

    def run_cli(self, *argv, reply=None):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            if reply is None:
                code = cli.main(list(argv))
            else:
                args = cli.parser().parse_args(list(argv))
                code = cli.command_import(args, read_input=lambda prompt: reply)
        return code, output.getvalue()

    def works(self):
        return config.load(config.folders())["emplacements"]["travaux"]

    def test_copy_requested(self):
        dest = Path(self.t.name) / "copie"
        code, output = self.run_cli("importer", str(self.depot), "--copie", "--vers", str(dest))
        self.assertEqual(code, 0, output)
        self.assertIn("Trouvé dans", output)
        self.assertIn("1 skill(s)", output)
        self.assertTrue((dest / "CLAUDE.md").is_file())
        self.assertEqual([Path(t["chemin"]).resolve() for t in self.works()], [dest.resolve()])

    def test_in_place_requested(self):
        code, output = self.run_cli("importer", str(self.depot), "--ici", "--nom", "Homelab")
        self.assertEqual(code, 0, output)
        self.assertEqual(
            [(t["nom"], Path(t["chemin"]).resolve()) for t in self.works()], [("Homelab", self.depot.resolve())]
        )

    def test_question_asked_and_copy_by_default(self):
        dest = Path(self.t.name) / "copie2"
        code, output = self.run_cli("importer", str(self.depot), "--vers", str(dest), reply="")
        self.assertEqual(code, 0, output)
        self.assertIn("[conseillé]", output)
        self.assertTrue((dest / "CLAUDE.md").is_file(), "sans réponse : la copie, qui ne touche pas à l'original")
        code, output = self.run_cli("importer", str(self.depot), reply="2")
        self.assertEqual(code, 0, output)
        self.assertIn(self.depot.resolve(), [Path(t["chemin"]).resolve() for t in self.works()])

    def test_errors(self):
        self.assertEqual(self.run_cli("importer", str(Path(self.t.name) / "absent"), "--ici")[0], 2)
        ordinary = Path(self.t.name) / "ordinaire"
        ordinary.mkdir()
        code, output = self.run_cli("importer", str(ordinary), "--ici")
        self.assertEqual(code, 2)
        self.assertIn("pas un projet Claude", output)
        self.assertEqual(self.works(), [])
        with mock.patch.dict(os.environ, {"LUTIN_LANGUE": "en"}):
            code, output = self.run_cli("importer", str(ordinary), "--ici")
        self.assertIn("is not a Claude project", output)


if __name__ == "__main__":
    unittest.main()
