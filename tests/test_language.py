"""French / English language: detection, setting, translation, and above all COMPLETENESS (each text in the code has its translation)."""

import ast
import contextlib
import io
import json
import os
import re
import socket
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

import context  # noqa: F401
from lutin import model_catalog, cli, config, i18n, standalone_pages

SRC = Path(__file__).resolve().parent.parent / "src" / "lutin"
VARIABLE = re.compile(r"\{[^{}]*\}")


class Detection(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.config = Path(self.t.name) / "config.json"
        self.env = mock.patch.dict(os.environ, {"LUTIN_CONFIG": str(self.config)})
        self.env.start()
        os.environ.pop("LUTIN_LANGUE", None)

    def tearDown(self):
        self.env.stop()
        self.t.cleanup()

    def avec_systeme(self, **variables):
        env = dict.fromkeys(("LC_ALL", "LC_MESSAGES", "LANGUAGE", "LANG"), "")
        env.update(variables)
        return mock.patch.dict(os.environ, env)

    def test_system_language(self):
        for valeur, attendu in (
            ("fr_FR.UTF-8", "fr"),
            ("fr", "fr"),
            ("FR_CA", "fr"),
            ("en_US.UTF-8", "en"),
            ("de_DE", "en"),
            ("es_ES", "en"),
        ):
            with self.avec_systeme(LANG=valeur):
                self.assertEqual(i18n.system_language(), attendu, valeur)

    def test_c_and_posix_say_nothing_falls_back_to_real_system(self):
        with self.avec_systeme(LANG="C"):
            self.assertIn(i18n.system_language(), ("fr", "en"))
        with self.avec_systeme(LC_ALL="fr_FR.UTF-8", LANG="en_US"):
            self.assertEqual(i18n.system_language(), "fr", "LC_ALL l'emporte sur LANG")

    def test_priority_variable_then_config_then_system(self):
        with self.avec_systeme(LANG="en_US"):
            self.assertEqual(i18n.language(), "en")
            self.config.write_text(json.dumps({"langue": "fr"}), encoding="utf-8")
            self.assertEqual(i18n.language(), "fr", "le réglage l'emporte sur le système")
            with mock.patch.dict(os.environ, {"LUTIN_LANGUE": "en"}):
                self.assertEqual(i18n.language(), "en", "la variable l'emporte sur le réglage")
            with mock.patch.dict(os.environ, {"LUTIN_LANGUE": "klingon"}):
                self.assertEqual(i18n.language(), "fr", "une valeur inconnue est ignorée")

    def test_unreadable_or_invalid_setting(self):
        with self.avec_systeme(LANG="fr_FR"):
            for contenu in ("{pas du json", '{"langue": "xx"}', '{"langue": 5}', "[]"):
                self.config.write_text(contenu, encoding="utf-8")
                self.assertEqual(i18n.language(), "fr", contenu)

    def test_set_and_auto(self):
        with self.avec_systeme(LANG="fr_FR"):
            self.config.write_text(json.dumps({"installe": True}), encoding="utf-8")
            self.assertEqual(i18n.save_language("en"), "en")
            self.assertEqual(
                json.loads(self.config.read_text(encoding="utf-8")),
                {"installe": True, "langue": "en"},
                "le reste de la configuration est gardé",
            )
            self.assertEqual(i18n.save_language("auto"), "fr", "auto : on suit le système")
            self.assertIsNone(json.loads(self.config.read_text(encoding="utf-8"))["langue"])
            with self.assertRaises(ValueError):
                i18n.save_language("klingon")

    def test_config_held_briefly_never_replaced_by_language_alone(self):
        """On Windows, config.json is badly read for a moment when another program holds it (antivirus, or config.save replacing it: seen in CI,
        6dfc47f). definir then read {} and rewrote config.json with the language alone: folders, port and the rest lost. It reads again a bit later,
        and if the file stays unreadable it fails without touching it."""
        with self.avec_systeme(LANG="fr_FR"):
            self.config.write_text(json.dumps({"installe": True, "port": 8123}), encoding="utf-8")
            vrai, refus = Path.read_text, []

            def tenu(fois):
                def lire(path, *a, **k):
                    if path.name == "config.json" and len(refus) < fois:
                        refus.append(path)
                        raise PermissionError(13, "Access is denied", str(path))
                    return vrai(path, *a, **k)

                return lire

            with mock.patch.object(Path, "read_text", tenu(2)):
                self.assertEqual(i18n.save_language("en"), "en")
            self.assertEqual(
                json.loads(self.config.read_text(encoding="utf-8")),
                {"installe": True, "port": 8123, "langue": "en"},
                "relu un instant plus tard : rien de perdu",
            )
            refus.clear()
            with (
                mock.patch.object(Path, "read_text", tenu(1000)),
                mock.patch.object(config.time, "sleep", lambda s: None),
                self.assertRaises(OSError),
            ):
                i18n.save_language("fr")
            self.assertEqual(
                json.loads(self.config.read_text(encoding="utf-8")),
                {"installe": True, "port": 8123, "langue": "en"},
                "toujours illisible : le fichier n'est pas touché",
            )


class Traduction(unittest.TestCase):
    def en(self):
        return mock.patch.dict(os.environ, {"LUTIN_LANGUE": "en"})

    def test_french_passes_through_as_is(self):
        self.assertEqual(i18n.t("Rien n'a été changé."), "Rien n'a été changé.")
        self.assertEqual(i18n.translate("Lutin est déjà à jour (1.0)."), "Lutin est déjà à jour (1.0).")

    def test_exact_translation_and_french_fallback(self):
        with self.en():
            self.assertEqual(i18n.t("Rien n'a été changé."), "Nothing was changed.")
            self.assertEqual(
                i18n.t("Un texte que personne n'a traduit."),
                "Un texte que personne n'a traduit.",
                "sans traduction : le français, jamais d'erreur",
            )

    def test_template_recognised_in_already_formatted_message(self):
        with self.en():
            self.assertEqual(i18n.translate("Lutin est déjà à jour (1.2.3)."), "Lutin is already up to date (1.2.3).")
            self.assertEqual(
                i18n.translate(
                    "Mode hors ligne strict : impossible de télécharger un modèle. Désactive-le pour continuer (lutin offline off)."
                ),
                "Strict offline mode: unable to download a model. Turn it off to continue (lutin offline off).",
            )
            self.assertEqual(
                i18n.translate("Une phrase que personne n'a prévue (3)."),
                "Une phrase que personne n'a prévue (3).",
                "sans gabarit : inchangé",
            )

    def test_template_numeric_formats_do_not_break(self):
        with self.en():
            self.assertEqual(
                i18n.translate("\nÀ télécharger : 18.5 Go (qwen3.8:27b). Espace libre : 400.0 Go."),
                "\nTo download: 18.5 GB (qwen3.8:27b). Free space: 400.0 GB.",
            )

    def test_a_plural_agrees_with_its_number(self):
        document, held = "{} document(s) traité(s), {} en erreur.", "« {} » contient {} caractère(s) invisible(s) :"
        with mock.patch.dict(os.environ, {"LUTIN_LANGUE": "fr"}):
            for count, expected in ((0, "0 document traité"), (1, "1 document traité"), (2, "2 documents traités")):
                self.assertEqual(i18n.t(document).format(count, 3), expected + ", 3 en erreur.")
            self.assertEqual(i18n.t(document).format("1 234", 1), "1 234 documents traités, 1 en erreur.")
            # What is put in the text stays as it is, and a text without a number says both.
            self.assertEqual(i18n.t(held).format("note(s).md", 1), "« note(s).md » contient 1 caractère invisible :")
            self.assertEqual(i18n.counted("fichier(s) {}").format("a.md"), "fichier(s) a.md")
            self.assertEqual(i18n.t("{} morceau(x), http(s)://{n:.1f}").format(2, n=1.25), "2 morceaux, http(s)://1,2")
        with mock.patch.dict(os.environ, {"LUTIN_LANGUE": "en"}):
            for count, expected in ((0, "0 documents"), (1, "1 document"), (2, "2 documents")):
                self.assertEqual(i18n.t(document).format(count, 3), expected + " processed, 3 with errors.")

    def test_a_number_has_the_mark_of_its_language(self):
        text = "✔ {} : {} fichier(s), {:.1f} Mo avant compression."
        for code, expected in (("fr", "1 fichier, 2,3 Mo"), ("en", "1 file, 2.3 MB")):
            with mock.patch.dict(os.environ, {"LUTIN_LANGUE": code}):
                said = i18n.t(text).format("v1.2.zip", 1, 2.345)
                self.assertIn(expected, said)
                self.assertIn("v1.2.zip", said, "a name or a version keeps its points")

    def test_an_error_of_the_network_is_said_in_plain_words(self):
        refused = urllib.error.URLError(ConnectionRefusedError(10061, "No connection could be made"))
        found = urllib.error.HTTPError("http://x", 404, "Not Found", None, None)
        for error, expected in (
            (refused, "la connexion est refusée"),
            (urllib.error.URLError(socket.gaierror(11001, "getaddrinfo failed")), "pas de connexion à Internet"),
            (TimeoutError("timed out"), "pas de réponse à temps"),
            (ConnectionResetError(10054, "reset"), "la connexion a été coupée"),
            (found, "HTTP Error 404: Not Found"),
            (urllib.error.URLError("unknown url type"), "unknown url type"),
            (FileNotFoundError(2, "No such file", "a.txt"), "a.txt"),
        ):
            with mock.patch.dict(os.environ, {"LUTIN_LANGUE": "fr"}):
                said = i18n.t("GitHub ne répond pas : {}").format(error)
            self.assertIn(expected, said)
            self.assertNotIn("urlopen", said)
        found.close()

    def test_a_message_already_agreed_is_still_translated(self):
        with mock.patch.dict(os.environ, {"LUTIN_LANGUE": "en"}):
            for said, expected in (
                ("1 document traité, 0 en erreur.", "1 document processed, 0 with errors."),
                ("2 documents traités, 0 en erreur.", "2 documents processed, 0 with errors."),
                ("2 document(s) traité(s), 0 en erreur.", "2 documents processed, 0 with errors."),
            ):
                self.assertEqual(i18n.translate(said), expected)

    def test_any_text_never_mistaken_for_template(self):
        with self.en():
            for texte in (
                "Bonjour, voici ma réponse de modèle.",
                "def f(x): return x",
                "{} libres",
                "Écrire",
                "",
                "x" * 5000,
            ):
                self.assertEqual(i18n.translate(texte), texte)
            self.assertEqual(i18n.translate(None), None)
            self.assertEqual(i18n.translate(5), 5)

    def test_complete_translation_of_engine_messages(self):
        from lutin import core as A

        with self.en():
            (
                self.assertEqual(
                    A.translate_json(
                        {
                            "erreur": "Nom de modèle invalide.",
                            "titre": "Ma conversation",
                            "messages": [{"content": "Nom de modèle invalide."}],
                        }
                    ),
                    {
                        "erreur": "Invalid model name.",
                        "titre": "Ma conversation",
                        "messages": [{"content": "Nom de modèle invalide."}],
                    },
                ),
                "le contenu des conversations n'est jamais traduit",
            )
            self.assertEqual(
                A.translate_event({"type": "info", "texte": "Accord automatique : Modifier docs/a.txt"})["texte"],
                "Automatic approval: Modify docs/a.txt",
            )
            self.assertEqual(
                A.translate_event({"type": "texte", "texte": "Nom de modèle invalide."})["texte"],
                "Nom de modèle invalide.",
                "le texte du modèle n'est jamais traduit",
            )
            sante = A.assess_health(
                {"ram": {"total": 8 * 1024**3, "libre": 1 * 1024**3, "engagement_libre": 3 * 1024**3}}, A.settings()
            )
            ram = A.translate_json(sante)["items"][0]
            self.assertEqual((ram["nom"], ram["valeur"]), ("Memory (RAM)", "1.0 GB free of 8.0 GB"))
        self.assertEqual(
            A.translate_json({"erreur": "Nom de modèle invalide."}),
            {"erreur": "Nom de modèle invalide."},
            "en français : rien ne change",
        )


class Completude(unittest.TestCase):
    """The most useful guarantee: we can no longer add a French text without its translation."""

    @classmethod
    def setUpClass(cls):
        cls.dico = json.loads((SRC / "langues" / "messages.en.json").read_text(encoding="utf-8"))

    def textes_enveloppes(self):
        sortie = []
        for f in sorted(SRC.rglob("*.py")):  # packages too (agent is a package)
            arbre = ast.parse(f.read_text(encoding="utf-8"))
            sortie.extend(
                (f.name, n.lineno, n.args[0].value)
                for n in ast.walk(arbre)
                if (
                    isinstance(n, ast.Call)
                    and isinstance(n.func, ast.Name)
                    and n.func.id in ("_t", "t")
                    and n.args
                    and isinstance(n.args[0], ast.Constant)
                    and isinstance(n.args[0].value, str)
                )
            )
        return sortie

    def test_each_wrapped_text_has_its_translation(self):
        manquants = [(f, ligne, t[:70]) for f, ligne, t in self.textes_enveloppes() if t not in self.dico]
        self.assertEqual(manquants, [], "textes passés à _t(...) sans traduction dans langues/messages.en.json")
        self.assertGreater(len(self.textes_enveloppes()), 200)

    def test_every_optional_plural_agrees(self):
        """« 3 fichier(s) » is never shown: such a text goes through `t` or `counted`, which make it agree."""
        plural, left = re.compile(r"(?<!http)(?<=[^\W\d_])\([sx]\)"), []
        for path in sorted(SRC.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            agreed = {
                id(node.args[0])
                for node in ast.walk(tree)
                if isinstance(node, ast.Call) and node.args and getattr(node.func, "id", "") in ("_t", "t", "counted")
            } | {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}  # a docstring
            left += [
                f"{path.name}:{node.lineno}"
                for node in ast.walk(tree)
                if isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and plural.search(node.value)
                and id(node) not in agreed
            ]
        self.assertEqual(left, [])

    def test_events_shown_to_the_user_are_wrapped_in_t(self):
        """An `info`, `etat` or `erreur` event of the agent carries a text for the user: written bare, it would stay French."""
        bare = []
        for f in sorted((SRC / "agent").rglob("*.py")):
            for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                if not isinstance(n, ast.Dict):
                    continue
                entries = {k.value: v for k, v in zip(n.keys, n.values, strict=True) if isinstance(k, ast.Constant)}
                kind = entries.get("type")
                if not (isinstance(kind, ast.Constant) and kind.value in ("info", "etat", "erreur")):
                    continue
                texte = entries.get("texte")
                if isinstance(texte, ast.Constant | ast.JoinedStr) or (
                    isinstance(texte, ast.Call)
                    and isinstance(texte.func, ast.Attribute)
                    and isinstance(texte.func.value, ast.Constant)
                ):
                    bare.append((f.name, n.lineno))
        self.assertEqual(bare, [], "texts of agent events written without _t(...)")

    def test_translations_keep_variables_and_spaces(self):
        for fr, en in self.dico.items():
            self.assertEqual(len(VARIABLE.findall(fr)), len(VARIABLE.findall(en)), fr)
            self.assertEqual(
                (len(fr) - len(fr.lstrip()), len(fr) - len(fr.rstrip())),
                (len(en) - len(en.lstrip()), len(en) - len(en.rstrip())),
                repr(fr),
            )
            self.assertTrue(en.strip(), fr)

    def test_catalogue_is_fully_translated(self):
        for m in model_catalog.load()["modeles"]:
            for champ in ("nom", "phrase", "avertissement", "licence_note"):
                if m.get(champ):
                    self.assertIn(m[champ], self.dico, "{} : {}".format(m["id"], champ))
        for titre, detail in model_catalog.LABELS.values():
            self.assertIn(titre, self.dico)
            self.assertIn(detail, self.dico)

    def test_module_level_constants_are_translated(self):
        from lutin import terminal_chat, setup_wizard

        for texte in (
            cli.HELP_GENERAL,
            terminal_chat.HELP,
            setup_wizard.WARNING_NETWORK,
            setup_wizard.WARNING_PROXY,
            *standalone_pages.LOGIN_PAGE_TEXTS,
        ):
            self.assertIn(texte, self.dico, texte[:60])
        for _, titre, detail in setup_wizard.LEVELS_TEXT.values():
            self.assertIn(titre, self.dico)
            self.assertIn(detail, self.dico)
        for command, text in cli.HELP_COMMANDS:  # each line of the general help, and the argument of `run`
            self.assertIn(text, self.dico, text[:60])
            if '"' in command:
                self.assertIn(command, self.dico)

    def test_no_orphan_or_identical_translation(self):
        identiques = [
            fr
            for fr, en in self.dico.items()
            if fr == en
            and fr
            not in (
                "Code",
                "Images",
                "{} skill(s)",
                "{} agent(s)",
                "Skills (.claude/skills)",
                "Agents (.claude/agents)",
                " — « ",
                "Page {}",
                "Checkpoint",
                "Documentation",
                "🎯 Mission",
                "Mission",
            )
        ]  # two words spelled the same in both languages
        self.assertEqual(identiques, [], "une « traduction » identique au français est un oubli")


class QuestionALInstallation(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"LC_ALL": "", "LC_MESSAGES": "", "LANGUAGE": "", "LANG": "fr_FR.UTF-8"})
        self.env.start()
        os.environ.pop("LUTIN_LANGUE", None)
        i18n.force(None)

    def tearDown(self):
        i18n.force(None)
        self.env.stop()

    def poser(self, replies, options=None, cfg=None, oui=False):
        from lutin import setup_wizard

        cfg = {} if cfg is None else cfg
        sortie = []
        replies = list(replies)
        es = setup_wizard.Es(
            entree=lambda invite: (sortie.append(invite), replies.pop(0))[1], sortie=lambda *a: None, oui=oui
        )
        setup_wizard.choose_language(es, options or {}, cfg)
        return cfg, sortie

    def test_choice_is_saved_and_applied_at_once(self):
        cfg, invites = self.poser(["2"])
        self.assertEqual(cfg["langue"], "en")
        self.assertEqual(i18n.language(), "en", "les questions suivantes sont déjà en anglais")
        self.assertIn("[1]", invites[0], "français proposé par défaut sur un système français")

    def test_default_by_system_and_empty_answer(self):
        os.environ["LANG"] = "en_GB.UTF-8"
        cfg, invites = self.poser([""])
        self.assertEqual(cfg["langue"], "en")
        self.assertIn("[2]", invites[0])
        i18n.force(None)
        os.environ["LANG"] = "fr_FR.UTF-8"
        self.assertEqual(self.poser([""])[0]["langue"], "fr")

    def test_nothing_asked_when_language_already_set(self):
        self.assertEqual(self.poser([], cfg={"langue": "en"})[1], [])
        self.assertEqual(self.poser([], oui=True)[0], {}, "avec --oui : on ne demande rien et on suit le système")
        with mock.patch.dict(os.environ, {"LUTIN_LANGUE": "en"}):
            self.assertEqual(self.poser([])[0], {})
        cfg, invites = self.poser([], options={"langue": "en"})
        self.assertEqual((cfg["langue"], invites), ("en", []))
        self.assertIsNone(self.poser([], options={"langue": "auto"})[0]["langue"])


class LigneDeCommandeEnAnglais(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"LUTIN_HOME": self.t.name, "LUTIN_LANGUE": "en"})
        self.env.start()
        os.environ.pop("LUTIN_CONFIG", None)

    def tearDown(self):
        self.env.stop()
        self.t.cleanup()

    def lancer(self, *argv):
        sortie = io.StringIO()
        with contextlib.redirect_stdout(sortie), contextlib.redirect_stderr(sortie):
            try:
                code = cli.main(list(argv))
            except SystemExit as e:
                code = e.code
        return code, sortie.getvalue()

    def test_aide_et_commandes(self):
        code, sortie = self.lancer("--help")
        self.assertEqual(code, 0)
        self.assertIn("a local AI assistant that picks the models that fit your machine", sortie)
        self.assertIn("guided installation", sortie)
        self.assertNotIn("installation guidée", sortie)
        self.assertIn("this machine only", self.lancer("securite")[1])
        self.assertIn("Strict offline mode: off.", self.lancer("hors-ligne")[1])
        self.assertIn("No workspace folder", self.lancer("travaux")[1])
        self.assertIn("No action recorded yet.", self.lancer("journal")[1])

    def test_no_french_text_in_current_commands(self):
        francais = re.compile(r"[àâçéèêëîïôûùüÿœ]|\b(le|la|les|des|une|pas|pour|dans|avec|sur|ton|tes|est)\b", re.I)
        for argv in (
            ("--help",),
            ("securite",),
            ("hors-ligne",),
            ("travaux",),
            ("journal",),
            ("setup", "--help"),
            ("update", "--help"),
            ("bench", "--help"),
            ("sauvegarde", "--help"),
        ):
            sortie = self.lancer(*argv)[1]
            reste = [ligne for ligne in sortie.splitlines() if francais.search(ligne) and "« " not in ligne]
            self.assertEqual(reste, [], "texte français dans la sortie de lutin {} en anglais".format(" ".join(argv)))

    def test_language_is_set_by_command(self):
        os.environ.pop("LUTIN_LANGUE")
        code, sortie = self.lancer("langue", "fr")
        self.assertEqual(code, 0, sortie)
        self.assertIn("Langue : Français", sortie)
        self.assertEqual(config.load(config.folders())["langue"], "fr")
        self.assertIn("cette machine seulement", self.lancer("securite")[1])
        code, sortie = self.lancer("langue", "en")
        self.assertIn("Language: English", sortie)
        self.assertIn("this machine only", self.lancer("securite")[1])
        self.assertIn("English", self.lancer("langue")[1])
        self.assertEqual(self.lancer("langue", "klingon")[0], 2)
        os.environ["LUTIN_LANGUE"] = "fr"
        self.assertIn(
            "LUTIN_LANGUE", self.lancer("langue", "en")[1], "la variable d'environnement l'emporte, et on le dit"
        )


if __name__ == "__main__":
    unittest.main()
