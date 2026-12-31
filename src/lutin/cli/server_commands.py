"""Commands that talk to the Lutin that runs: chat in the terminal, pairing PIN, connected devices."""

import os
import sys

from .. import run_task, terminal_chat, client
from ..i18n import t as _t
from .installation import ready_client


def command_chat(args):
    """`lutin chat`: talk to Lutin in the terminal. The console, started with its server when none runs; one message given on
    the command line, or no real terminal: the plain text of `terminal_chat`."""
    from ..console import keys

    if not args.message and keys.is_terminal() and os.environ.get("TERM") != "dumb":
        from .serve import open_console

        return open_console(browser=False)
    local_client = ready_client()
    if not local_client:
        return 1
    terminal = terminal_chat.Terminal(local_client)
    if args.message:
        terminal.repondre(" ".join(args.message))
        return 0
    return terminal.boucle()


def command_run(args):
    """`lutin run "task"`: one task with nobody to answer; the exit code is the run's (run_task)."""
    local_client = ready_client()
    if not local_client:
        return run_task.UNAVAILABLE

    def out(text):
        print(text, end="" if not args.json_output else "\n", flush=True)

    return run_task.run(
        local_client,
        " ".join(args.task),
        out=out,
        err=lambda text: print(text, file=sys.stderr),
        json_output=args.json_output,
        mode=args.mode,
        auto_writes=args.auto_writes,
        auto_commands=args.auto_commands,
    )


def command_pin(args):
    """`lutin pin`: ask the running Lutin for a pairing PIN code and print it."""
    local_client = ready_client()
    if not local_client:
        return 1
    try:
        reply = local_client.send("/devices/pairing-code", {"write": bool(getattr(args, "ecriture", False))})
    except client.ClientError as error:
        print("✘ " + str(error), file=sys.stderr)
        return 1
    print(
        _t("Code PIN : {}   (valable {} minutes, un seul appareil)").format(reply["code"], reply["valid_seconds"] // 60)
    )
    print(
        _t("Cet appareil pourra écrire.")
        if getattr(args, "ecriture", False)
        else _t("Cet appareil sera en lecture seule (lutin pin --write pour qu'il puisse écrire).")
    )
    return 0


def command_devices(args):
    """`lutin devices`: list the connected devices, revoke one (or all), give one the write right or take it back."""
    local_client = ready_client()
    if not local_client:
        return 1
    try:
        if args.action == "revoquer":
            before = len(local_client.get("/devices")["devices"])
            after = local_client.delete("/devices/" + args.id if args.id else "/devices")
            print(_t("{} appareil(s) déconnecté(s).").format(before - len(after["devices"])))
            return 0
        if args.action in ("ecriture", "lecture"):
            if not args.id:
                print(
                    "✘ " + _t("Indique l'appareil : son numéro est au début de sa ligne (lutin devices)."),
                    file=sys.stderr,
                )
                return 1
            local_client.send("/devices/" + args.id, {"write": args.action == "ecriture"}, "PATCH")
        reply = local_client.get("/devices")
    except client.ClientError as error:
        print("✘ " + str(error), file=sys.stderr)
        return 1
    if not reply["devices"]:
        print(_t("Aucun appareil connecté (niveau : {}).").format(reply["level"]))
    for device in reply["devices"]:
        print(
            "{}  {}  ({})".format(
                device["id"], device["name"], _t("écriture") if device.get("write", True) else _t("lecture seule")
            )
        )
    return 0
