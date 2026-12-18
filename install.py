"""Install immutable Mac runtimes next to the wiki; switch only after local checks."""

import argparse
import fcntl
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# The bootstrap uses isolated Python (-I); import only our sibling, never from the caller.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import update

# install.sh captures the caller's actual folder before entering the distribution checkout.
WORKSPACE = Path(os.environ.get("DS_INSTALL_ROOT", Path.cwd()))
BASE = WORKSPACE / "ds-work"
LOCAL_BIN = BASE / "bin"
IN_GIT = any((folder / ".git").exists() for folder in (WORKSPACE, *WORKSPACE.parents))
# Keep the old layout for home installations. Contain data inside an ignored
# tree when invoked inside the installer checkout, never among tracked sources.
CONTAINED = IN_GIT or WORKSPACE == Path.home().resolve()
PROJECTS = BASE / "projects" if CONTAINED else WORKSPACE
RELEASES = BASE / "releases"
CURRENT = BASE / "current"
PREVIOUS = BASE / ".previous.json"
DATA = (BASE if CONTAINED else WORKSPACE) / "team-knowledge"
if (WORKSPACE / ".git").exists() and (
    (
        (WORKSPACE / "knowledge.toml").is_file()
        and (WORKSPACE / "state/manifest.json").is_file()
    )
    or all(p.name in (".git", ".DS_Store", "ds-work") for p in WORKSPACE.iterdir())
):
    DATA = WORKSPACE
KIT = "Team-Knowledge-Mac"


BIN = Path.home() / ".local/bin"
SHELL_PATH = os.environ.get("DS_CALLER_PATH", os.environ["PATH"])
PATH_LINE = 'case ":$PATH:" in *":$HOME/.local/bin:"*) ;; *) export PATH="$PATH:$HOME/.local/bin" ;; esac'
# Short, stable launchers follow updates and rollback. Never look up a program inside a project.
LEGACY = {
    "ck": 'export DS_CLI_NAME=ck\nexec "$HOME/ds-work/current/ds-preview" "$@"',
    "tk": 'if [ "${DS_TK:-}" -ef "$0" ]; then unset DS_TK; fi\nexec "$HOME/ds-work/current/tk" "$@"',
}


def launcher(name, base):
    """A relocatable choice of workspace, independent of the caller's later cwd."""
    target = base / "current" / ("tk" if name == "tk" else "ds-preview")
    prefix = LEGACY[name].split("\n", 1)[0]
    return (
        f'#!/bin/sh\nset -eu\n{prefix}\nexec {shlex.quote(str(target))} "$@"\n'.encode()
    )


def check_command(path, name, *, shortcut=False):
    """Recognize only exact installer-owned files; never adopt other commands."""
    if not path.exists() and not path.is_symlink():
        return None
    if shortcut and path.is_symlink():
        target = Path(os.readlink(path))
        if (
            target.is_absolute()
            and target.parts[-3:] == ("ds-work", "bin", name)
            and not target.is_symlink()
            and (
                not target.exists()
                or (
                    target.is_file()
                    and target.read_bytes() == launcher(name, target.parent.parent)
                )
            )
        ):
            return target
    if not path.is_symlink() and path.is_file() and os.access(path, os.X_OK):
        expected = (
            ("#!/bin/sh\nset -eu\n" + LEGACY[name] + "\n").encode()
            if shortcut
            else launcher(name, BASE)
        )
        if path.stat().st_size == len(expected) and path.read_bytes() == expected:
            return expected
    raise ValueError(f"{path} was not replaced. Another command uses that name.")


def pending_commands(local):
    pending = {}
    for name in LEGACY:
        dest = LOCAL_BIN / name
        if check_command(dest, name) is None:
            pending[dest] = (None, launcher(name, BASE))
        if local:
            continue
        path = BIN / name
        existing = shutil.which(name, path=SHELL_PATH)
        if existing and Path(existing).absolute() not in (path, dest):
            raise ValueError(
                f"{name} at {existing} was not replaced. Resolve the PATH conflict or use --local."
            )
        old = check_command(path, name, shortcut=True)
        if old != dest:
            pending[path] = (old, dest)
    return pending


def replace_command(path, value):
    """Replace an owned shortcut atomically, including when rolling a failed install back."""
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        staged = Path(tmp) / path.name
        if isinstance(value, Path):
            staged.symlink_to(value)
        else:
            staged.write_bytes(value)
            staged.chmod(0o700)
        os.replace(staged, path)


