"""Run the editable source, not the workstation installation or the previous archive."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from canon_lib import ui_style, widgets
from ds import create, dev
from scripts import release

ROOT = Path(__file__).resolve().parents[1]


def ok(process):
    assert not process.returncode, process.stdout + process.stderr
    value = json.loads(process.stdout)
    assert value["ok"]
    return value["data"]


def test_checkout_owns_cli_and_ui(lab):
    for module in (ui_style, widgets, create):
        assert Path(module.__file__).resolve().is_relative_to(ROOT / "src")
    info = ok(lab.ds("--json", "doctor"))
    assert info["mode"] == "fake" and not info["network_checked"]
    assert dev.checkout(ROOT) == ROOT
    details = ok(lab.ds("--json", "dev", "inspect", "deploy", "job", "--repo", str(ROOT)))
    assert "deploy.JOB" in details["flows"]
    assert "artifacts.build_image" in details["steps"]
    assert not lab.events()


@pytest.mark.parametrize("kind", ["analysis", "ml", "python-cli", "python-package", "streamlit-app"])
def test_template_preview_matches_files(lab, kind):
    args = ("create", "work-demo", "--type", kind, "--no-install", "--no-git")
    expected = ok(lab.ds("--json", *args, "--dry-run"))
    folder = lab.code / "work-demo"
    assert not folder.exists()
    ok(lab.ds("--json", *args))
    assert sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()) == expected["files"]
    assert not lab.events()
    if kind == "ml":
        result = subprocess.check_output(
            [sys.executable, "-B", "-m", "work_demo.job"], cwd=folder / "src", text=True, env=lab.env
        )
        assert json.loads(result) == {"count": 3, "sum": 16, "status": "complete"}


def test_release_rejects_a_nonempty_wiki(tmp_path):
    copy = tmp_path / "starter"
    shutil.copytree(ROOT / "src/tk", copy)
    release.check_starter(copy)
    (copy / "wiki" / "internal.md").write_text("not release material")
    with pytest.raises(ValueError, match="empty"):
        release.check_starter(copy)
