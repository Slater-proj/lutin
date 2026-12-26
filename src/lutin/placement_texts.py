"""The sentences of a placement (`placement.plan`): for each note, what stands in the way with its figures, and the ways
out, in the language of the interface. The plan itself holds no text."""

import re

from . import i18n as _i18n
from .i18n import t as _t

GIB = 1 << 30

# The ways out of a note, the first one first. The interface knows what each of them does.
WAYS = {
    "disk": ("free_disk", "smaller", "other_disk"),
    "disk_reserve": ("free_disk", "smaller"),
    "memory": ("smaller", "other_model", "reserve"),
    "engine": ("engine", "smaller"),
    "slow_disk": ("smaller", "other_disk"),
    "from_disk": ("smaller", "reserve"),
    "lazy_disk": ("other_disk",),
    "layers": ("smaller", "reserve"),
    "context": ("smaller",),
    "card_busy": ("close", "smaller"),
    "memory_busy": ("close", "smaller"),
    "commit": ("close", "smaller"),
    "speed": ("smaller", "other_model", "insist"),
    "incomplete": ("download_again",),
    "part": (),
}


def _size(value, exact=False):
    """A size for a sentence: one decimal under ten, or always when two close sizes are compared (`exact`), with the
    decimal comma in French."""
    amount = value / GIB
    text = f"{amount:.1f}" if exact or amount < 9.95 else f"{amount:.0f}"
    return text.replace(".", ",") if _i18n.language() == "fr" else text


size = _size  # the sentences of other modules write their sizes the same way


def _file(value):
    """A size on the disk, in billions of bytes: as on the card of the model and on the page of its download."""
    return _size(value * GIB / 1e9)


def _count(value):
    text = f"{value:,}"
    return text.replace(",", "\u202f") if _i18n.language() == "fr" else text


def _speed(value):
    text = f"{value:.1f}" if value < 9.95 else f"{value:.0f}"
    return text.replace(".", ",") if _i18n.language() == "fr" else text


def _disk_name(kind):
    return {
        "hdd": _t("un disque dur"),
        "network": _t("un dossier du réseau"),
        "ssd": _t("un SSD SATA"),
    }.get(kind, _t("ce disque"))


def _whole(text):
    """French puts a space before « : » and « % », and one before a unit: never the end of a line."""
    if _i18n.language() != "fr":
        return text
    return re.sub(r" (?=[:%?!;]|Go\b)", "\u00a0", text)


def sentence(note):
    """What the note says, in one or two sentences."""
    return _whole(_sentence(note))


