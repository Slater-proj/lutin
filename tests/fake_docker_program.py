"""A fake docker program for the tests of the Docker workspace (V2 X-2): a wrapper that starts
tests/fixtures/fake_docker.py with a state folder of its own, and reads what the fake recorded."""

import json
import os
import sys
import tempfile
from pathlib import Path

FAKE = Path(__file__).resolve().parent / "fixtures" / "fake_docker.py"


class FakeDocker:
    """A fake docker program: a wrapper that starts the fake with a state folder of its own."""

    def __init__(self, behavior=None):
        self.state = Path(tempfile.mkdtemp(prefix="fake-docker-"))
        self.set(behavior or {})
        if os.name == "nt":
            self.exe = self.state / "docker.cmd"
            body = f'@echo off\r\n"{sys.executable}" "{FAKE}" "{self.state}" %*\r\n'
        else:
            self.exe = self.state / "docker"
            body = f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "{self.state}" "$@"\n'
        self.exe.write_bytes(body.encode("utf-8"))
        self.exe.chmod(0o755)

    def set(self, behavior):
        (self.state / "behavior.json").write_bytes(json.dumps(behavior).encode("utf-8"))

    def calls(self):
        path = self.state / "calls.jsonl"
        if not path.is_file():
            return []
        return [json.loads(line) for line in path.read_bytes().decode("utf-8").splitlines() if line]

    def where(self, *words):
        """The calls whose first arguments are `words`: their argument lists."""
        return [c["argv"] for c in self.calls() if c["argv"][: len(words)] == list(words)]

    def containers(self):
        path = self.state / "world.json"
        return json.loads(path.read_bytes().decode("utf-8"))["containers"] if path.is_file() else {}

    def beat(self):
        path = self.state / "exec.beat"
        return float(path.read_bytes().decode("utf-8")) if path.is_file() else 0.0
