"""Which GGUF files are models, and which files make one model.

A repository of GGUF files also holds parts that a model uses but that cannot run alone: the image projector (`mmproj`),
the importance matrix of the i1 repositories (`.imatrix.gguf`) and the head of multi-token prediction (`mtp-…`, or the
drafters `dflash-…` and `dspark-…`: small files beside a large model, used to speed it up). None of them is offered as a
precision to download nor listed as an installed model: in 2.0.0rc1 the 2 GB head of a 35B model was advised as « the
one that fits » and llama-server refused to start on it.

A large model is published in several files, « name-00001-of-00003.gguf » and the next ones: llama.cpp opens the first
and finds the others beside it by their names. Such a set is one model everywhere in Lutin: its size is the sum of its
files, and its name is the one before the numbers.
"""

import re

_PART = re.compile(r"mmproj|imatrix|(?:^|[/\\])(?:mtp|dflash|dspark)[-_.]", re.IGNORECASE)
_SPLIT = re.compile(r"-(\d{5})-of-(\d{5})(?=\.gguf$|$)", re.IGNORECASE)
MAX_FILES = 1000
# The precision a file says in its name: « Q4_K_M », « UD-IQ2_XXS », « bf16 ».
_PRECISION = re.compile(
    r"(?:^|[-_.])((?:ud-)?(?:i?q\d{1,2}(?:_[a-z0-9]{1,4}){0,3}|bf16|f16|f32|fp16|tq\d_\d|mxfp4))(?=$|[-_.])",
    re.IGNORECASE,
)


def is_model_file(name):
    """True when the GGUF file `name` (a path or a file name) is a model, False for a part of one."""
    return not _PART.search(str(name))


def split_of(name):
    """(place of this file in its set, files of the set), or (1, 1) for a model in one file."""
    found = _SPLIT.search(str(name))
    if not found:
        return 1, 1
    place, total = int(found.group(1)), int(found.group(2))
    return (place, total) if 1 <= place <= total <= MAX_FILES else (1, 1)


def whole_name(name):
    """`name` without the numbers of a set: « a-00001-of-00002.gguf » gives « a.gguf »."""
    return _SPLIT.sub("", str(name)) if split_of(name)[1] > 1 else str(name)


def files_of(name):
    """The names of every file of the set `name` belongs to, in order; itself alone for a model in one file."""
    _place, total = split_of(name)
    if total == 1:
        return [str(name)]
    return [_SPLIT.sub(f"-{number:05d}-of-{total:05d}", str(name)) for number in range(1, total + 1)]


def weight(path):
    """The bytes of the model whose first file is at `path`, all its files together. The first one alone says nothing: it
    is often a few megabytes of header in front of a hundred gigabytes. OSError when the first file cannot be read."""
    first, *others = [path.with_name(name) for name in files_of(path.name)]
    return first.stat().st_size + sum(other.stat().st_size for other in others if other.is_file())


def grouped(sizes):
    """{name of the first file: size of the whole model} from {name of a file: its size}.

    What is not a model is left out, and so is a set with a file missing: it cannot run."""
    found = {}
    for name in sizes:
        if not is_model_file(name) or split_of(name)[0] != 1:
            continue
        files = files_of(name)
        if all(file in sizes for file in files):
            found[name] = sum(sizes[file] for file in files)
    return found


def projector_name(name):
    """The name Lutin gives the image projector of the model file `name`, beside it."""
    return "mmproj-" + whole_name(name)


def projector_of(path):
    """The image projector downloaded with the model at `path`, or None."""
    beside = path.with_name(projector_name(path.name))
    return beside if beside.is_file() else None


def precision_of(name):
    """The precision the file `name` says in its name, "" when it says none."""
    found = _PRECISION.search(
        re.sub(r"\.gguf$", "", whole_name(re.split(r"[/\\]", str(name))[-1]), flags=re.IGNORECASE)
    )
    return found.group(1).upper() if found else ""


def projector_near(path):
    """The image projector of a model another tool put at `path`, or None: the one Lutin names after the model, else the
    best one of the folder when every other file there is the same model (in one precision or several)."""
    own = projector_of(path)
    if own:
        return own
    try:
        files = [file.name for file in path.parent.iterdir() if file.suffix.lower() == ".gguf" and file.is_file()]
    except OSError:
        return None
    models = {_PRECISION.sub("", whole_name(name).lower()[: -len(".gguf")]) for name in files if is_model_file(name)}
    found = projector_in(files) if len(models) == 1 else ""
    return path.with_name(found) if found else None


def projector_in(names):
    """The image projector to take among the files `names` of a repository, "" when it has none.

    One in 16 bits first (what every version of llama.cpp reads), never the double-size F32 when there is a choice."""

    def rank(name):
        text = name.lower()
        order = 0 if "bf16" not in text and "f16" in text else 1 if "bf16" in text else 3 if "f32" in text else 2
        return order, name.count("/"), name

    return min((name for name in names if "mmproj" in name.lower()), key=rank, default="")


def first_file(folder, name):
    """The file to open for the installed model `name` (without « .gguf ») under `folder`: its only file, or the first of
    its set. The path of the single file when there is neither, for the caller to say that it is missing."""
    single = folder / (str(name) + ".gguf")
    if single.is_file():
        return single
    try:
        beside = [path for path in single.parent.iterdir() if path.suffix.lower() == ".gguf"]
    except (OSError, ValueError):
        return single
    for path in sorted(beside):
        if split_of(path.name)[0] == 1 and split_of(path.name)[1] > 1 and whole_name(path.name) == single.name:
            return path
    return single
