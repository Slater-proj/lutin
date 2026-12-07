"""A demonstration machine for the Health screen: fixed measures, a few loaded models, the latest answers and the turns of a week.

Used by the browser test of the screen and by the script that takes its pictures. Nothing here reads the computer that runs
it: every source the screen asks (memory, graphics card, disks, the observatory, the local metrics) is replaced by fixed
figures. `patches(A)` returns started-by-the-caller patches of the core module `A` (`lutin.core`)."""

from unittest import mock

GB = 1024**3


def measures(ram_free=3 * GB):
    return {
        "ram": {"total": 32 * GB, "libre": ram_free, "engagement_libre": 40 * GB},
        "vram": {"nom": "RTX 4070", "total": 12 * GB, "utilise": 9 * GB, "libre": 3 * GB},
        "comfy": {},
        "disques": {
            "Ollama (modèles)": {"libre": 120 * GB, "total": 931 * GB, "racine": "D:\\"},
            "Projet": {"libre": 400 * GB, "total": 931 * GB, "racine": "C:\\"},
            "Données de l'assistant": {"libre": 400 * GB, "total": 931 * GB, "racine": "C:\\"},
        },
        "donnees_octets": int(1.2 * GB),
    }


def answers(count=30):
    """`count` answers of the observatory, the most recent first (as `observatory.read` gives them)."""
    events = []
    for n in range(1, count + 1):
        speed = 38.0 + (n * 7) % 17 - (12 if n % 9 == 0 else 0)
        events.append(
            {
                "type": "tour",
                "quand": "2026-12-05 %02d:%02d:00" % (8 + n // 6, (n * 9) % 60),
                "modele": "qwen3:8b" if n % 4 else "gemma4:12b",
                "machine": "",
                "jetons": 120 + (n * 37) % 400,
                "tok_s": speed,
                "duree_s": round(3 + (n * 5) % 11 / 2, 1),
            }
        )
    for name, ok in (("lire", True), ("lire", True), ("ecrire", True), ("commande", False)):
        events.append({"type": "outil", "quand": "2026-12-05 12:00:00", "outil": name, "ok": ok, "duree_ms": 40})
    return list(reversed(events))


def metrics_of_a_week(*_args, **_kwargs):
    return {
        "events": 400,
        "conversations": 9,
        "turns": {
            "count": 48,
            "by_outcome": {"completed": 41, "failed": 4, "stopped": 3},
            "seconds": {"count": 48, "total": 400.0, "mean": 8.3, "max": 41.0},
        },
        "tools": {},
        "models": {},
        "engines": {},
        "failures": {},
        "stages": {},
        "tokens": {"generated": 21000, "context_peak": 6000, "model_calls": 60},
        "model_seconds": {"count": 0, "total": 0.0, "mean": None, "max": None},
    }


def selftest(profond=False):
    results = [
        {"nom": "Ollama répond", "ok": True, "important": True, "detail": "3 modèle(s) installé(s)", "duree": 0.1},
        {
            "nom": "Écriture dans les données",
            "ok": True,
            "important": True,
            "detail": "écriture, relecture",
            "duree": 0.0,
        },
        {
            "nom": "Recherche web",
            "ok": False,
            "important": False,
            "detail": "DuckDuckGo n'a rien renvoyé",
            "duree": 2.1,
        },
    ]
    return {"ok": True, "resultats": results, "profond": bool(profond)}


def patches(A):
    from lutin import loaded_resources, metrics, observatory, schema_migrations

    resources = {
        "ram": {"total": 32 * GB, "libre": 3 * GB, "engagement_libre": 40 * GB},
        "vram": {"nom": "RTX 4070", "total": 12 * GB, "utilise": 9 * GB, "libre": 3 * GB},
        "programmes": [],
        "charges": [
            {
                "id": "ollama:qwen3:8b",
                "genre": "ollama",
                "moteur": "Ollama",
                "nom": "qwen3:8b",
                "taille": 5 * GB,
                "detail": "",
                "dechargeable": True,
            }
        ],
    }
    return [
        mock.patch.object(A, "system_measures", lambda: measures()),
        mock.patch.object(loaded_resources, "state", lambda: resources),
        mock.patch.object(observatory, "read", lambda n=400: answers()[:n]),
        mock.patch.object(metrics, "compute", metrics_of_a_week),
        mock.patch.object(schema_migrations, "has", lambda *names, **kw: True),
    ]
