"""Commands that talk to the Lutin that runs: chat in the terminal, pairing PIN, connected devices."""

import sys

from .. import terminal_chat, client
from ..i18n import t as _t
from .installation import ready_client


def command_chat(args):
    c = ready_client()
    if not c:
        return 1
    t = terminal_chat.Terminal(c)
    if args.message:
        t.repondre(" ".join(args.message))
        return 0
    return t.boucle()


def command_pin(args):
    c = ready_client()
    if not c:
        return 1
    try:
        r = c.envoyer("/devices/pairing-code", {})
    except client.ClientError as e:
        print("✘ " + str(e), file=sys.stderr)
        return 1
    print(_t("Code PIN : {}   (valable {} minutes, un seul appareil)").format(r["code"], r["valid_seconds"] // 60))
    return 0


def command_devices(args):
    c = ready_client()
    if not c:
        return 1
    try:
        if args.action == "revoquer":
            before = len(c.obtenir("/devices")["devices"])
            after = c.supprimer("/devices/" + args.id if args.id else "/devices")
            print(_t("{} appareil(s) déconnecté(s).").format(before - len(after["devices"])))
            return 0
        r = c.obtenir("/devices")
    except client.ClientError as e:
        print("✘ " + str(e), file=sys.stderr)
        return 1
    if not r["devices"]:
        print(_t("Aucun appareil connecté (niveau : {}).").format(r["level"]))
    for a in r["devices"]:
        print("{}  {}".format(a["id"], a["name"]))
    return 0
