"""`lutin chat`: talk in the terminal, as in the web interface (same tools, same approvals, same history)."""

import sys

from .client import ClientError
from .i18n import t

HELP = """Commandes :
  /aide                 cette aide
  /nouvelle             nouvelle conversation
  /liste                tes conversations récentes
  /reprendre <numéro>   reprendre une conversation de la liste
  /modele [nom]         voir ou changer le modèle
  /mode travail|ecriture
  /reflexion            activer / couper la réflexion
  /quitter              sortir (Ctrl+D aussi)
Pendant une réponse : Ctrl+C l'arrête (ce qui est déjà fait est gardé)."""


MODE_ALIASES = {
    "polyvalent": "polyvalent",
    "travail": "technique",
    "code": "technique",
    "technique": "technique",
    "ecriture": "scenario",
    "écriture": "scenario",
    "scenario": "scenario",
    "recherche": "recherche",
    "discussion": "discussion",
}
MODE_NAMES = {
    "polyvalent": "polyvalent",
    "technique": "travail",
    "scenario": "écriture",
    "recherche": "recherche",
    "discussion": "discussion",
}
V1_MODES = {
    "polyvalent": "general",
    "technique": "technical",
    "scenario": "scenario",
    "recherche": "research",
    "discussion": "chat",
}  # the words of /api/v1 (api_v1.SETTING_WORDS)


class Terminal:
    """The chat loop of `lutin chat`: reads a line, sends it as a turn, prints the events of the answer."""

    def __init__(self, client, entree=input, sortie=None, erreur=None):
        self.client, self.entree = client, entree
        self.sortie = sortie or (lambda text: (sys.stdout.write(text), sys.stdout.flush()))
        self.erreur = erreur or (lambda text: print(text, file=sys.stderr))
        self.conversation = ""
        self.options = {"mode": "polyvalent", "reflexion": False}
        self.recentes = []
        self.mode_sent = None  # (conversation, mode) last written to the options of the conversation

    def ecrire(self, texte="", fin="\n"):
        """Write a line (or the given end of text) to the output."""
        self.sortie(texte + fin)

    def demander_accord(self, e):
        """Show an approval request and send the user's answer (only « o », « oui », « y » or « yes » accept)."""
        self.ecrire(t("\n── Accord demandé : {}").format(e.get("titre", "")))
        if e.get("detail"):
            self.ecrire(str(e["detail"])[:1500])
        if e.get("diff"):
            self.ecrire(str(e["diff"])[:3000])
        try:
            answer = self.entree("Autoriser ? [o/N] ").strip().lower()
        except EOFError:
            answer = ""
        ok = answer in ("o", "oui", "y", "yes")
        self.client.envoyer("/approvals/" + e["id"], {"approved": ok})
        self.ecrire("   → " + (t("accepté") if ok else t("refusé")))

    def repondre(self, message):
        """Send one message as a turn in the current conversation (created when needed) and print its events."""
        try:
            if not self.conversation:
                self.conversation = self.client.envoyer("/conversations", {})["id"]
            if self.mode_sent != (self.conversation, self.options["mode"]):
                self.client.envoyer(
                    f"/conversations/{self.conversation}/options",
                    {"mode": V1_MODES[self.options["mode"]]},
                    "PATCH",
                )
                self.mode_sent = (self.conversation, self.options["mode"])
            for e in self.client.flux(
                f"/conversations/{self.conversation}/turns",
                {"message": message, "thinking": self.options["reflexion"]},
            ):
                kind = e.get("type")
                if kind == "text":
                    self.ecrire(e.get("text", ""), "")
                elif kind == "tool_call":
                    self.ecrire("\n⚙ {} {}".format(e.get("name", ""), str(e.get("arguments", ""))[:160]))
                elif kind == "tool_result":
                    self.ecrire("  ↳ " + " ".join(str(e.get("text", "")).split())[:200])
                elif kind == "approval_request":
                    self.demander_accord(e)
                elif kind == "notice":
                    self.ecrire("\nⓘ " + str(e.get("text", "")))
                elif kind == "error":
                    self.ecrire("\n✘ " + str((e.get("error") or {}).get("message", "")))
                elif kind == "end":
                    self.conversation = (e.get("conversation") or {}).get("id") or self.conversation
                # the thinking stays in the web interface: here only the answer is shown
        except KeyboardInterrupt:
            if self.conversation:
                try:
                    self.client.envoyer(f"/conversations/{self.conversation}/stop", {})
                except ClientError:
                    pass
            self.ecrire("\n(arrêté)")
        except ClientError as e:
            self.erreur("✘ " + str(e))
        self.ecrire()

    def commande(self, ligne):
        """Run one slash command. Returns False when the user wants to quit."""
        word, _, arg = ligne[1:].partition(" ")
        arg = arg.strip()
        if word in ("quitter", "q", "exit"):
            return False
        if word == "aide":
            self.ecrire(t(HELP))
        elif word == "nouvelle":
            self.conversation = ""
            self.ecrire("Nouvelle conversation.")
        elif word == "liste":
            self.recentes = self.client.obtenir("/conversations")["conversations"][:15]
            for i, conv in enumerate(self.recentes, 1):
                self.ecrire("{:>3}. {}".format(i, conv.get("title") or "(sans titre)"))
        elif word == "reprendre":
            if arg.isdigit() and 1 <= int(arg) <= len(self.recentes):
                self.conversation = self.recentes[int(arg) - 1]["id"]
                self.ecrire("Conversation reprise : " + (self.recentes[int(arg) - 1].get("title") or ""))
            else:
                self.ecrire(t("Fais d'abord /liste, puis /reprendre <numéro>."))
        elif word == "modele":
            if arg:
                self.client.envoyer("/settings", {"model": arg}, "PATCH")
            self.ecrire(t("Modèle : ") + self.client.obtenir("/settings")["model"])
        elif word == "mode":
            if arg in MODE_ALIASES:
                self.options["mode"] = MODE_ALIASES[arg]
            elif arg:
                self.ecrire(t("Modes : polyvalent, travail, écriture, recherche, discussion."))
            self.ecrire(t("Mode : ") + t(MODE_NAMES[self.options["mode"]]))
        elif word == "reflexion":
            self.options["reflexion"] = not self.options["reflexion"]
            self.ecrire(t("Réflexion : ") + (t("activée") if self.options["reflexion"] else t("coupée")))
        else:
            self.ecrire(t("Commande inconnue. /aide pour la liste."))
        return True

    def boucle(self):
        """Read lines until the user quits (Ctrl+D or /quitter). Returns 0."""
        self.ecrire(t("Lutin : écris ta demande (/aide pour les commandes, /quitter pour sortir)."))
        while True:
            try:
                line = self.entree("› ").strip()
            except EOFError:
                self.ecrire()
                return 0
            except KeyboardInterrupt:
                self.ecrire(t("\n(Ctrl+D ou /quitter pour sortir)"))
                continue
            if not line:
                continue
            if line.startswith("/"):
                try:
                    if not self.commande(line):
                        return 0
                except ClientError as e:
                    self.erreur("✘ " + str(e))
                continue
            self.repondre(line)
