"""Lutin's commands have an official ENGLISH name (lutin workspaces add, --no-models, lutin offline on…); the old French names are still accepted and lead to the same command."""

import argparse
import io
import unittest
from pathlib import Path
from contextlib import redirect_stderr, redirect_stdout

import context  # noqa: F401
from lutin import cli

GROUPED = True  # runs with other files in one process: group_runner.py (ADR 0014, stage 5)


def parse(*argv):
    return cli.parser().parse_args(list(argv))


def values_of(args):
    """The values read, without the command name typed (« restore » or « restaurer »): the rest must be identical."""
    return {k: v for k, v in vars(args).items() if k != "commande"}


class OfficialNames(unittest.TestCase):
    def test_each_english_command_has_old_name_as_alias(self):
        for english, french in cli.COMMAND_ALIASES.items():
            required = {
                "restore": ["f.zip"],
                "migrate": ["/x"],
                "import-project": ["/p"],
                "batch": ["Classe", "--output", "/o"],
                "batch-status": ["0123abcd"],
            }.get(english, [])  # these commands take an argument
            a, f = parse(english, *required), parse(french, *required)
            self.assertEqual(cli.COMMAND_ALIASES.get(a.commande, a.commande), french, english)
            self.assertEqual(cli.COMMAND_ALIASES.get(f.commande, f.commande), french, french)

    def test_commands_that_do_not_change(self):
        for name in ("setup", "serve", "update", "chat", "pin", "doctor", "bench", "colibri", "mcp", "zone"):
            self.assertEqual(parse(name).commande, name)

    def test_help_shows_english_names_first(self):
        output = io.StringIO()
        with redirect_stdout(output), self.assertRaises(SystemExit):
            cli.parser().parse_args(["--help"])
        text = output.getvalue()
        for english in (
            "workspaces",
            "offline",
            "models",
            "backup",
            "autostart",
            "engine-trial",
            "import-project",
            "migrate",
        ):
            self.assertIn(english, text)
        i = text.index("models (modeles)")
        self.assertGreater(i, 0, "l'ancien nom reste visible entre parenthèses")

    def test_the_summary_of_the_commands_is_aligned(self):
        """Each command of the general help has its text in one column, whatever the length of its name (V9)."""
        lines = cli.arguments.general_help().split("\n")
        starts = set()
        for command, _text in cli.HELP_COMMANDS:
            shown = cli.arguments._t(command) if '"' in command else command
            at = next(n for n, line in enumerate(lines) if line.startswith("  " + shown + " ") or line == "  " + shown)
            line = lines[at] if lines[at] != "  " + shown else lines[at + 1]
            text = line[2 + len(shown) :] if lines[at] != "  " + shown else line
            starts.add(len(line) - len(text.lstrip(" ")))
        self.assertEqual(len(starts), 1, starts)


class Actions(unittest.TestCase):
    def test_english_and_french_actions_give_same_internal_value(self):
        pairs = [
            (("workspaces", "add"), ("travaux", "ajouter")),
            (("workspaces", "list"), ("travaux", "lister")),
            (("workspaces", "remove"), ("travaux", "retirer")),
            (("workspaces", "active"), ("travaux", "actif")),
            (("models", "install"), ("modeles", "installer")),
            (("models", "update"), ("modeles", "maj")),
            (("devices", "revoke"), ("appareils", "revoquer")),
            (("offline", "on"), ("hors-ligne", "oui")),
            (("offline", "off"), ("hors-ligne", "non")),
            (("offline", "status"), ("hors-ligne", "etat")),
            (("colibri", "install"), ("colibri", "installer")),
            (("colibri", "start"), ("colibri", "demarrer")),
            (("colibri", "stop"), ("colibri", "arreter")),
            (("autostart", "remove"), ("demarrage-auto", "retirer")),
            (("mcp", "allow"), ("mcp", "autoriser")),
            (("mcp", "refresh"), ("mcp", "actualiser")),
        ]
        for en, fr in pairs:
            self.assertEqual(
                parse(*en).action if en[0] != "offline" else parse(*en).etat,
                parse(*fr).action if fr[0] != "hors-ligne" else parse(*fr).etat,
                str(en),
            )

    def test_a_config_set_by_hand_is_named_with_the_way_to_choose_another(self):
        from lutin.cli import config_note

        kept = str(Path("home") / "config" / "config.json")
        self.assertEqual(config_note({}, kept), "")
        self.assertEqual(config_note({"LUTIN_CONFIG": kept}, kept), "", "the value the command set itself")
        note = config_note({"LUTIN_CONFIG": "elsewhere.json"}, kept)
        self.assertIn("elsewhere.json", note)
        self.assertIn(kept, note)
        self.assertIn("LUTIN_HOME", note)

    def test_unknown_value_lists_english_choices(self):
        error = io.StringIO()
        with redirect_stderr(error), self.assertRaises(SystemExit):
            parse("workspaces", "supprimer-tout")
        self.assertIn("list,add,remove,active", error.getvalue())

    def test_level_network_is_the_reseau_level(self):
        self.assertEqual(parse("setup", "--level", "network").niveau, "reseau")
        self.assertEqual(parse("setup", "--niveau", "reseau").niveau, "reseau")
        self.assertIsNone(parse("setup").niveau)


