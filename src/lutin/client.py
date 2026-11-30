"""Command-line client: talks to the Lutin server of THIS machine with the console token.

The token sits in a file only the user can read. Every path goes through /api/v1.
"""

import json
import urllib.error
import urllib.request
from pathlib import Path
from .i18n import t


class ClientError(RuntimeError):
    """Raised when the local server cannot be reached, or refuses a request."""


class LocalClient:
    """Client of the local Lutin server, authenticated with the token stored in console.json."""

    def __init__(self, dossier_donnees, ouvrir=urllib.request.urlopen):
        self.fichier, self.ouvrir = Path(dossier_donnees) / "console.json", ouvrir
        self.adresse = self.jeton = ""

    def lire_fichier(self):
        """Read the address and token from console.json. False when the file is missing or unreadable."""
        try:
            data = json.loads(self.fichier.read_text(encoding="utf-8"))
            self.adresse, self.jeton = data["adresse"].rstrip("/"), data["jeton"]
            return True
        except (OSError, ValueError, KeyError):
            return False

    def _requete(self, path, body=None, timeout=30, method=None):
        """Build and send one /api/v1 request; return the response. Errors are raised as ClientError."""
        if not self.adresse and not self.lire_fichier():
            raise ClientError(t("Lutin ne tourne pas. Lance « lutin serve » dans une autre fenêtre."))
        payload = None if body is None else json.dumps(body).encode("utf-8")
        request = urllib.request.Request(
            self.adresse + "/api/v1" + path,
            data=payload,
            headers={"Content-Type": "application/json", "X-Token": self.jeton},
            method=method,
        )
        try:
            return self.ouvrir(request, timeout=timeout)
        except urllib.error.HTTPError as e:
            try:
                message = (json.loads(e.read().decode("utf-8")).get("error") or {}).get(
                    "message", ""
                )  # every v1 error has the shape {"error": {"code", "message"}}
            except (ValueError, AttributeError):
                message = ""
            finally:
                e.close()
            raise ClientError(message or f"erreur {e.code}") from e
        except (OSError, urllib.error.URLError) as e:
            raise ClientError(
                t("Lutin ne répond pas ({}). Lance « lutin serve » dans une autre fenêtre.").format(
                    self.adresse or "serveur inconnu"
                )
            ) from e

    def disponible(self):
        """True when the server answers /status within 3 seconds."""
        if not self.lire_fichier():
            return False
        try:
            with self._requete("/status", timeout=3):
                return True
        except ClientError:
            return False

    def obtenir(self, chemin):
        """GET a path and return the decoded JSON answer."""
        with self._requete(chemin) as r:
            return json.loads(r.read().decode("utf-8"))

    def envoyer(self, chemin, corps, methode="POST"):
        """Send a JSON body (POST by default) and return the decoded answer, or {} when empty."""
        with self._requete(chemin, corps, method=methode) as r:
            return json.loads(r.read().decode("utf-8") or "{}")

    def supprimer(self, chemin):
        """DELETE a path and return the decoded answer, or {} when empty."""
        with self._requete(chemin, method="DELETE") as r:
            return json.loads(r.read().decode("utf-8") or "{}")

    def flux(self, chemin, corps):
        """Events of a response in progress, one JSON object per line. Lines that are not JSON are skipped."""
        with self._requete(chemin, corps, timeout=3600) as r:
            for raw in r:
                try:
                    yield json.loads(raw.decode("utf-8"))
                except ValueError:
                    continue
