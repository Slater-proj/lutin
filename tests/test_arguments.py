import json
import unittest

import context  # noqa: F401
from lutin import core as M
from lutin.agent import normalize_arguments as norm

GROUPED = True  # runs with other files in one process: group_runner.py (ADR 0014, stage 5)


def schema(name):
    return next(t["function"]["parameters"] for t in M.TOOLS if t["function"]["name"] == name)


class ToolArguments(unittest.TestCase):
    def test_object_and_json_text(self):
        s = schema("executer")
        self.assertEqual(norm("executer", {"commande": "dir"}, s), {"commande": "dir"})
        self.assertEqual(
            norm("executer", '{"commande": "dir", "shell": "cmd"}', s), {"commande": "dir", "shell": "cmd"}
        )
        self.assertEqual(norm("executer", None, s), {})
        self.assertEqual(norm("executer", "", s), {})

    def test_bare_command_with_equals_is_not_key_value(self):
        """The bug: « echo a=b » became {"echo a": "b"}, and the command arrived empty."""
        s = schema("executer")
        for command in (
            "echo a=b",
            "set X=1 && echo %X%",
            'python -c "print(1)" > sortie.txt',
            "git config user.name=Moi",
            "cmd /c set A=B&echo %A%",
            "dir | findstr a=b",
        ):
            self.assertEqual(norm("executer", command, s), {"commande": command}, command)

    def test_key_value_recognised_only_if_keys_are_parameters(self):
        s = schema("executer")
        self.assertEqual(norm("executer", "commande=dir", s), {"commande": "dir"})
        self.assertEqual(
            norm("executer", "commande=echo a=b", s), {"commande": "echo a=b"}, "le premier « = » seul sépare la clé"
        )
        self.assertEqual(
            norm("executer", "commande=dir&shell=powershell", s), {"commande": "dir", "shell": "powershell"}
        )
        self.assertEqual(
            norm("executer", "commande=dir&pirate=1", s),
            {"commande": "commande=dir&pirate=1"},
            "clé inconnue : c'est du texte",
        )

    def test_json_that_is_a_string_or_not_an_object(self):
        s = schema("executer")
        self.assertEqual(norm("executer", json.dumps("dir /b"), s), {"commande": "dir /b"})
        self.assertEqual(norm("executer", "42", s), {"commande": "42"})
        self.assertEqual(norm("executer", "null", s), {})
        self.assertEqual(norm("executer", ["dir"], s), {})
        self.assertEqual(norm("executer", True, s), {})

    def test_other_tools_take_one_argument(self):
        for name in ("lire", "lister", "chercher", "memoriser"):
            s = schema(name)
            required = s.get("required") or []
            if len(required) == 1:
                self.assertEqual(norm(name, "valeur", s), {required[0]: "valeur"}, name)
        self.assertEqual(
            norm("memoriser", "note a=b"), {"note": "note a=b"}, "sans schéma : l'argument principal connu"
        )
        self.assertEqual(norm("inconnu", "texte"), {}, "outil sans argument principal connu : rien d'inventé")

    def test_tool_with_several_required_arguments_does_not_guess(self):
        s = {"properties": {"chemin": {}, "contenu": {}}, "required": ["chemin", "contenu"]}
        self.assertEqual(norm("ecrire", "juste du texte", s), {})
        self.assertEqual(norm("ecrire", "chemin=a.txt&contenu=x", s), {"chemin": "a.txt", "contenu": "x"})

    def test_neighbour_names_attached_only_if_declared(self):
        s = schema("executer")
        self.assertEqual(norm("executer", {"command": "dir"}, s), {"commande": "dir"})
        self.assertEqual(norm("executer", '{"cmd": "dir", "shell": "cmd"}', s), {"commande": "dir", "shell": "cmd"})
        self.assertEqual(
            norm("executer", {"commande": "dir", "cmd": "autre"}, s),
            {"commande": "dir", "cmd": "autre"},
            "ne remplace jamais un vrai paramètre",
        )
        self.assertEqual(norm("executer", {"command": "dir"}), {"command": "dir"}, "sans schéma, rien n'est deviné")
        read = schema("lire")
        self.assertEqual(norm("lire", {"path": "a.txt", "debut": 3}, read), {"chemin": "a.txt", "debut": 3})


if __name__ == "__main__":
    unittest.main()