class Options(unittest.TestCase):
    def test_english_and_french_options(self):
        en = parse(
            "setup",
            "--yes",
            "--level",
            "proxy",
            "--workspace",
            "/w",
            "--models-dir",
            "/m",
            "--no-models",
            "--no-ollama",
            "--listen",
            "0.0.0.0",
            "--language",
            "en",
            "--reconfigure",
        )
        fr = parse(
            "setup",
            "--oui",
            "--niveau",
            "proxy",
            "--travail",
            "/w",
            "--dossier-modeles",
            "/m",
            "--sans-modeles",
            "--sans-ollama",
            "--ecoute",
            "0.0.0.0",
            "--langue",
            "en",
            "--reconfigurer",
        )
        self.assertEqual(vars(en), vars(fr))
        self.assertTrue(en.oui and en.sans_modeles and en.sans_ollama and en.reconfigurer)
        self.assertEqual((en.travail, en.dossier_modeles, en.ecoute, en.langue), ("/w", "/m", "0.0.0.0", "en"))

    def test_serve_update_restore_and_the_others(self):
        self.assertEqual(
            values_of(parse("serve", "--no-browser", "--no-supervisor")),
            values_of(parse("serve", "--sans-navigateur", "--sans-superviseur")),
        )
        self.assertEqual(parse("update", "--models").modeles, parse("update", "--modeles").modeles)
        self.assertEqual(parse("update", "--rollback-to", "0.30.0").revenir_a, "0.30.0")
        self.assertEqual(
            values_of(parse("restore", "f.zip", "--yes", "--force")),
            values_of(parse("restaurer", "f.zip", "--oui", "--forcer")),
        )
        self.assertEqual(
            values_of(parse("migrate", "/x", "--all", "--overwrite", "--skills-dir", "/s", "--target", "t")),
            values_of(parse("reprendre", "/x", "--tout", "--ecraser", "--dossier-skills", "/s", "--cible", "t")),
        )
        self.assertEqual(
            values_of(parse("import-project", "/p", "--copy", "--to", "/c", "--name", "n")),
            values_of(parse("importer", "/p", "--copie", "--vers", "/c", "--nom", "n")),
        )
        self.assertEqual(
            values_of(
                parse("engine-trial", "--test-model", "--yes", "--no-tools", "--variant", "cpu", "--folder", "/d")
            ),
            values_of(
                parse("essai-moteur", "--modele-test", "--oui", "--sans-outils", "--variante", "cpu", "--dossier", "/d")
            ),
        )
        self.assertEqual(parse("bench-engines", "--mode", "deep", "--output", "o.json").mode, "approfondi")
        self.assertEqual(parse("models", "--advanced", "--engine", "llamacpp").moteur, "llamacpp")
        self.assertEqual(parse("colibri", "start", "--model", "/m").modele, "/m")
        self.assertEqual(parse("security", "--remote-admin", "on").admin_distance, "on")
        self.assertEqual(parse("bench", "--fast", "--engine", "llamacpp", "--export").exporter, True)

    def test_no_french_name_is_lost(self):
        """The old options still exist: a script from before 0.35 keeps working."""
        for argv in (
            ["setup", "--sans-modeles"],
            ["serve", "--sans-navigateur"],
            ["travaux", "ajouter", "/x"],
            ["hors-ligne", "oui"],
            ["modeles", "installer", "qwen3:8b"],
            ["mcp", "ajouter", "n", "cmd"],
        ):
            parse(*argv)


class Dispatch(unittest.TestCase):
    def test_english_name_runs_same_command(self):
        calls = []
        for argv in (["workspaces", "list"], ["travaux", "lister"]):
            args = cli.parser().parse_args(argv)
            name = cli.COMMAND_ALIASES.get(args.commande, args.commande)
            calls.append((name, args.action))
        self.assertEqual(calls[0], calls[1])
        self.assertEqual(calls[0][0], "travaux")

    def test_no_duplicate_option(self):
        """argparse refuses two identical options: building the parser is enough to check it; we also check that each command's help is shown."""
        parser = cli.parser()
        subparsers = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
        for name, p in subparsers.choices.items():
            output = io.StringIO()
            with redirect_stdout(output), self.assertRaises(SystemExit):
                p.parse_args(["--help"])
            self.assertIn("usage:", output.getvalue(), name)


if __name__ == "__main__":
    unittest.main()
