"""Where each part of a model goes on this machine, how fast it answers there, and what stands in the way (3.0, E.3,
ADR 0056).

`plan` is a pure function: the facts of the model (`gguf_model`), the facts of the machine and what is left to the other
programs (`machine_probe`) give a plan. The order is the one of the ADR: what every token reads and the conversation go
to the video memory, then the experts that still fit there; the other experts to the memory, within the reserve; the
tables read on demand and what fits nowhere else to the SSD. Before giving up the video memory, the conversation is
shortened down to a floor.

The plan never says "too big" by itself: it lists what blocks, with the figures and the ways out. The speed is a range
worked out from the bytes a token reads and the speed of each memory (RESEARCH.md §1.1); a measure of this machine
corrects it (`calibration`).

All sizes are in bytes, all speeds in bytes per second.
"""

from . import disk_room, gguf_model

MIB, GIB = 1 << 20, 1 << 30

WANTED_CONTEXT = 32768
FLOOR_CONTEXT = 8192
# Below this a conversation feels short: a mixture of experts then keeps experts in the memory rather than shorten more.
COMFORT_CONTEXT = 16384

# What the engine takes besides the weights and the conversation: its working buffers.
CARD_OVERHEAD = 600 * MIB
MEMORY_OVERHEAD = 500 * MIB
# What an engine that places the layers itself leaves free on the card besides (`--fit` aims at 1 GiB, our figure of its
# buffers being generous): four models measured on a 4 GB card.
LEFT_BY_FIT = 600 * MIB
# A smaller card is left alone, as `hardware` does: its buffers alone would fill it.
SMALLEST_CARD = 2.9 * GIB
# llama.cpp leaves a table on the disk past this size only (`--lazy-mode auto`).
LAZY_LEAST = 4 * GIB
# Under this share of its experts outside the disk, a mixture of experts does nothing but wait for it.
EXPERTS_LEAST = 0.3
# The share of its experts that may go to the disk to keep a longer conversation: 1 % moves the speed by about as much.
EXPERTS_UNFELT = 0.02
# A download needs room for the file, for what the file system adds, and for the machine to go on working.

# Speeds taken when the machine does not give them: careful ones. A small card has a slow memory too (80 GB/s for the slowest
# of 4 GB, 112 for a GTX 1050 Ti): its size bounds the figure of its maker.
CARD_SPEED_PER_GIB = 25e9
CARD_SPEED = {"nvidia": 250e9, "amd": 250e9, "apple": 100e9}
MEMORY_SPEED = 38e9
DISK_SPEED = {"nvme": 2.5e9, "ssd": 0.5e9, "hdd": 0.15e9, "network": 0.1e9}
UNKNOWN_DISK_SPEED = 0.5e9
# The share of each speed an engine really gets.
CARD_SHARE, MEMORY_SHARE, DISK_SHARE = 0.75, 0.6, 0.65
# What the engine spends on each layer whatever its size, in seconds: at best, at worst.
LAYER_TIME = (0.05e-3, 0.2e-3)
# The same for a layer whose experts are not on the card with the rest of it: the token goes to the memory and comes back.
# Set from a timed model of experts (`tests/test_placement.py`); `calibration` corrects it on each machine.
TRIP_TIME = (0.1e-3, 0.5e-3)
SLOW_DISK = 1.5e9

# Predicted tokens per second: under the first the model is blocked (the person may insist), under the second it is slow.
BLOCKED_SPEED, SLOW_SPEED = 2.0, 8.0


def sketch(
    size, layers=40, active_share=1.0, cache_per_token=120_000, context=WANTED_CONTEXT, lazy=0, core=0, experts=()
):
    """Facts for a model whose header is not known yet, from its size and the share of it a token uses.

    `lazy`: the bytes of its table read on demand; `core`: those read for every token; `experts`: how many it has and how
    many a token uses. Each only when it is known."""
    lazy = min(lazy, size)
    share = 0.0 if active_share >= 0.34 else 1 - active_share
    count, used = experts or (100, max(1, round(100 * active_share / 2)))
    routed = max(0, size - lazy - core) if core and share else round((size - lazy) * share)
    return {
        "kind": "model",
        "layers": layers,
        "context": context,
        "experts": count if routed else 0,
        "experts_used": used if routed else 0,
        "bytes": {"dense": size - lazy - routed, "experts": routed, "lazy": lazy, "vision": 0, "draft": 0},
        "input_bytes": 0,
        "tied_output": False,
        "cache_per_token": cache_per_token,
        "missing_parts": 0,
        "missing_bytes": 0,
        "sketched": True,
    }


