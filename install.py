"""Install immutable Mac runtimes next to the wiki; switch only after local checks."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path.home() / "ds-work"
RELEASES = BASE / "releases"
CURRENT = BASE / "current"
PREVIOUS = BASE / ".previous.json"
DATA = BASE / "team-knowledge"
KIT = "Team-Knowledge-Mac"


def run(*args, cwd=BASE, env=None):
    return subprocess.check_output(args, cwd=cwd, text=True, env=env).strip()


def fingerprint(folder):
    """Detect accidental damage, including changed links. Never traverse the user's data."""
    digest = hashlib.sha256()
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder)
        if {".git", "__pycache__"}.intersection(rel.parts) or str(rel) == ".installed":
            continue
        if path.is_symlink():
            payload = os.readlink(path)
        elif path.is_file():
            with path.open("rb") as f:
                payload = hashlib.file_digest(f, "sha256").hexdigest()
        else:
            continue
        digest.update(json.dumps([str(rel), path.lstat().st_mode, payload]).encode())
    return digest.hexdigest()


def managed(path):
    return (
        path.parent == RELEASES
        and not path.is_symlink()
        and re.fullmatch(r"[0-9a-f]{16}(?:-[a-zA-Z0-9_-]+)?", path.name)
    )


def active():
    if not CURRENT.is_symlink():
        if CURRENT.exists():
            raise ValueError(f"Not an installer link: {CURRENT}. Nothing replaced.")
        return None
    path = Path(os.readlink(CURRENT))
    if not managed(path):
        raise ValueError("Unexpected current release path. Nothing replaced.")
    return path


def intact(folder):
    try:
        stamp = folder / ".installed"
        return not stamp.is_symlink() and stamp.read_text().strip() == fingerprint(
            folder
        )
    except (OSError, UnicodeError):
        return False


def build(identity, data):
    # Build at the final absolute path: a venv's entry points cannot be moved.
    release = Path(tempfile.mkdtemp(prefix=identity + "-", dir=RELEASES))
    app = release / KIT
    run("unzip", "-q", Path.cwd() / (KIT + ".zip"), "-d", release)
    shutil.copyfile("launch.sh", release / "tk")
    (release / "tk").chmod(0o700)
    (release / "ds-preview").symlink_to("tk")
    (release / "team-knowledge").symlink_to(DATA)
    run("sh", app / "Setup.command", env={**os.environ, "UV_LINK_MODE": "copy"})
    if data is None:
        with tempfile.TemporaryDirectory(dir=BASE) as temp:
            seed = Path(temp) / "wiki"
            shutil.copytree(app / "team-knowledge", seed, symlinks=True)
            if DATA.exists() or DATA.is_symlink():
                raise ValueError(
                    "The wiki appeared during setup. Retry without replacing it."
                )
            seed.rename(DATA)
    elif data != DATA:
        DATA.symlink_to(data)
    (release / ".installed").write_text(fingerprint(release))
    return release


def validate(release):
    """Check both launchers and the chosen published tree without fetching or updating it."""
    link = release / "team-knowledge"
    if not link.is_symlink() or link.resolve(strict=True) != DATA.resolve(strict=True):
        raise ValueError("Release points to a different wiki.")
    app = release / KIT
    python = app / "runtime/.venv/bin/python"
    env = dict(os.environ, TK_READER_WORKSPACE=str(DATA), PYTHONDONTWRITEBYTECODE="1")
    env.pop("CI", None)
    for action in ("init", "check"):
        run(python, "-EsB", app / "team-knowledge/team.py", action, env=env)
    if "status" not in json.loads(run(release / "tk", "--json"))["commands"]:
        raise ValueError("The wiki launcher failed its startup check.")
    if not json.loads(run(release / "ds-preview", "--json", "doctor"))["ok"]:
        raise ValueError("The project launcher failed its startup check.")


def switch(target):
    with tempfile.TemporaryDirectory(dir=BASE) as temp:
        link = Path(temp) / "selected"
        link.symlink_to(target)
        os.replace(link, CURRENT)


