"""Update the active Mac installation, never the project in the calling shell."""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

SOURCE = "https://github.com/cwkoenigs/ds-installer.git"
HERE = Path(__file__).resolve().parent


def tool_url(value):
    """Only plain clone addresses. Never save tokens or Git transport helpers."""
    if value in (
        SOURCE,
        SOURCE.removesuffix(".git"),
        "git@github.com:cwkoenigs/ds-installer.git",
    ):
        return SOURCE
    message = "Use the GitLab tools project clone URL (HTTPS or Git SSH, no tokens)."
    if not value.isascii() or not value.isprintable() or any(c in value for c in "?# "):
        raise ValueError(message)
    scp = re.fullmatch(r"git@([A-Za-z0-9.-]+):(.+)", value)
    try:
        u = urlsplit(f"ssh://git@{scp[1]}/{scp[2]}" if scp else value)
        user = "git@" if u.scheme == "ssh" else ""
        if (
            u.scheme not in ("https", "ssh")
            or not u.hostname
            or u.port == 0
            or not re.fullmatch(user + r"[a-zA-Z0-9][a-zA-Z0-9.-]*(?::[0-9]+)?", u.netloc)
            or u.hostname.rstrip(".") == "github.com"
            or not re.fullmatch(r"(?:/[a-zA-Z0-9_][a-zA-Z0-9_.-]*){2,}", u.path)
        ):
            raise ValueError
    except ValueError:
        raise ValueError(message) from None
    return value


def source_for(release):
    # Legacy versions did not store a source. New runtimes never guess if their pin is damaged.
    pin = release / "update-source"
    if pin.is_symlink():
        raise ValueError(
            "Unexpected update source link. Reinstall from your trusted tools clone."
        )
    updater = release / "update.py"
    if (
        not pin.exists()
        and release != HERE
        and (not updater.exists() or b"update-source" not in updater.read_bytes())
    ):
        return SOURCE
    if not pin.is_file():
        raise ValueError("Missing update source. Reinstall from your trusted tools clone.")
    return tool_url(pin.read_text().removesuffix("\n"))


def private_env(url):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    protocol = "https" if url.startswith("https://") else "ssh"
    env.update(
        GIT_ALLOW_PROTOCOL=protocol,
        GIT_TERMINAL_PROMPT="0",
        GIT_CONFIG_COUNT="1",
        GIT_CONFIG_KEY_0="http.followRedirects",
        GIT_CONFIG_VALUE_0="false",
    )
    return env


def check_route(url, cwd, env):
    # Reject insteadOf and pushInsteadOf including config scoped to this checkout.
    result = subprocess.run(
        ["git", "-c", "remote.ds-handoff.url=" + url, "remote", "-v"],
        cwd=cwd,
        env=dict(env, LC_ALL="C"),
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    routes = [
        line.split() for line in result.stdout.splitlines() if line.startswith("ds-handoff\t")
    ]
    if result.returncode or routes != [
        ["ds-handoff", url, "(fetch)"],
        ["ds-handoff", url, "(push)"],
    ]:
        raise ValueError("Git rewrote the tools URL. Check Git URL rewrite settings.")


def locate(*, optional=False):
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
        raise ValueError("ck and tk point to different installations. Check command -v ck tk.")
    if not matches:
        if optional:
            return None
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


def update(base, release, source, *, folder=None):
    # Fetch a separate copy. Don't depend on or modify an old
    # installer checkout, the project's origin, or a developer's local edits.
    with tempfile.TemporaryDirectory(prefix="ds-update-") as tmp:
        checkout = Path(tmp) / "installer"
        clean = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        if source == SOURCE:
            env = dict(
                clean,
                GIT_CONFIG_GLOBAL=os.devnull,
                GIT_CONFIG_NOSYSTEM="1",
                GIT_ALLOW_PROTOCOL="https",
                GIT_TERMINAL_PROMPT="0",
                GIT_CONFIG_COUNT="1",
                GIT_CONFIG_KEY_0="credential.helper",
                GIT_CONFIG_VALUE_0="",
            )
        else:
            env = private_env(source)
            # Only the private channel uses the employee's usual Git credentials.
            # Check rewrites in a disposable repository, never the caller's checkout.
            subprocess.run(
                ["git", "init", "-q", "--template=", "route"],
                cwd=tmp,
                env=env,
                check=True,
            )
            check_route(source, Path(tmp) / "route", env)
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
                    source,
                    str(checkout),
                ],
                cwd=tmp,
                check=True,
                timeout=90,
                env=env,
                capture_output=True,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise ValueError(
                "Could not download the installer. Check GitHub access and retry. No changes made."
                if source == SOURCE
                else "Cannot read the GitLab tools project. Check VPN, Git access and main. No fallback to GitHub."
            ) from exc
        if source != SOURCE:
            check_route(source, checkout, env)
            origin = subprocess.check_output(
                ["git", "config", "--local", "--get-all", "remote.origin.url"],
                cwd=checkout,
                env=env,
                text=True,
            )
            if origin.splitlines() != [source]:
                raise ValueError("Unexpected update source. Nothing installed.")
        # Reuse the same verification, repair, locking and atomic switch as setup.
        if release is None:
            options = ["--wiki", folder] if folder is not None else []
            subprocess.run(
                ["sh", str(checkout / "install.sh"), *options], cwd=base.parent, check=True
            )
            return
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
        "action", choices=("setup", "update", "where"), nargs="?", default="update"
    )
    parser.add_argument("folder", nargs="?", help="wiki folder for setup (default: ask)")
    args = parser.parse_args()
    if args.folder is not None and args.action != "setup":
        parser.error("A wiki folder is only accepted with setup.")
    base = locate(optional=args.action == "setup")
    if base is None:
        print("Getting ck and tk for this folder…", flush=True)
        update(Path.cwd() / "ds-work", None, SOURCE, folder=args.folder)
        return
    release = active(base)
    if args.action == "setup":
        print("Using the existing installation at", base.parent, flush=True)
        if not (
            release / "Team-Knowledge-Mac/team-knowledge/adopt.py"
        ).is_file() or "adopt" not in subprocess.check_output(
            [release / "tk", "--json"], text=True
        ):
            update(base, release, source_for(release))
            release = active(base)
        subprocess.run(
            [release / "tk", "adopt", *([args.folder] if args.folder else [])], check=True
        )
        return
    source = source_for(release)
    print(f"Workspace: {base.parent}", flush=True)
    print(f"Updates: {source} (main)", flush=True)
    if args.action == "where":
        print(f"Tools: {base / 'current'}")
        print("Wiki: run tk status for the selected checkout.")
    else:
        update(base, release, source)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(exc.returncode)
    except (ValueError, OSError, RuntimeError) as exc:
        sys.exit(f"Update stopped: {exc}")