def scaled(facts, size):
    """The facts of another quantisation of the same model, of `size` bytes: same shape, other weights."""
    own = sum(facts["bytes"].values())
    ratio = size / own if own else 1
    return dict(
        facts,
        bytes={name: round(value * ratio) for name, value in facts["bytes"].items()},
        input_bytes=round(facts["input_bytes"] * ratio),
        missing_parts=0,
        missing_bytes=0,
        sketched=True,
    )


def _conversation(facts, context, cache_type):
    size = gguf_model.cache_bytes(facts, context, cache_type, cache_type)
    if size is None:
        per_token = facts.get("cache_per_token") or 120_000  # bytes at 16 bits
        size = round(per_token * context * gguf_model.CACHE_TYPES[cache_type] / 2)
    return size


def _contexts(facts, wanted):
    """The lengths of conversation to try, the longest first."""
    ceiling = min(wanted, facts.get("context") or wanted)
    floor = min(FLOOR_CONTEXT, ceiling)
    lengths = []
    while ceiling > floor:
        lengths.append(ceiling)
        # never past a comfortable length without trying it: 24,576 halved gives 12,288
        ceiling = COMFORT_CONTEXT if ceiling // 2 < COMFORT_CONTEXT < ceiling else ceiling // 2
    return [*lengths, floor]


def _card(machine):
    """(bytes of video memory, free bytes or None, speed, True when the speed was measured or given by the card)."""
    if machine["unified"]:
        card = next(card for card in machine["cards"] if card["vendor"] == "apple")
        # macOS lets the graphics part use about three quarters of the memory.
        return round(machine["memory"]["total"] * 0.75), None, card["memory_speed"] or CARD_SPEED["apple"], False
    cards = [
        card
        for card in machine["cards"]
        if not card["integrated"] and card["vendor"] in ("nvidia", "amd") and card["vram_total"] >= SMALLEST_CARD
    ]
    if not cards:
        return 0, None, 0, True
    # The engine shares a model between the cards of one maker; its slowest card gives the pace.
    maker = max(cards, key=lambda card: card["vram_total"])["vendor"]
    cards = [card for card in cards if card["vendor"] == maker]
    free = None if any(card["vram_free"] is None for card in cards) else sum(card["vram_free"] for card in cards)
    speeds = [
        card["memory_speed"] or min(CARD_SPEED[maker], card["vram_total"] / GIB * CARD_SPEED_PER_GIB) for card in cards
    ]
    return sum(card["vram_total"] for card in cards), free, min(speeds), all(card["memory_speed"] for card in cards)


def _place(facts, room, context, cache_type, projector, conversations=1, draft=0):
    """The placement of `facts` for `conversations` of `context` tokens each in `room` {"vram", "ram", "disk"}: the bytes
    of each part in each memory, and what found no place (`short`)."""
    weights = facts["bytes"]
    table = facts["input_bytes"]
    every_token = weights["dense"] - (0 if facts["tied_output"] else table)
    conversation = _conversation(facts, context, cache_type) * conversations
    vram = dict.fromkeys(("dense", "conversation", "experts", "vision", "overhead"), 0)
    ram = dict.fromkeys(("dense", "conversation", "experts", "lazy", "vision", "overhead"), 0)
    disk = dict.fromkeys(("experts", "lazy"), 0)
    ram["overhead"] = MEMORY_OVERHEAD
    ram_left = room["ram"] - MEMORY_OVERHEAD
    # The table of the words stays in the memory even with a card; without one it is already counted.
    if room["vram"]:
        ram["dense"] += table
        ram_left -= table
        vram["overhead"] = CARD_OVERHEAD
        card_left = max(0, room["vram"] - CARD_OVERHEAD)
        if draft and draft <= card_left / 2:  # a draft model is there to be fast: on the card before the rest
            vram["draft"] = draft
            card_left -= draft
        needed = every_token + conversation
        # A layer goes with its part of the conversation: what overflows is shared in the same proportion.
        share = min(1.0, card_left / needed) if needed else 1.0
        vram["dense"], vram["conversation"] = round(every_token * share), round(conversation * share)
        card_left -= vram["dense"] + vram["conversation"]
    else:
        vram["overhead"] = card_left = 0
        every_token = weights["dense"]
    if draft and "draft" not in vram:
        ram["draft"] = draft
        ram_left -= draft
    ram["dense"] += every_token - vram["dense"]
    ram["conversation"] = conversation - vram["conversation"]
    ram_left -= every_token - vram["dense"] + ram["conversation"]
    whole = every_token == vram["dense"]
    if projector:
        place = vram if whole and projector <= card_left else ram
        place["vision"] = projector
        card_left -= vram["vision"]
        ram_left -= ram["vision"]
    if whole and room["vram"]:
        vram["experts"] = min(weights["experts"], max(0, card_left))
    lazy = weights["lazy"]
    if lazy > LAZY_LEAST:
        disk["lazy"] = lazy
    else:
        ram["lazy"] = lazy
        ram_left -= lazy
    outside = weights["experts"] - vram["experts"]
    ram["experts"] = min(outside, max(0, ram_left))
    ram_left -= ram["experts"]
    disk["experts"] = outside - ram["experts"]
    return {
        "context": context,
        "vram": vram,
        "ram": ram,
        "disk": disk,
        "short": max(0, -ram_left),
        "whole": whole and not outside,
        "layers_on_card": 1.0 if not every_token else vram["dense"] / every_token,
    }