def install(args):
    old = active()
    legacy = BASE / KIT / "team-knowledge"
    data = (
        DATA
        if DATA.exists() or DATA.is_symlink()
        else legacy
        if legacy.parent.exists()
        else None
    )
    if DATA.is_symlink() and DATA.resolve() != legacy.resolve():
        raise ValueError(
            f"Unexpected wiki link at {DATA}. Verify its location before setup."
        )
    if data is None and (old or args.rollback):
        raise ValueError("Existing wiki missing. Restore it before updating.")
    if data and (
        not (data / ".git").exists() or not (data / "knowledge.toml").is_file()
    ):
        raise ValueError(f"Expected an initialized wiki at {data}. Nothing replaced.")
    if args.rollback:
        if not PREVIOUS.is_file() or PREVIOUS.is_symlink():
            raise ValueError("No previous release is available.")
        record = json.loads(PREVIOUS.read_text())
        release = RELEASES / record["name"]
        if (
            not managed(release)
            or not release.is_dir()
            or release == old
            or fingerprint(release) != record["digest"]
        ):
            raise ValueError("Previous release missing or modified; refusing rollback.")
    else:
        identity = hashlib.sha256(
            b"".join(
                Path(name).read_bytes()
                for name in (KIT + ".zip.sha256", "launch.sh", "install.py")
            )
        ).hexdigest()[:16]
        release = old
        if not old or not old.name.startswith(identity + "-") or not intact(old):
            print(
                "Preparing a separate runtime. Existing projects and wiki files stay in place.",
                flush=True,
            )
            release = build(identity, data)
    validate(release)
    # Stage rollback metadata first, but do not evict a usable fallback on failure.
    with tempfile.TemporaryDirectory(dir=BASE) as tmp:
        prior = Path(tmp) / "previous"
        if (
            old != release
            and old
            and old.is_dir()
            and (intact(old) or len(old.name) == 16)
        ):
            prior.write_text(json.dumps({"name": old.name, "digest": fingerprint(old)}))
        switched = False
        try:
            if args.agents:
                # Stable launcher names must exist when installing the skill. On updates
                # check both profiles first, while the known-good tools are still active.
                if not all(
                    os.access(CURRENT / cmd, os.X_OK) for cmd in ("tk", "ds-preview")
                ):
                    switch(release)
                    switched = True
                app = release / KIT
                print(
                    run(
                        app / "runtime/.venv/bin/python",
                        "-EsB",
                        app / "team-knowledge/team.py",
                        "install-agent",
                        "--ds",
                        CURRENT / "ds-preview",
                        env=dict(os.environ, DS_TK=str(CURRENT / "tk")),
                    )
                )
            if old != release and not switched:
                switch(release)
                switched = True
            if prior.exists():
                os.replace(prior, PREVIOUS)
        except BaseException:
            if switched:
                if old:
                    switch(old)
                else:
                    CURRENT.unlink()
            raise
    print(f"Ready. Your wiki: {DATA}")
    print("Open the tool: cd ~ && ./ds-work/current/ds-preview /")
    print("Open the website: ~/ds-work/current/tk open --port 0")


def main():
    parser = argparse.ArgumentParser(prog="sh install.sh")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--agents",
        action="store_true",
        help="Also install the optional coding assistant skill.",
    )
    group.add_argument(
        "--rollback",
        action="store_true",
        help="Restore the previous tools, not previous wiki data.",
    )
    args = parser.parse_args()
    BASE.mkdir(exist_ok=True)
    if (
        subprocess.run(
            ["git", "rev-parse", "--git-dir"],
            cwd=BASE,
            capture_output=True,
            check=False,
        ).returncode
        == 0
    ):
        raise ValueError("Install outside a Git checkout.")
    if RELEASES.is_symlink():
        raise ValueError("Unexpected linked releases directory.")
    RELEASES.mkdir(exist_ok=True)
    with os.fdopen(
        os.open(BASE / ".install.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600),
        "r+",
    ) as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError(
                "Another install is running. Wait for it to finish, then retry."
            ) from None
        install(args)


if __name__ == "__main__":
    try:
        main()
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.CalledProcessError,
    ) as e:
        sys.exit(
            f"Setup stopped: {e}\nFix the error and retry sh install.sh. No existing wiki was replaced."
        )
