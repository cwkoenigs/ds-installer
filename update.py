"""Update the active Mac installation, never the project in the calling shell."""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SOURCE = "https://github.com/cwkoenigs/ds-installer.git"
HERE = Path(__file__).resolve().parent


def locate():
    # A direct invocation of a workspace launcher wins over the global PATH.
    if HERE.parent.name == "releases" and HERE.parent.parent.name == "ds-work":
        return HERE.parent.parent

    # Upgrading a pre-update release: inspect shortcut paths, not the contents
    # of the current repository. Do not execute commands found while locating it.
    matches = set()
    for name in ("ck", "tk"):
        shortcut = Path.home() / ".local/bin" / name
        path = Path(shutil.which(name) or shortcut)
        resolved = path.resolve()
        if resolved.parts[-3:] == ("ds-work", "bin", name):
            matches.add(resolved.parent.parent)
        elif path == shortcut and not path.is_symlink() and path.is_file():
            # Earlier installers wrote tiny regular scripts instead of links.
            target = "ds-preview" if name == "ck" else "tk"
            if path.stat().st_size < 512 and path.read_bytes().endswith(
                f'exec "$HOME/ds-work/current/{target}" "$@"\n'.encode()
            ):
                matches.add(Path.home().resolve() / "ds-work")
    if len(matches) > 1:
        raise ValueError(
            "ck and tk point to different installations. Check command -v ck tk."
        )
    if not matches:
        raise ValueError(
            "No installation found on PATH. Open a Terminal tab where ck or tk works and retry."
        )
    return matches.pop()


def active(base):
    current = base / "current"
    release = current.resolve()
    if (
        not current.is_symlink()
        or release.parent != base / "releases"
        or not (release / "Team-Knowledge-Mac/REVISIONS.txt").is_file()
        or not (release / "team-knowledge").is_symlink()
    ):
        raise ValueError(f"No installation found at {base}. Nothing was created.")
    return release


def update(base, release):
    # Fetch a separate, anonymous copy. Don't depend on or modify an old
    # installer checkout, the project's origin, or a developer's local edits.
    with tempfile.TemporaryDirectory(prefix="ds-update-") as tmp:
        checkout = Path(tmp) / "installer"
        clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        try:
            subprocess.run(
                [
                    "git",
                    "clone",
                    "-q",
                    "--depth",
                    "1",
                    "--single-branch",
                    "--branch",
                    "main",
                    "--no-tags",
                    SOURCE,
                    str(checkout),
                ],
                cwd=tmp,
                check=True,
                timeout=90,
                env=dict(
                    clean,
                    GIT_CONFIG_GLOBAL=os.devnull,
                    GIT_CONFIG_NOSYSTEM="1",
                    GIT_ALLOW_PROTOCOL="https",
                    GIT_TERMINAL_PROMPT="0",
                    GIT_CONFIG_COUNT="1",
                    GIT_CONFIG_KEY_0="credential.helper",
                    GIT_CONFIG_VALUE_0="",
                ),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError(
                "Could not download the installer. Check GitHub access and retry. No changes made."
            ) from exc
        # Reuse the same verification, repair, locking and atomic switch as setup.
        subprocess.run(
            ["sh", str(checkout / "install.sh"), "--local"],
            cwd=base.parent,
            check=True,
            env=dict(os.environ, DS_UPDATE_FROM=str(release)),
        )
    print(
        "Already up to date."
        if active(base) == release
        else "Updated ck and tk. Restart any open sessions."
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=("update", "where"), nargs="?", default="update"
    )
    args = parser.parse_args()
    base = locate()
    release = active(base)
    print(f"Workspace: {base.parent}", flush=True)
    if args.action == "where":
        print(f"Tools: {base / 'current'}")
        print("Wiki: run tk status for the selected checkout.")
    else:
        update(base, release)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
    except (ValueError, OSError, RuntimeError) as exc:
        sys.exit(f"Update stopped: {exc}")
