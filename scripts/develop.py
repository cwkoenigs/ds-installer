"""Run editable tools against an ignored local wiki and simulated infrastructure."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from ds import create

ROOT = Path(__file__).resolve().parents[1]
TK = ROOT / "src/tk"
DATA = ROOT / ".dev"


def generate(*, check):
    """The wiki starter uses the same Python files, minus the deployment-only service."""
    subprocess.run([sys.executable, "scripts/structure.py", *(["--check"] if check else [])], check=True)
    path = TK / "templates/portable.json"
    bundle = json.loads(path.read_text())
    for spec in bundle["starters"].values():
        kind = spec["source"]
        tokens = {"pkg": "{{package}}", "tag": create.TAG, "description": create.manifest(kind)["description"]}
        spec["files"] = {
            name.replace("__pkg__", "__package__"): create.fill(file.read_text(), tokens)
            for name, file in create.template_files(kind).items()
            if name.endswith(".py") and not (kind == "ml" and name == "src/__pkg__/service.py")
        }
    if check and bundle != json.loads(path.read_text()):
        raise SystemExit("Scaffolds changed. Run ./dev refresh before committing.")
    if not check:
        path.write_text(json.dumps(bundle, indent=2, sort_keys=True) + "\n")


def environment():
    wiki = DATA / "wiki"
    projects = DATA / "projects"
    fake = DATA / "simulation"
    for path in (DATA, projects, fake, wiki, DATA / "defaults.yaml"):
        if path.is_symlink():
            raise SystemExit(f"Refusing linked development folder: {path}")
    for path in (projects, fake):
        path.mkdir(parents=True, mode=0o700, exist_ok=True)
    if not wiki.exists():
        sys.path.insert(0, str(TK))
        import team

        # Only the clean starter's data, never a developer's active wiki or credentials.
        files = {}
        for name in (
            "knowledge.toml",
            ".gitignore",
            "wiki",
            "state",
            "standards",
            "templates",
            "record.md",
            "DEPLOY.md",
            "OPERATIONS.md",
            "WORK-SEED.md",
        ):
            item = TK / name
            for p in item.rglob("*") if item.is_dir() else [item]:
                if p.is_file() and not p.is_symlink():
                    files[p.relative_to(TK).as_posix()] = p.read_bytes()
        with tempfile.TemporaryDirectory(dir=DATA) as tmp:
            target = Path(tmp) / "wiki"
            target.mkdir()
            team.initial_commit(target, files, "main")
            target.rename(wiki)
    if not (wiki / ".git").is_dir() or not (wiki / "knowledge.toml").is_file():
        raise SystemExit("Development wiki incomplete. Move .dev/wiki aside and rerun ./dev.")
    env = dict(
        os.environ,
        DS_TK=str(TK / "tk"),
        DS_CLI_NAME="ck",
        DS_PROJECTS_DIR=str(projects),
        DS_WORKSPACE=str(DATA),
        DS_FAKE=str(fake),
        TK_READER_WORKSPACE=str(wiki),
        PYTHONDONTWRITEBYTECODE="1",
    )
    # Isolate project defaults and history but keep the normal Python/uv caches available.
    env["DS_DEFAULTS"] = str(DATA / "defaults.yaml")
    defaults = DATA / "defaults.yaml"
    if not defaults.exists():
        defaults.write_text("create:\n  python_version: '3.12'\n  base_path: ''\ndeploy: {}\n")
    return env


def main():
    action, *args = sys.argv[1:] or ["check"]
    if action in ("ck", "tk"):
        env = environment()
        cmd = [sys.executable, "-B", "-m", "ds"] if action == "ck" else [str(TK / "tk")]
        if action == "tk" and args[:1] == ["status"]:
            os.chdir(env["TK_READER_WORKSPACE"])
        os.execve(cmd[0], cmd + args, env)
    if args or action not in ("check", "refresh", "test", "build"):
        raise SystemExit("Usage: ./dev [ck ... | tk ... | refresh | test | build]")
    generate(check=action != "refresh")
    if action == "refresh":
        print("Updated structure.yaml and the wiki's portable project templates.")
        return
    if action == "build":
        import release

        release.build()
        return
    if action == "test":
        subprocess.run([sys.executable, "-m", "pytest", "-q"], check=True)
        subprocess.run(
            [
                "uv",
                "--no-config",
                "run",
                "--no-project",
                "--python",
                "3.12",
                "--with-requirements",
                "requirements.txt",
                "python",
                "-B",
                "-m",
                "unittest",
                "discover",
                "-s",
                "tests",
            ],
            cwd=TK,
            check=True,
        )
        return
    env = environment()
    for cmd in (
        [sys.executable, "-m", "ds", "--json", "doctor"],
        [str(TK / "tk"), "status", "--json"],
        [
            sys.executable,
            "-m",
            "ds",
            "--json",
            "create",
            "first-check",
            "--type",
            "ml",
            "--dry-run",
            "--no-install",
            "--no-git",
        ],
    ):
        result = subprocess.run(
            cmd, env=env, cwd=env["TK_READER_WORKSPACE"], text=True, stdout=subprocess.PIPE, check=False
        )
        if result.returncode:
            raise SystemExit(result.stdout or "Development check failed.")
        data = json.loads(result.stdout)
        if data.get("ok") is False or ("wiki" in data and Path(data["wiki"]) != DATA / "wiki"):
            raise SystemExit("Unexpected development workspace. Check .dev/wiki.")
        if "wiki" in data:
            revision = data["revision"]
        if "create" in cmd:
            plan = data["data"]
            if (
                not plan["dry_run"]
                or plan["knowledge"]["knowledge_revision"] != revision
                or Path(plan["directory"]).parent != DATA / "projects"
            ):
                raise SystemExit("Development scaffold does not match the local wiki and project folder.")
    print("Ready: local ck and tk · ML scaffold preview passed · no project created")
    print("Edit src/ds or src/tk, then rerun ./dev. Your installed tools are unchanged.")
    print("Try ./dev ck or ./dev tk open")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
