"""Commands that talk to the Lutin that runs: chat in the terminal, pairing PIN, connected devices."""

import sys

from .. import terminal_chat, client
from ..i18n import t as _t
from .installation import ready_client


def command_chat(args):
    """`lutin chat`: talk to the running Lutin in the terminal."""
    local_client = ready_client()
    if not local_client:
        return 1
    terminal = terminal_chat.Terminal(local_client)
    if args.message:
        terminal.repondre(" ".join(args.message))
        return 0
    return terminal.boucle()


def command_pin(args):
    """`lutin pin`: ask the running Lutin for a pairing PIN code and print it."""
    local_client = ready_client()
    if not local_client:
        return 1
    try:
        reply = local_client.envoyer("/devices/pairing-code", {})
    except client.ClientError as error:
        print("✘ " + str(error), file=sys.stderr)
        return 1
    print(
        _t("Code PIN : {}   (valable {} minutes, un seul appareil)").format(reply["code"], reply["valid_seconds"] // 60)
    )
    return 0


def command_devices(args):
    """`lutin devices`: list the connected devices, or revoke one (or all)."""
    local_client = ready_client()
    if not local_client:
        return 1
    try:
        if args.action == "revoquer":
            before = len(local_client.obtenir("/devices")["devices"])
            after = local_client.supprimer("/devices/" + args.id if args.id else "/devices")
            print(_t("{} appareil(s) déconnecté(s).").format(before - len(after["devices"])))
            return 0
        reply = local_client.obtenir("/devices")
    except client.ClientError as error:
        print("✘ " + str(error), file=sys.stderr)
        return 1
    if not reply["devices"]:
        print(_t("Aucun appareil connecté (niveau : {}).").format(reply["level"]))
    for device in reply["devices"]:
        print("{}  {}".format(device["id"], device["name"]))
    return 0