def setup_path():
    """Add the user bin to future interactive zsh sessions only if needed."""
    if any(Path(p) == BIN for p in SHELL_PATH.split(os.pathsep)):
        return
    rc = Path(os.getenv("ZDOTDIR") or Path.home()) / ".zshrc"
    if rc.is_absolute() and not rc.is_symlink() and (not rc.exists() or rc.is_file()):
        try:
            if (
                not rc.exists()
                or PATH_LINE.encode() not in rc.read_bytes().splitlines()
            ):
                flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW
                with os.fdopen(os.open(rc, flags, 0o600), "ab") as stream:
                    stream.write(("\n" + PATH_LINE + "\n").encode())
            print("Open a new Terminal tab to use ck and tk.")
            return
        except OSError as exc:
            print(f"Could not configure {rc}: {exc}", file=sys.stderr)
    print(
        'Add this line to your shell settings: export PATH="$PATH:$HOME/.local/bin"',
        file=sys.stderr,
    )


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


def install_source():
    # Only inspect the installer checkout itself, never an enclosing project or wiki.
    if not Path(".git").exists():
        return update.SOURCE
    result = subprocess.run(
        ["git", "config", "--local", "--get-all", "remote.origin.url"],
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode or len(result.stdout.splitlines()) != 1:
        raise ValueError("Expected one installer origin. Check the tools clone.")
    raw = result.stdout.rstrip("\n")
    if raw.startswith(("file://", "/")):
        return update.SOURCE  # local copies of the public installer
    return update.tool_url(raw)


def build(identity, source):
    # Build at the final absolute path: a venv's entry points cannot be moved.
    release = Path(tempfile.mkdtemp(prefix=identity + "-", dir=RELEASES))
    app = release / KIT
    run("unzip", "-q", Path.cwd() / (KIT + ".zip"), "-d", release)
    shutil.copyfile("launch.sh", release / "tk")
    shutil.copyfile("update.py", release / "update.py")
    (release / "update-source").write_text(source + "\n")
    (release / "tk").chmod(0o700)
    (release / "ds-preview").symlink_to("tk")
    (release / "project-parent").write_text(str(PROJECTS) + "\n")
    run("sh", app / "Setup.command", env={**os.environ, "UV_LINK_MODE": "copy"})
    return release


def wiki_location(old, release, args):
    # An update must not create a default wiki because a custom checkout moved.
    if old:
        if args.wiki:
            raise ValueError(
                "Already installed. Use tk adopt FOLDER to select another wiki."
            )
        marker = old / "wiki-folder"
        if marker.is_symlink():
            raise ValueError("Unexpected wiki location link. Check this installation.")
        if marker.is_file():
            path = Path(marker.read_text().removesuffix("\n"))
            if not path.is_absolute() or not path.is_dir() or path.resolve() != path:
                raise ValueError(
                    "The selected wiki is missing or moved. Restore it before updating."
                )
            return path
        return DATA
    if args.wiki is None and (
        args.local
        or not (sys.stdin.isatty() and sys.stdout.isatty())
        or DATA == WORKSPACE
    ):
        return DATA
    app = release / KIT
    result = run(
        app / "runtime/.venv/bin/python",
        "-EsB",
        app / "team-knowledge/adopt.py",
        "--choose",
        DATA,
        *([args.wiki] if args.wiki is not None else []),
        cwd=WORKSPACE,
    )
    path = Path(json.loads(result))
    if path != DATA and path.is_relative_to(BASE):
        raise ValueError("Choose a wiki folder outside the installed tools.")
    return path


def bind_wiki(release, wiki, data):
    (release / "team-knowledge").symlink_to(wiki)
    if wiki != DATA:
        (release / "wiki-folder").write_text(str(wiki) + "\n")
    if data is None:
        app = release / KIT
        with tempfile.TemporaryDirectory(dir=BASE) as temp:
            seed = Path(temp) / "wiki"
            shutil.copytree(app / "team-knowledge", seed, symlinks=True)
            if DATA.exists() or DATA.is_symlink():
                raise ValueError(
                    "The wiki appeared during setup. Retry without replacing it."
                )
            seed.rename(DATA)
    elif data != wiki:
        wiki.symlink_to(data)
    (release / ".installed").write_text(fingerprint(release))


def validate(release, wiki):
    """Check both launchers and the chosen published tree without fetching or updating it."""
    link = release / "team-knowledge"
    if not link.is_symlink() or link.resolve(strict=True) != wiki.resolve(strict=True):
        raise ValueError("Release points to a different wiki.")
    app = release / KIT
    python = app / "runtime/.venv/bin/python"
    env = dict(os.environ, TK_READER_WORKSPACE=str(wiki), PYTHONDONTWRITEBYTECODE="1")
    env.pop("CI", None)
    # A self-managed GitLab clone may carry its own validated host in origin.
    if not env.get("GITLAB_URL"):
        raw = subprocess.run(
            ["git", "-C", str(wiki), "config", "--local", "--get", "remote.origin.url"],
            capture_output=True,
            text=True,
            check=False,
        ).stdout.strip()
        match = re.fullmatch(
            r"(?:https://|ssh://git@)([a-zA-Z0-9.-]+(?::[0-9]+)?)/[^@?#]+|git@([a-zA-Z0-9.-]+):[^@?#]+",
            raw,
        )
        if match:
            env["GITLAB_URL"] = "https://" + (match[1] or match[2])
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
    updating = os.environ.get("DS_UPDATE_FROM")
    if updating and (not old or old != Path(updating) or not old.is_dir()):
        raise ValueError("The active release changed. Retry tk update.")
    source = None if args.rollback else install_source()
    try:
        previous_source = (
            update.source_for(old) if old and old.is_dir() else update.SOURCE
        )
    except ValueError:
        # A damaged pin cannot initiate a download or fall back to GitHub.
        # Repair only from a trusted, explicitly run private tools clone.
        if updating or args.rollback or source == update.SOURCE:
            raise
        previous_source = source
    if args.rollback:
        source = previous_source
    handoff = os.environ.get("DS_HANDOFF_TO") == source
    if previous_source != source and (
        (updating and not handoff) or previous_source != update.SOURCE
    ):
        raise ValueError(
            "The installer origin differs from this workspace. Check tk where. No source switched."
        )
    pending = {} if args.rollback else pending_commands(args.local)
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
            source.encode()
            + b"".join(
                Path(name).read_bytes()
                for name in (
                    KIT + ".zip.sha256",
                    "launch.sh",
                    "install.py",
                    "update.py",
                )
            )
        ).hexdigest()[:16]
        release = old
        if not old or not old.name.startswith(identity + "-") or not intact(old):
            print(
                "Preparing a separate runtime. Existing projects and wiki files stay in place.",
                flush=True,
            )
            release = build(identity, source)
    if update.source_for(release) != source:
        raise ValueError(
            "That release uses another update source. Restore a release from the same tools repository."
        )
    wiki = wiki_location(old, release, args)
    legacy = BASE / KIT / "team-knowledge"
    data = (
        wiki
        if wiki.exists() or wiki.is_symlink()
        else legacy
        if wiki == DATA and CONTAINED and legacy.parent.exists()
        else None
    )
    if wiki.is_symlink() and (
        wiki != DATA or not CONTAINED or wiki.resolve() != legacy.resolve()
    ):
        raise ValueError(
            f"Unexpected wiki link at {wiki}. Verify its location before setup."
        )
    if data is None and (old or args.rollback):
        raise ValueError("Existing wiki missing. Restore it before updating.")
    if old and (old / "team-knowledge").is_symlink():
        linked = (old / "team-knowledge").readlink()
        if linked != wiki and linked in (
            WORKSPACE,
            BASE / "team-knowledge",
            WORKSPACE / "team-knowledge",
        ):
            raise ValueError(
                "The workspace layout changed. Check the original wiki location before updating."
            )
    if not old and wiki != DATA and data is None:
        wiki.mkdir(mode=0o700)
        data = wiki
    needs_starter = bool(data and not (data / "knowledge.toml").is_file())
    if needs_starter and (
        args.rollback
        or updating
        or data != wiki
        or not wiki.is_dir()
        or (old and not (wiki / ".git").is_dir())
    ):
        raise ValueError(
            f"Missing wiki configuration at {wiki}. Restore the checkout before updating."
        )
    if not args.rollback and release != old:
        bind_wiki(release, wiki, data)
    result = None
    if needs_starter or (not old and data is not None and wiki != DATA):
        # Use only the installed code. The adopter checks for an unborn branch,
        # a clean index and an empty directory before writing a single file.
        app = release / KIT
        result = json.loads(
            run(
                app / "runtime/.venv/bin/python",
                "-EsB",
                app / "team-knowledge/adopt.py",
                wiki,
            )
        )
    validate(release, wiki)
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
        added = []
        switched = False
        try:
            if old != release:
                switch(release)
                switched = True
            for path, (before, after) in pending.items():
                path.parent.mkdir(parents=True, exist_ok=True)
                if (
                    check_command(path, path.name, shortcut=path.parent == BIN)
                    != before
                ):
                    raise ValueError(f"{path} changed during setup. Retry.")
                replace_command(path, after)
                added.append((path, before, path.lstat().st_ino))
            if args.agents:
                app = release / KIT
                print(
                    run(
                        app / "runtime/.venv/bin/python",
                        "-EsB",
                        app / "team-knowledge/team.py",
                        "install-agent",
                        "--repin",
                        "--ds",
                        CURRENT / "ds-preview",
                        env=dict(os.environ, DS_TK=str(CURRENT / "tk")),
                    )
                )
            if prior.exists():
                os.replace(prior, PREVIOUS)
        except BaseException:
            for path, before, inode in reversed(added):
                if (
                    path.exists() or path.is_symlink()
                ) and path.lstat().st_ino == inode:
                    if before is None:
                        path.unlink()
                    else:
                        replace_command(path, before)
            if switched:
                if old:
                    switch(old)
                else:
                    CURRENT.unlink()
            raise
    if updating:
        return
    if not args.rollback and not args.local:
        setup_path()
    if not args.agents and not args.local:
        for profile in (
            Path.home() / ".agents",
            Path(os.getenv("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"),
        ):
            skill = profile / "skills/team-knowledge/SKILL.md"
            try:
                if (
                    skill.is_file()
                    and not skill.is_symlink()
                    and shlex.quote(str(CURRENT / "ds-preview"))
                    not in skill.read_text()
                ):
                    print(
                        "Your agent skill was not switched. Rerun this installer with --agents to update an unmodified skill."
                    )
                    break
            except (OSError, UnicodeError):
                print(
                    "Could not check your agent integration. No agent settings changed."
                )
                break
    print(f"Workspace: {WORKSPACE}")
    print(f"Updates: {source} (main)")
    print(f"Default project folder: {PROJECTS} (unless you configured another parent)")
    print(f"Ready. Your wiki: {wiki}")
    if result:
        if result.get("repository"):
            print(f"Repository: {result['repository']} ({result['branch']})")
        print(result["starter"], result["next"])
    on_path = all(
        (BIN / name).is_symlink() and (BIN / name).readlink() == LOCAL_BIN / name
        for name in LEGACY
    )
    if args.local or not on_path:
        print(f'Use in this tab: export PATH={shlex.quote(str(LOCAL_BIN))}:"$PATH"')
    print("Project menu: ck  ·  Update from anywhere: tk update")
    if not result:
        print("Next: tk open  ·  Use another wiki folder: tk adopt")


def main():
    parser = argparse.ArgumentParser(prog="sh install.sh")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--agents",
        action="store_true",
        help="Install or redirect unmodified coding assistant skills to this workspace.",
    )
    group.add_argument(
        "--rollback",
        action="store_true",
        help="Restore the previous tools, not previous wiki data.",
    )
    group.add_argument(
        "--local",
        action="store_true",
        help="Keep commands local; do not change PATH or agent profiles.",
    )
    parser.add_argument(
        "--wiki", help="existing wiki clone or folder to create on first install"
    )
    args = parser.parse_args()
    if (
        not WORKSPACE.is_absolute()
        or not WORKSPACE.is_dir()
        or not str(WORKSPACE).isprintable()
    ):
        raise ValueError("Run setup from an existing folder with a printable path.")
    if args.rollback and not PREVIOUS.is_file():
        raise ValueError(
            f"No previous release in {WORKSPACE}. Run rollback from the original install folder."
        )
    if BASE.is_symlink() or LOCAL_BIN.is_symlink() or (BASE / ".git").exists():
        raise ValueError(f"Unexpected linked or versioned tool directory: {BASE}")
    if (
        BASE.exists()
        and any(BASE.iterdir())
        and not any(
            (BASE / marker).exists()
            for marker in (
                ".install.lock",
                "current",
                KIT,
                "team-knowledge",
                "releases",
                ".uv",
            )
        )
    ):
        raise ValueError(f"Unrecognized {BASE}. Nothing replaced.")
    BASE.mkdir(exist_ok=True)
    if IN_GIT:
        if run("git", "ls-files", "--", "."):
            raise ValueError("Refusing to install into tracked files.")
        ignore = BASE / ".gitignore"
        if not ignore.exists() and not ignore.is_symlink():
            with ignore.open("x") as f:
                f.write("*\n")
        if ignore.is_symlink() or ignore.read_text() != "*\n":
            raise ValueError(
                "The tool directory must be untracked and ignored by its enclosing repository."
            )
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