def _speed(facts, placed, machine, card_speed, expert_cache, calibration):
    """(tokens per second at worst, at best). At worst the whole conversation is read at each token and the experts are
    asked evenly; at best the conversation is short and the engine keeps the busiest experts on the card."""
    memory_speed = machine["memory"]["speed"] or MEMORY_SPEED
    disk = machine["disk"]
    disk_speed = disk["read_speed"] or DISK_SPEED.get(disk["kind"], UNKNOWN_DISK_SPEED)
    if machine["unified"]:
        memory_speed = card_speed
    vram, ram = placed["vram"], placed["ram"]
    links = [card["link_speed"] for card in machine["cards"] if not card["integrated"] and card.get("link_speed")]
    link = 0 if machine["unified"] else min(links, default=0)
    experts = facts["bytes"]["experts"]
    used = facts["experts_used"] / facts["experts"] if facts["experts"] and facts["experts_used"] else 1.0
    asked = experts * min(1.0, used)
    # The table of the words is in the memory but a token reads one row of it.
    one_row = vram["overhead"] or not facts["tied_output"]
    dense_ram = max(0, ram["dense"] - (facts["input_bytes"] if one_row else 0))
    speeds = []
    for best in (False, True):
        on_card = vram["experts"] / experts if experts else 0.0
        in_ram = ram["experts"] / experts if experts else 0.0
        if best and expert_cache and 0 < on_card < 1:
            gained = on_card**0.5 - on_card
            on_card, in_ram = on_card + gained, max(0.0, in_ram - gained)
        elsewhere = max(0.0, 1 - on_card - in_ram) if experts else 0.0
        trips = facts["layers"] * (1 - on_card) if experts and card_speed and not machine["unified"] else 0
        # Experts cached on the card: one that is missing is sent to it, at the speed of the link, not of the memory. Half
        # of it when their memory is not locked in place (what does not fit in the half of the memory that can be).
        waiting = memory_speed * MEMORY_SHARE
        if expert_cache and link and vram["overhead"] and ram["experts"]:
            waiting = min(waiting, link if best else link / 2)
        read = 0.0 if best else 1.0
        seconds = facts["layers"] * LAYER_TIME[0 if best else 1] + trips * TRIP_TIME[0 if best else 1]
        if card_speed:
            seconds += (vram["dense"] + read * vram["conversation"] + asked * on_card) / (card_speed * CARD_SHARE)
        seconds += (dense_ram + read * ram["conversation"]) / (memory_speed * MEMORY_SHARE) + asked * in_ram / waiting
        seconds += asked * elsewhere / (disk_speed * DISK_SHARE)
        speeds.append(calibration / seconds if seconds else 0.0)
    return speeds[0], speeds[1]


def _middle(speed):
    return (speed[0] * speed[1]) ** 0.5


