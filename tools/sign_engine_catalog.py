"""Sign the engine catalog, or check an already signed one.

    python tools/sign_engine_catalog.py                 # signs tools/moteurs.source.json -> src/lutin/data/moteurs.json
    python tools/sign_engine_catalog.py --verifier      # checks src/lutin/data/moteurs.json (exit code 1 if it is refused)
    python tools/sign_engine_catalog.py --cle 2026b     # signs with the other key (rotation)

The private key (a 32-byte seed in hexadecimal) stays OUT of the repository: by default ~/.lutin-signature/cle-a.seed
for the key "2026a", cle-b.seed for "2026b" (`--graine` names another file). See docs/ENGINE_CATALOG.md."""

import argparse
import json
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "src"))

from lutin import engine_catalog as cm  # noqa: E402

SOURCE = RACINE / "tools" / "moteurs.source.json"


def signer_fichier(source, destination, cle, graine):
    """Sign the catalog read from `source` with the key in `graine`; write it to `destination`, return the envelope."""
    catalogue = cm.validate(json.loads(Path(source).read_text(encoding="utf-8")))
    enveloppe = cm.sign(catalogue, bytes.fromhex(Path(graine).read_text(encoding="utf-8").strip()), cle)
    cm.check(enveloppe)  # never publish a file that Lutin would refuse
    Path(destination).write_text(
        json.dumps(enveloppe, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n"
    )
    return enveloppe


def principal(argv=None):
    """Command-line entry point: sign the catalog, or check the shipped one with `--verifier`; returns the exit code."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows console in cp1252
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--verifier", action="store_true", help="vérifier le catalogue livré au lieu de le signer")
    parser.add_argument("--cle", default="2026a", help="identifiant de la clé (2026a ou 2026b)")
    parser.add_argument(
        "--graine", help="fichier de la clé privée (par défaut ~/.lutin-signature/cle-a.seed ou cle-b.seed)"
    )
    parser.add_argument("--source", default=str(SOURCE))
    parser.add_argument("--destination", default=str(cm.SHIPPED_FILE))
    args = parser.parse_args(argv)
    if args.verifier:
        try:
            catalog = cm.read_file(args.destination)
        except (OSError, ValueError) as e:
            print(f"✘ catalogue refusé : {e}")
            return 1
        print(
            "✔ catalogue valide et bien signé (version {}, {} moteurs)".format(
                catalog["version"], len(catalog["moteurs"])
            )
        )
        return 0
    seed_path = args.graine or str(Path.home() / ".lutin-signature" / ("cle-%s.seed" % args.cle[-1]))
    if not Path(seed_path).is_file():
        print(f"✘ clé privée introuvable : {seed_path}")
        return 1
    envelope = signer_fichier(args.source, args.destination, args.cle, seed_path)
    print(
        "✔ signé avec la clé {} : {} ({} moteurs)".format(
            args.cle, args.destination, len(envelope["catalogue"]["moteurs"])
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(principal())
