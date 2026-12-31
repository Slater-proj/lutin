"""Command-line client: talks to the Lutin server of THIS machine with the console token.

The token sits in a file only the user can read. Every path goes through /api/v1.
"""

import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from .i18n import t


class ClientError(RuntimeError):
    """Raised when the local server cannot be reached, or refuses a request."""


class LocalClient:
    """Client of the local Lutin server, authenticated with the token stored in console.json."""

    def __init__(self, data_folder, opener=urllib.request.urlopen):
        self.console_file, self.opener = Path(data_folder) / "console.json", opener
        self.address = self.token = ""

    def read_file(self):
        """Read the address and token from console.json. False when the file is missing or unreadable."""
        try:
            data = json.loads(self.console_file.read_text(encoding="utf-8"))
            self.address, self.token = data["adresse"].rstrip("/"), data["jeton"]
            return True
        except (OSError, ValueError, KeyError):
            return False

    def _request(self, path, body=None, timeout=30, method=None, raw=None, name=""):
        """Build and send one /api/v1 request; return the response. Errors are raised as ClientError."""
        if not self.address and not self.read_file():
            raise ClientError(t("Lutin ne tourne pas. Lance « lutin serve » dans une autre fenêtre."))
        payload = raw if raw is not None else None if body is None else json.dumps(body).encode("utf-8")
        headers = {"Content-Type": "application/json", "X-Token": self.token}
        if raw is not None:
            headers.update({"Content-Type": "application/octet-stream", "X-Name": urllib.parse.quote(name)})
        request = urllib.request.Request(
            self.address + "/api/v1" + path,
            data=payload,
            headers=headers,
            method=method,
        )
        try:
            return self.opener(request, timeout=timeout)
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
                    self.address or "serveur inconnu"
                )
            ) from e

    def is_available(self):
        """True when the server answers /status within 3 seconds."""
        if not self.read_file():
            return False
        try:
            with self._request("/status", timeout=3):
                return True
        except ClientError:
            return False

    def get(self, path):
        """GET a path and return the decoded JSON answer."""
        with self._request(path) as r:
            return json.loads(r.read().decode("utf-8"))

    def send(self, path, body, methode="POST"):
        """Send a JSON body (POST by default) and return the decoded answer, or {} when empty."""
        with self._request(path, body, method=methode) as r:
            return json.loads(r.read().decode("utf-8") or "{}")

    def upload(self, path, data, name):
        """Send the bytes of a file, its name in `X-Name`, and return the decoded answer."""
        with self._request(path, timeout=300, raw=data, name=name) as r:
            return json.loads(r.read().decode("utf-8") or "{}")

    def delete(self, path):
        """DELETE a path and return the decoded answer, or {} when empty."""
        with self._request(path, method="DELETE") as r:
            return json.loads(r.read().decode("utf-8") or "{}")

    def stream(self, path, body):
        """Events of a response in progress, one JSON object per line. Lines that are not JSON are skipped."""
        with self._request(path, body, timeout=3600) as r:
            for raw in r:
                try:
                    yield json.loads(raw.decode("utf-8"))
                except ValueError:
                    continue
