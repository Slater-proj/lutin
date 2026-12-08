"""Which GGUF files are models.

A repository of GGUF files also holds parts that a model uses but that cannot run alone: the image projector (`mmproj`),
the importance matrix of the i1 repositories (`.imatrix.gguf`) and the head of multi-token prediction (`mtp-…`, a small
file beside a large model, used to speed it up). None of them is offered as a precision to download nor listed as an
installed model: in 2.0.0rc1 the 2 GB head of a 35B model was advised as « the one that fits » and llama-server refused
to start on it.
"""

import re

_PART = re.compile(r"mmproj|imatrix|(?:^|[/\\])mtp[-_.]", re.IGNORECASE)


def is_model_file(name):
    """True when the GGUF file `name` (a path or a file name) is a model, False for a part of one."""
    return not _PART.search(str(name))
