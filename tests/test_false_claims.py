"""A model that claims to have acted without calling a tool is spotted, and not wrongly."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from lutin.false_claims import claims_without_acting, forgot_to_write, wrongful_refusal  # noqa: E402

TOUS = {
    "ecrire",
    "modifier",
    "modifier_plusieurs",
    "creer_document",
    "executer",
    "web_chercher",
    "web_lire",
    "comfy_generer",
    "memoriser",
    "lire",
    "installer_module",
}
DEMANDE = [{"role": "user", "content": "fais-le"}]


def call(name):
    return [*DEMANDE, {"role": "tool", "tool_name": name, "content": "ok"}]


class Affirmations(unittest.TestCase):
    def test_claims_without_tool_are_spotted(self):
        for phrase, _mot in [
            ("J'ai créé le fichier docker-compose.yml dans le dossier de travail.", "ecrire"),
            ("Le fichier docker-compose.yml a été créé.", "ecrire"),
            ("J'ai créé docker-compose.yml pour vous.", "ecrire"),
            ("L'orthographe du fichier a été corrigée sans modifier d'autres éléments.", "modifier"),
            ("Les pages ont été modifiées.", "modifier"),
            ("J'ai corrigé la faute dans le fichier potager.md.", "modifier"),
            ("J'ai lancé la commande et le service tourne.", "executer"),
            ("J'ai installé nginx sur la machine.", "executer"),
            ("J'ai cherché sur internet : la version est la 3.2.", "web_chercher"),
            ("J'ai généré l'image demandée.", "comfy_generer"),
            ("J'ai mémorisé ta préférence.", "memoriser"),
        ]:
            self.assertTrue(claims_without_acting(phrase, DEMANDE, TOUS), phrase)

    def test_no_remark_if_tool_was_called(self):
        self.assertEqual(claims_without_acting("J'ai créé le fichier a.yml.", call("ecrire"), TOUS), "")
        self.assertEqual(claims_without_acting("La page a été créée.", call("creation"), TOUS), "")
        self.assertEqual(claims_without_acting("Le fichier a été corrigé.", call("modifier"), TOUS), "")
        self.assertEqual(claims_without_acting("J'ai lancé la commande.", call("executer"), TOUS), "")
        self.assertEqual(claims_without_acting("J'ai cherché sur internet.", call("web_lire"), TOUS), "")
        self.assertEqual(claims_without_acting("J'ai généré l'image.", call("comfy_generer"), TOUS), "")
        self.assertEqual(claims_without_acting("J'ai mémorisé cela.", call("memoriser"), TOUS), "")

    def test_tool_from_previous_request_does_not_count(self):
        histoire = [*call("ecrire"), {"role": "assistant", "content": "ok"}, {"role": "user", "content": "refais"}]
        self.assertTrue(claims_without_acting("J'ai créé le fichier b.yml.", histoire, TOUS))

    def test_no_false_alarm(self):
        for phrase in [
            "Je vais créer le fichier docker-compose.yml.",
            "Voulez-vous que je crée le fichier ?",
            "J'ai ajouté une précision à ma réponse.",
            "J'ai corrigé mon calcul : le total est 42.",
            "Le fichier doit être corrigé à la ligne 3.",
            "Voici le contenu :\n```\n# j'ai créé le fichier a.yml\n```",
            "Tu peux lancer la commande docker compose up.",
            "ok",
        ]:
            self.assertEqual(claims_without_acting(phrase, DEMANDE, TOUS), "", phrase)

    def test_creation_request_without_writing_is_spotted(self):
        for demande in [
            "tu peux me créer un docker-compose pour swag avec un fournisseur ovh ?",
            "écris un script de sauvegarde",
            "Crée le fichier config.yml",
            "génère un README",
        ]:
            self.assertTrue(forgot_to_write(demande, call("web_chercher"), TOUS), demande)
        self.assertEqual(
            forgot_to_write("crée un docker-compose", call("ecrire"), TOUS), "", "il a écrit : rien à dire"
        )
        self.assertEqual(
            forgot_to_write("explique-moi ce docker-compose", DEMANDE, TOUS),
            "",
            "une explication n'est pas une création",
        )
        self.assertEqual(
            forgot_to_write("crée un docker-compose", DEMANDE, {"lire", "lister"}),
            "",
            "pas d'outil d'écriture dans ce mode",
        )

    def test_requested_achievement_without_word_file_is_spotted(self):
        for demande in [
            "fais-moi un démineur en html",
            "crée un jeu de morpion",
            "code une calculatrice en python",
            "développe une page de connexion",
        ]:
            self.assertTrue(forgot_to_write(demande, DEMANDE, TOUS), demande)
        self.assertEqual(forgot_to_write("c'est quoi un démineur ?", DEMANDE, TOUS), "")

    def test_wrongful_refusal_to_create_file_is_spotted(self):
        refus = [
            "Je ne peux pas créer de fichier directement, mais voici le code.",
            "Désolé, je ne peux pas écrire sur ton disque.",
            "Je n'ai pas accès au système de fichiers.",
            "I can't create files directly, but here is the code.",
        ]
        for phrase in refus:
            self.assertTrue(wrongful_refusal("fais-moi un démineur en html", phrase, DEMANDE, TOUS), phrase)
        self.assertEqual(
            wrongful_refusal("fais-moi un démineur en html", refus[0], call("ecrire"), TOUS),
            "",
            "il a écrit : rien à dire",
        )
        self.assertEqual(
            wrongful_refusal("fais-moi un démineur en html", refus[0], DEMANDE, {"lire", "lister"}),
            "",
            "pas d'outil d'écriture dans ce mode : le refus est vrai",
        )
        self.assertEqual(
            wrongful_refusal("explique-moi ce fichier", refus[0], DEMANDE, TOUS), "", "pas une demande de création"
        )
        self.assertEqual(
            wrongful_refusal(
                "fais-moi un démineur en html", "Voici le démineur : je peux le créer si tu veux.", DEMANDE, TOUS
            ),
            "",
        )

    def test_absent_tool_is_not_claimed(self):
        self.assertEqual(
            claims_without_acting("J'ai créé le fichier a.yml.", DEMANDE, {"lire", "lister"}),
            "",
            "mode lecture seule : le modèle n'a pas d'outil pour écrire",
        )


if __name__ == "__main__":
    unittest.main()
