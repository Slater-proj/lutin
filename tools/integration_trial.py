"""Play the integration trial's fixed task set on both paths and read the records against the thresholds (ADR 0034).

    python tools/integration_trial.py acestep            # both paths, the add-on first
    python tools/integration_trial.py comfyui --paths mcp

Run it on the machine being measured, with the service already running and the add-on set up in Lutin (the same data
folder: `LUTIN_DONNEES` when set). The path is chosen in this process only: the saved setting is never changed. Each
generation is recorded by the add-on itself in `integration_trial.jsonl`; this script prints, per path, the share
completed, the median time, the peak memory of the server and the approvals, then each threshold it can read. A measure
it cannot take is printed « non mesuré » (graphics memory without `nvidia-smi`, maintenance and security, which the
tests and the review give).
"""

import argparse
import contextlib
import json
import shutil
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TASKS = ROOT / "tests" / "fixtures" / "integration_trial.json"
NOT_MEASURED = "non mesuré"
SERVER_RAM_MAX = 80 * 1024 * 1024
GPU_MARGIN = 0.03
FIRST_EXTRA_S, NEXT_EXTRA_S = 2.0, 0.5


def lutin():
    """Lutin's modules, from the installed package or from this checkout."""
    try:
        import lutin  # noqa: F401
    except ImportError:
        sys.path.insert(0, str(ROOT / "src"))
    from lutin import addons, addons_acestep, addons_comfyui, core, integration_trial  # noqa: F401

    return sys.modules["lutin"]


def load_tasks(service, path=TASKS):
    data = json.loads(Path(path).read_bytes().decode("utf-8"))
    if data.get("format") != 1:
        raise SystemExit("unknown task set format")
    return data[service]


@contextlib.contextmanager
def setup(service, name):
    """The condition a failure task needs, put back afterwards."""
    pkg = lutin()
    if service == "acestep" and name == "service_stopped":
        ace = pkg.addons_acestep
        real = ace._port
        ace._port = lambda: 1  # nothing listens on port 1
        try:
            yield
        finally:
            ace._port = real
    elif service == "acestep" and name == "short_wait":
        ace = pkg.addons_acestep
        real = ace.WAIT_MAX_S
        ace.WAIT_MAX_S = 1
        try:
            yield
        finally:
            ace.WAIT_MAX_S = real
    elif service == "comfyui" and name in ("unknown_node", "short_wait"):
        real = pkg.addons.stream

        def stream(ident, *args, **kwargs):
            config = json.loads(json.dumps(real(ident, *args, **kwargs)))
            if ident != "comfyui":
                return config
            for workflow in (config.get("workflows") or {}).values():
                if name == "unknown_node" and isinstance(workflow, dict):
                    workflow["999"] = {"class_type": "LutinTrialNodeThatDoesNotExist", "inputs": {}}
            if name == "short_wait":
                for kind in (config.get("parametres") or {}).values():
                    kind["delai"] = 1
            return config

        pkg.addons.stream = stream
        try:
            yield
        finally:
            pkg.addons.stream = real
    else:
        yield