def plan(
    facts,
    machine,
    reserve,
    *,
    context=WANTED_CONTEXT,
    cache_type="q8_0",
    download=0,
    projector=0,
    experts_in_ram=True,
    from_disk=True,
    expert_cache=True,
    limit=0,
    calibration=1.0,
    calibration_spread=None,
    insist=False,
    conversations=1,
    left_free=0,
    draft=0,
):
    """The placement of the model `facts` on `machine`, `reserve` left to the other programs.

    `context`: the length of conversation wanted. `download`: the bytes still to download. `projector`: the size of the
    image encoder beside the model. `experts_in_ram`, `from_disk`, `expert_cache`: what the engine can do. `limit`: the
    most a model may take, set by the person. `calibration`: measured speed over predicted speed on this machine;
    `calibration_spread`: the same for a model that is not whole on the card (none: the same figure).
    `insist`: the person asked to try although the model is predicted too slow. `conversations`: how many the engine holds
    at the same time, each of the length wanted (the weights are there once; `team_room`). `left_free`: what the engine
    itself leaves free on a card, besides the reserve. `draft`: the bytes of the small model that guesses the next words
    (its conversation included); the speed it gives is measured, never predicted.

    Gives {"level", "context", "wanted_context", "vram", "ram", "disk", "room", "speed", "estimated", "notes"}. A note
    is {"code", "blocks", figures…}; `level` is "great", "good", "tight" or "blocked"."""
    total, free, card_speed, known = _card(machine)
    memory = machine["memory"]
    shared = machine["unified"]
    room = {
        "vram": max(0, total - reserve["vram"] - (0 if shared else left_free)),
        "ram": 0 if shared else max(0, memory["total"] - reserve["ram"]),
    }
    if shared:
        room["vram"] = min(room["vram"], max(0, memory["total"] - reserve["ram"]))
        room["ram"] = MEMORY_OVERHEAD + facts["input_bytes"]  # the same memory: counted once, on the card
    if limit:
        room["vram"] = min(room["vram"], limit)
        room["ram"] = min(room["ram"], max(0, limit - room["vram"]) + MEMORY_OVERHEAD + facts["input_bytes"])
    tries = [
        _place(facts, room, length, cache_type, projector, conversations, draft) for length in _contexts(facts, context)
    ]
    chosen = _choose(tries, facts, experts_in_ram)
    if not chosen["whole"] and calibration_spread is not None:
        calibration = calibration_spread
    if experts_in_ram:
        _make_way(chosen, room, free)
    speed = _speed(facts, chosen, machine, card_speed, expert_cache, calibration)
    wanted = tries[0]["context"]
    notes = _notes(facts, chosen, machine, reserve, room, free, download, experts_in_ram, from_disk)
    if chosen["context"] < wanted:
        notes.append({"code": "context", "blocks": False, "context": chosen["context"], "wanted": wanted})
    if not any(note["blocks"] for note in notes) and _middle(speed) < BLOCKED_SPEED:
        notes.insert(0, {"code": "speed", "blocks": not insist, "speed": _middle(speed)})
    result = {
        "context": chosen["context"],
        "wanted_context": wanted,
        "cache_type": cache_type,
        "vram": dict(chosen["vram"], total=total, reserve=min(total, reserve["vram"]), free=free),
        "ram": dict(chosen["ram"], total=memory["total"], reserve=reserve["ram"], free=memory["free"]),
        "disk": dict(
            chosen["disk"],
            file=download or sum(facts["bytes"].values()),
            total=machine["disk"]["total"],
            free=machine["disk"]["free"],
            kind=machine["disk"]["kind"],
        ),
        "speed": None if any(note["blocks"] and note["code"] != "speed" for note in notes) else speed,
        # True when a figure behind the speed is a careful default, or when the header of the model is not known.
        "estimated": bool(facts.get("sketched")) or not known or not memory["speed"],
        "whole_on_card": chosen["whole"],
        "layers_on_card": chosen["layers_on_card"],
        "notes": notes,
    }
    result["level"] = _level(result, room)
    return result


def _make_way(placed, room, free):
    """Leave in the memory the experts that the programs open now keep out of the card.

    What the engine does at its start (`--fit-target`): a few more experts in the memory cost little, while a card
    filled past its free space slows everything down."""
    vram, ram = placed["vram"], placed["ram"]
    if free is None or not vram["experts"] or not ram["experts"]:
        return  # whole on the card: closing a program is worth it, and the note says so
    spare = max(0, room["ram"] - sum(ram.values()))
    moved = min(max(0, sum(vram.values()) - free), vram["experts"], spare)
    vram["experts"] -= moved
    ram["experts"] += moved


def _choose(tries, facts, experts_in_ram):
    """The longest conversation that leaves the whole model on the card, if it is comfortable; else, for a mixture of
    experts, the longest with everything a token reads on the card; else the longest that fits at all."""
    whole = next((placed for placed in tries if placed["whole"] and not placed["short"]), None)
    if whole and (whole["context"] >= COMFORT_CONTEXT or whole is tries[0]):
        return whole
    if facts["bytes"]["experts"] and experts_in_ram:
        spread = next(
            (
                placed
                for placed in tries
                if placed["layers_on_card"] == 1.0 and not placed["short"] and not placed["disk"]["experts"]
            ),
            None,
        )
        if spread and (not whole or spread["context"] > whole["context"]):
            return spread
    if whole:
        return whole
    fitting = [placed for placed in tries if not placed["short"]]
    if not fitting:
        return tries[-1]
    # Then what reads the disk the least, and among equals the most on the card. A few experts more on the disk are not felt:
    # a longer conversation is worth more than they are.
    unfelt = EXPERTS_UNFELT * facts["bytes"]["experts"]
    least = min(placed["disk"]["experts"] for placed in fitting)
    calm = [placed for placed in fitting if placed["disk"]["experts"] <= least + unfelt]
    return max(calm, key=lambda placed: round(placed["layers_on_card"], 2))  # the longest among equals: it comes first


