"""`python -m lutin.cli`: the same as `lutin` (the module `lutin/cli.py` ran `main` when started as a script)."""

import sys

from . import main

sys.exit(main())
