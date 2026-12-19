"""Disposable projects for both the CLI tests and generated command tests."""

import json
import os
import subprocess
import sys

import pytest


class Lab:
    def __init__(self, folder):
        self.code = folder / "projects"
        self.simulation = folder / "simulation"
        for path in (self.code, self.simulation):
            path.mkdir()
        self.env = {
            "HOME": str(folder),
            "PATH": os.environ["PATH"],
            "LANG": "en_US.UTF-8",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_ALLOW_PROTOCOL": "file",
            "DS_FAKE": str(self.simulation),
            "DS_PROJECTS_DIR": str(self.code),
            "DS_WORKSPACE": str(folder),
            "DS_CLI_NAME": "ck",
        }

    def ds(self, *args):
        return subprocess.run(
            [sys.executable, "-B", "-m", "ds", *args],
            cwd=self.code,
            env=self.env,
            text=True,
            capture_output=True,
            timeout=20,
            check=False,
        )

    def events(self):
        file = self.simulation / "events.jsonl"
        return [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []


@pytest.fixture
def lab(tmp_path):
    return Lab(tmp_path)
