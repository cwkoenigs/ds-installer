"""Rebuild the Mac distribution from this one repository, never a working wiki."""

import hashlib
import io
import json
import os
import subprocess
import tempfile
import tomllib
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
KIT = "Team-Knowledge-Mac"
INPUTS = ["pyproject.toml", "uv.lock", "structure.yaml", "scripts", "src", "mac", "dev"]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT).decode().strip()


def check_starter(folder):
    """The release is an empty starter, not an export of the maintainer's wiki."""
    config = tomllib.loads((folder / "knowledge.toml").read_text())
    state = json.loads((folder / "state/manifest.json").read_text())
    if (
        config["collection"]["provider"] != "local"
        or config["collection"].get("repositories")
        or config["knowledge"].get("repository")
        or config["knowledge"].get("url")
        or config.get("reference_sources")
        or state != {"projects": {}, "topics": {}}
        or {p.name for p in (folder / "wiki").iterdir()} != {"index.md", "log.md", "project-sources.md"}
        or {p.name for p in (folder / "standards").iterdir()} != {"README.md"}
        or {p.name for p in (folder / "state").iterdir()} != {"manifest.json"}
        or any((folder / name).exists() for name in ("library", "recipes", "seed.toml", "PACKAGE.json"))
    ):
        raise ValueError("Package only the empty Team Knowledge starter, never a team wiki.")


def snapshot(folder, ref):
    raw = subprocess.check_output(["git", "archive", "--format=zip", ref, "--", *INPUTS], cwd=ROOT)
    with ZipFile(io.BytesIO(raw)) as source:
        for entry in source.infolist():
            path = Path(entry.filename)
            if path.is_absolute() or ".." in path.parts:
                raise ValueError("Unexpected archive path")
            if entry.is_dir():
                continue
            mode = entry.external_attr >> 16
            if (
                mode not in (0, 0o100644, 0o100755)
                or {
                    ".git",
                    ".venv",
                    ".dev",
                    ".sites",
                    ".sources",
                    "work-documents",
                    "work-draft",
                    "__pycache__",
                    ".inputs",
                    ".projects",
                    ".runtime",
                    "public",
                }.intersection(path.parts)
                or any(p.startswith(".env") for p in path.parts)
                or path.suffix in {".pem", ".key", ".zip", ".pyc"}
            ):
                raise ValueError(f"Refusing private, generated or linked release input: {path}")
        source.extractall(folder)
    check_starter(folder / "src/tk")


def assemble(source, output, ref):
    kit = output.parent / KIT
    runtime = kit / "runtime"
    runtime.mkdir(parents=True)
    for name in ("Setup.command", "Walkthrough.command", "START-HERE.md", "tk", "ds-preview", "walkthrough.py"):
        (kit / name).write_bytes((source / "mac" / name).read_bytes())
    tk = kit / "team-knowledge"
    (source / "src/tk").rename(tk)
    files = {p.relative_to(tk).as_posix(): sha(p) for p in tk.rglob("*") if p.is_file()}
    (tk / "PACKAGE.json").write_text(
        json.dumps({"version": 1, "revision": ref, "files": files}, indent=2, sort_keys=True) + "\n"
    )
    subprocess.run(["uv", "--no-config", "build", "--wheel", "--out-dir", str(runtime)], cwd=source, check=True)
    (wheel,) = runtime.glob("*.whl")
    with ZipFile(wheel) as package:
        for name in (
            "ds/cli.py",
            "ds/structure.yaml",
            "ds/data/templates/ml/template.yaml",
            "canon_lib/ui_style.py",
            "canon_lib/widgets.py",
        ):
            if name not in package.namelist():
                raise ValueError(f"Missing {name} from the project CLI")
    deps = subprocess.check_output(
        [
            "uv",
            "--no-config",
            "export",
            "--locked",
            "--no-dev",
            "--no-emit-project",
            "--no-annotate",
            "--no-header",
            "--format",
            "requirements-txt",
        ],
        cwd=source,
        text=True,
    )
    if "git+" in deps or "file:" in deps:
        raise ValueError("Release dependencies must not rely on another checkout.")
    (runtime / "requirements.txt").write_text(deps.rstrip() + f"\n./{wheel.name} --hash=sha256:{sha(wheel)}\n")
    (kit / "REVISIONS.txt").write_text(f"ds {ref}\nteam-knowledge {ref}\nterminal-ui {ref}\n")
    sealed = [p for p in kit.rglob("*") if p.is_file() and (tk not in p.parents or p == tk / "PACKAGE.json")]
    (kit / "SHA256SUMS").write_text("".join(f"{sha(p)}  {p.relative_to(kit)}\n" for p in sorted(sealed)))
    with ZipFile(output, "x") as archive:
        for p in sorted(kit.rglob("*")):
            if p.is_file():
                entry = ZipInfo(p.relative_to(kit.parent).as_posix())
                entry.create_system = 3
                executable = p.suffix == ".command" or p.name in ("ds-preview", "tk", "team.py", "askpass", "start.sh")
                entry.external_attr = (0o100755 if executable else 0o100644) << 16
                archive.writestr(entry, p.read_bytes(), compress_type=ZIP_DEFLATED)


def build():
    if git("status", "--porcelain", "--", *INPUTS):
        raise SystemExit("Commit the source changes first. The release uses committed files only.")
    # Release-only and documentation commits do not change the source snapshot.
    ref = git("log", "-1", "--format=%H", "--", *INPUTS)
    dist = ROOT / "dist"
    if dist.is_symlink():
        raise SystemExit("Use a local dist directory.")
    dist.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dist) as stage:
        base = Path(stage)
        source = base / "source"
        snapshot(source, ref)
        archive = base / (KIT + ".zip")
        assemble(source, archive, ref)
        checksum = base / (archive.name + ".sha256")
        checksum.write_text(f"{sha(archive)}  {archive.name}\n")
        for file in (archive, checksum):
            os.replace(file, dist / file.name)
    print(f"Built {dist / archive.name} from {ref[:12]}. Nothing installed or pushed.")