class GpuPeak:
    """The most graphics memory used while the block runs, read every half second from `nvidia-smi`; None without it."""

    def __init__(self):
        self.exe, self.peak, self.stop = shutil.which("nvidia-smi"), None, threading.Event()

    def _read(self):
        try:
            out = subprocess.run(
                [self.exe, "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=5,
            ).stdout
            return sum(int(x) for x in out.split() if x.strip().isdigit()) * 1024 * 1024
        except (OSError, ValueError, subprocess.SubprocessError):
            return None

    def _loop(self):
        while not self.stop.wait(0.5):
            used = self._read()
            if used is not None:
                self.peak = max(self.peak or 0, used)

    def __enter__(self):
        if self.exe:
            threading.Thread(target=self._loop, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.stop.set()


def play(service, tasks, paths, before_each=None):
    """Run each task once per path. Returns {path: {"tasks": [...], "gpu_peak": bytes or None}}."""
    pkg = lutin()
    trial = pkg.integration_trial
    tool = {"acestep": pkg.addons_acestep.music_tool, "comfyui": pkg.addons_comfyui.generate_tool}[service]
    real_choice = trial.chosen_path
    results = {}
    try:
        for path in paths:
            trial.chosen_path = lambda _service, chosen=path: chosen
            done = []
            with GpuPeak() as gpu:
                for task in tasks:
                    approvals = []
                    ctx = {"accord": lambda *a, seen=approvals, **k: seen.append(a[0]) or True, "conv": {}}
                    if before_each:
                        before_each(task)
                    began = time.monotonic()
                    with setup(service, task.get("setup")):
                        try:
                            text = tool(dict(task["args"]), ctx)
                        except pkg.core.ToolError as error:
                            text = str(error)
                    # the add-on's own line says how it went (ComfyUI says a failure as text, not as an error)
                    last = (trial.records() or [{}])[-1]
                    outcome = "ok" if last.get("ok") else "error"
                    done.append(
                        {
                            "name": task["name"],
                            "expect": task["expect"],
                            "outcome": outcome,
                            "seconds": round(time.monotonic() - began, 2),
                            "approvals": len(approvals),
                            "text": text[:200],
                        }
                    )
            results[path] = {"tasks": done, "gpu_peak": gpu.peak}
            trial.close(service)
    finally:
        trial.chosen_path = real_choice
    return results


def judge(service, results, records):
    """The thresholds of ADR 0034 that these runs can read: [(criterion, verdict, detail)]."""
    out = []
    by = {path: r["tasks"] for path, r in results.items()}
    if not {"addon", "mcp"} <= set(by):
        return [("all", NOT_MEASURED, "both paths are needed to compare")]
    completed = {p: sum(1 for t in by[p] if t["expect"] == "ok" and t["outcome"] == "ok") for p in by}
    failures_said = all(t["outcome"] == "error" for t in by["mcp"] if t["expect"] == "error")
    ok = completed["mcp"] >= completed["addon"] and failures_said
    out.append(("success", "pass" if ok else "fail", f"addon {completed['addon']}, mcp {completed['mcp']}"))
    peaks = [r.get("peak_bytes") or 0 for r in records if r.get("service") == service and r.get("path") == "mcp"]
    peak = max(peaks, default=0)
    out.append(
        ("server RAM", ("pass" if peak <= SERVER_RAM_MAX else "fail") if peak else NOT_MEASURED, f"{peak // 2**20} MB")
    )
    gpu = {p: results[p]["gpu_peak"] for p in results}
    if gpu["addon"] and gpu["mcp"]:
        verdict = "pass" if gpu["mcp"] <= gpu["addon"] * (1 + GPU_MARGIN) else "fail"
        out.append(("graphics memory", verdict, f"addon {gpu['addon'] // 2**20} MB, mcp {gpu['mcp'] // 2**20} MB"))
    else:
        out.append(("graphics memory", NOT_MEASURED, "no nvidia-smi"))
    times = {p: [t["seconds"] for t in by[p] if t["outcome"] == "ok"] for p in by}
    if times["addon"] and times["mcp"]:
        first_ok = times["mcp"][0] <= times["addon"][0] + FIRST_EXTRA_S
        rest = (
            statistics.median(times["mcp"][1:] or times["mcp"])
            <= statistics.median(times["addon"][1:] or times["addon"]) + NEXT_EXTRA_S
        )
        out.append(
            (
                "time",
                "pass" if first_ok and rest else "fail",
                f"medians {statistics.median(times['addon'])} s / {statistics.median(times['mcp'])} s",
            )
        )
    else:
        out.append(("time", NOT_MEASURED, "no completed request"))
    approvals = {p: [t["approvals"] for t in by[p]] for p in by}
    out.append(
        ("approvals", "pass" if set(approvals["mcp"]) == {1} == set(approvals["addon"]) else "fail", str(approvals))
    )
    out.append(("maintenance", NOT_MEASURED, "lines and upstream breakages: read at the end date"))
    out.append(("security", NOT_MEASURED, "the security tests run on both paths in the test suite"))
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("service", choices=("acestep", "comfyui"))
    parser.add_argument("--paths", default="addon,mcp")
    parser.add_argument("--tasks", default=str(TASKS))
    args = parser.parse_args(argv)
    paths = [p for p in args.paths.split(",") if p in ("addon", "mcp")]
    results = play(args.service, load_tasks(args.service, args.tasks), paths)
    for path, r in results.items():
        print(f"== {args.service}, path {path}")
        for t in r["tasks"]:
            print(
                f"  {t['name']:<28} {t['outcome']:<6} (expected {t['expect']}) {t['seconds']:>7} s  approvals {t['approvals']}"
            )
    print("== thresholds (ADR 0034)")
    for criterion, verdict, detail in judge(args.service, results, lutin().integration_trial.records()):
        print(f"  {criterion:<16} {verdict:<12} {detail}")


if __name__ == "__main__":
    main()