def _sentence(note):
    code = note["code"]
    if code == "disk":
        return _t(
            "Attention : il prend {} Go et il reste {} Go sur le disque. Libère de l'espace avant de le télécharger."
        ).format(_file(note["size"]), _file(note["free"]))
    if code == "disk_reserve":
        return _t("Il ne restera que {} Go sur le disque, moins que les {} Go que tu veux garder.").format(
            _size(note["left"]), _size(note["reserve"])
        )
    if code == "memory":
        return _t(
            "Il manque {} Go de mémoire : la carte graphique et la mémoire vive en offrent {} à elles deux."
        ).format(_size(note["short"]), _size(note["room"]))
    if code == "engine":
        return _t("Ce moteur ne sait pas garder {} Go du modèle en mémoire vive : llama.cpp le fait.").format(
            _size(note["bytes"])
        )
    if code == "slow_disk" and note["blocks"]:
        return _t("{} Go du modèle seraient lus sur {} à chaque réponse : c'est trop lent pour lui.").format(
            _size(note["bytes"]), _disk_name(note["kind"])
        )
    if code in ("slow_disk", "from_disk"):
        if code == "slow_disk":
            return _t("{} Go du modèle seront lus sur {} pendant les réponses : elles seront lentes.").format(
                _size(note["bytes"]), _disk_name(note["kind"])
            )
        return _t(
            "{} Go du modèle ne tiennent pas en mémoire et seront lus sur le SSD : les réponses ralentissent."
        ).format(_size(note["bytes"]))
    if code == "lazy_disk":
        return _t(
            "Ce modèle lit une table de {} Go au fil des mots, et elle serait sur {} : mets-le sur un SSD."
        ).format(_size(note["bytes"]), _disk_name(note["kind"]))
    if code == "layers":
        return _t(
            "La carte graphique ne tient que {} % de ce qui travaille à chaque mot : le processeur fait le reste, plus lentement."
        ).format(round(100 * note["share"]))
    if code == "context":
        return _t("La conversation est limitée à {} jetons (tu en demandes {}) pour que le modèle tienne.").format(
            _count(note["context"]), _count(note["wanted"])
        )
    if code == "card_busy":
        if note["silent"]:
            return _t(
                "La carte graphique n'a que {} Go de libres et il en faut {} : ferme les programmes qui l'utilisent, sinon Windows déborde en mémoire vive sans le dire et tout ralentit."
            ).format(_size(note["free"], True), _size(note["needed"], True))
        return _t(
            "La carte graphique n'a que {} Go de libres et il en faut {} : ferme les programmes qui l'utilisent."
        ).format(_size(note["free"], True), _size(note["needed"], True))
    if code == "memory_busy":
        return _t("La mémoire vive n'a que {} Go de libres et il en faut {} : ferme quelques programmes.").format(
            _size(note["free"], True), _size(note["needed"], True)
        )
    if code == "commit":
        return _t(
            "Le système ne peut plus réserver que {} Go et le modèle en demande {} : ferme quelques programmes ou agrandis le fichier d'échange."
        ).format(_size(note["free"], True), _size(note["needed"], True))
    if code == "speed":
        return _t("Il répondrait à environ {} jetons par seconde : trop lent pour discuter.").format(
            _speed(note["speed"])
        )
    if code == "incomplete":
        if note["parts"]:
            return _t("Il manque {} fichiers de ce modèle.").format(note["parts"])
        return _t("Le fichier est incomplet : il manque {} Go.").format(_size(note["bytes"]))
    if code == "part":
        return _t("Ce fichier est une partie de modèle (image, prédiction ou réglage) : il ne répond pas tout seul.")
    raise KeyError(code)


def told(plan):
    """The notes of the plan, each with its `text` and its `ways`."""
    return [
        dict(note, text=sentence(note), ways=[way for way in WAYS[note["code"]] if way != "insist" or note["blocks"]])
        for note in plan["notes"]
    ]


def summary(plan):
    """One sentence for a list: where the model goes and how it answers."""
    return _whole(_summary(plan))


def _summary(plan):
    blocking = next((note for note in plan["notes"] if note["blocks"]), None)
    if blocking:
        return sentence(blocking)
    in_ram, on_disk = plan["ram"]["experts"], plan["disk"]["experts"]
    if plan["whole_on_card"]:
        place = _t("Tient en entier sur la carte graphique")
    elif not plan["vram"]["overhead"]:
        place = _t("Tourne sur le processeur, en mémoire vive")
    elif on_disk:
        place = _t("Réparti entre la carte graphique, la mémoire vive et le SSD")
    elif in_ram or plan["ram"]["conversation"]:
        place = _t("Réparti entre la carte graphique et la mémoire vive")
    else:
        place = _t("Tient sur la carte graphique")
    if plan.get("measured"):
        return _t("{} : {} jetons par seconde mesurés ici, conversation de {} jetons.").format(
            place, _speed(plan["measured"]["speed"]), _count(plan["context"])
        )
    low, high = (_speed(value) for value in plan["speed"])
    if low == high:
        return _t("{} : environ {} jetons par seconde, conversation de {} jetons.").format(
            place, low, _count(plan["context"])
        )
    return _t("{} : {} à {} jetons par seconde, conversation de {} jetons.").format(
        place, low, high, _count(plan["context"])
    )