def _notes(facts, chosen, machine, reserve, room, free, download, experts_in_ram, from_disk):
    notes = []

    def say(code, blocks, **figures):
        notes.append({"code": code, "blocks": blocks, **figures})

    disk, memory = machine["disk"], machine["memory"]
    if facts["kind"] != "model":
        say("part", True, kind=facts["kind"])
    if facts["missing_parts"] or facts["missing_bytes"]:
        say("incomplete", True, parts=facts["missing_parts"], bytes=facts["missing_bytes"])
    if download and disk["free"] is not None:
        needed = download + disk_room.KEPT  # what the download itself asks for
        if disk["free"] < needed:
            # Room is made in a minute and says nothing of what the machine can run: a warning, and the download itself
            # checks again (`disk_room.require`).
            say("disk", False, size=download, needed=needed, free=disk["free"])
        elif disk["free"] - download < reserve["disk"]:
            say("disk_reserve", False, left=disk["free"] - download, reserve=reserve["disk"])
    on_disk = chosen["disk"]["experts"]
    experts = facts["bytes"]["experts"]
    held = chosen["vram"]["experts"] + chosen["ram"]["experts"]
    lacking = max(0, round(EXPERTS_LEAST * experts) - held)
    if chosen["short"] or lacking:
        say("memory", True, short=chosen["short"] + lacking, room=room["vram"] + room["ram"])
    elif on_disk and not from_disk:
        say("memory", True, short=on_disk, room=room["vram"] + room["ram"])
    elif chosen["ram"]["experts"] and room["vram"] and not experts_in_ram:
        say("engine", True, bytes=chosen["ram"]["experts"])
    elif on_disk:
        kind = disk["kind"]
        if kind in ("hdd", "network"):
            say("slow_disk", True, kind=kind, bytes=on_disk)
        elif kind == "ssd" or (disk["read_speed"] and disk["read_speed"] < SLOW_DISK):
            say("slow_disk", False, kind=kind, bytes=on_disk, speed=disk["read_speed"])
        else:
            say("from_disk", False, bytes=on_disk)
    if chosen["disk"]["lazy"] and disk["kind"] in ("hdd", "network"):
        say("lazy_disk", False, kind=disk["kind"], bytes=chosen["disk"]["lazy"])
    if any(note["blocks"] for note in notes):
        return notes
    if room["vram"] and chosen["layers_on_card"] < 1.0:
        say("layers", False, share=chosen["layers_on_card"])
    on_card = sum(chosen["vram"].values())
    if free is not None and on_card > free:
        # The NVIDIA driver of Windows then uses the memory without a word, and everything slows down.
        say("card_busy", False, needed=on_card, free=free, silent=machine["silent_overflow"])
    in_ram = sum(chosen["ram"].values())
    if memory["free"] is not None and in_ram > memory["free"]:
        say("memory_busy", False, needed=in_ram, free=memory["free"])
    # Weights read through the file do not count there; the video memory, the conversation and the buffers do.
    promised = on_card + chosen["ram"]["conversation"] + chosen["ram"]["overhead"]
    if memory["commit_free"] is not None and promised > memory["commit_free"]:
        say("commit", False, needed=promised, free=memory["commit_free"])
    return notes


def _level(result, room):
    codes = {note["code"] for note in result["notes"]}
    if any(note["blocks"] for note in result["notes"]):
        return "blocked"
    middle = _middle(result["speed"])
    if middle < SLOW_SPEED or result["context"] < COMFORT_CONTEXT <= result["wanted_context"]:
        return "tight"
    # What other programs hold now (« card_busy »...) is a note, not a level: the machine is judged, not the moment.
    if codes & {"slow_disk", "from_disk", "layers"}:
        return "tight"
    used = sum(
        result["vram"].get(part, 0) for part in ("dense", "conversation", "experts", "vision", "draft", "overhead")
    )
    if result["whole_on_card"] and "context" not in codes and room["vram"] and used <= 0.75 * room["vram"]:
        return "great"
    return "good"
