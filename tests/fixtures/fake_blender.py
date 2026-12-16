"""A fake `blender` command line for tests/test_blender.py: it answers like Blender's (ADR 0045) and never runs Blender.

It notes each call (its arguments) in `calls.jsonl` beside it, and reads `behaviour.json` beside it: {"version": "4.2.1",
"exit": 0}. `--version` prints the version; `-o PATH -F PNG -f N` writes a PNG at PATH with `####` replaced by the frame;
`--python FILE` runs FILE with a small stand-in for `bpy` (a scene, and `ops.wm.save_as_mainfile` writing a file), and
with `--python-exit-code 1` a script that fails ends the program with 1, as Blender does.
"""

import json
import sys
import traceback
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def main(argv):
    with open(HERE / "calls.jsonl", "a", encoding="utf-8") as log:
        log.write(json.dumps(argv) + "\n")
    try:
        behaviour = json.loads((HERE / "behaviour.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        behaviour = {}
    if "--version" in argv:
        print("Blender " + behaviour.get("version", "4.2.1") + "\n\tbuild date: 2026-01-01")
        return int(behaviour.get("exit", 0))
    blend = next((a for a in argv if a.endswith(".blend")), "")
    if blend and not Path(blend).is_file():
        print("Error: Cannot read file '" + blend + "': No such file or directory")
        return 1
    if "-f" in argv:
        pattern = argv[argv.index("-o") + 1]
        frame = int(argv[argv.index("-f") + 1])
        target = Path(pattern.replace("####", "%04d" % frame) + ".png")
        if behaviour.get("render_fails"):
            print("Error: no camera found in scene")
            return 0  # Blender ends with 0 even when nothing was rendered
        target.write_bytes(PNG)
        print("Saved: '" + str(target) + "'")
        return 0
    if "--python" in argv:
        script = Path(argv[argv.index("--python") + 1])
        bpy = types.ModuleType("bpy")

        def save_as_mainfile(filepath):
            Path(filepath).write_bytes(b"BLENDER-v402" + b"\x00" * 32)

        bpy.ops = types.SimpleNamespace(wm=types.SimpleNamespace(save_as_mainfile=save_as_mainfile))
        cube = types.SimpleNamespace(
            name="Cube", type="MESH", location=(0, 0, 1), dimensions=(2, 2, 2), material_slots=[], parent=None
        )
        render = types.SimpleNamespace(engine="CYCLES", resolution_x=1920, resolution_y=1080, resolution_percentage=100)
        scene = types.SimpleNamespace(
            name="Scene", objects=[cube], camera=None, frame_start=1, frame_end=250, render=render
        )
        bpy.context = types.SimpleNamespace(scene=scene)
        bpy.data = types.SimpleNamespace(materials=[], collections=[])
        sys.modules["bpy"] = bpy
        try:
            exec(compile(script.read_text(encoding="utf-8"), str(script), "exec"), {"__name__": "__main__"})  # noqa: S102
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            if "--python-exit-code" in argv:
                return int(argv[argv.index("--python-exit-code") + 1])
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
