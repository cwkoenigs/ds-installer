"""Adopt an existing local wiki or fill an empty checkout from the installed kit."""

import json
import os
import shlex
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

import bootstrap
import connection
import knowledge as k


def choose(value, default, *, interactive=False):
    """One folder picker for setup and tk adopt. Never guess from a neighboring repository."""
    if value is None:
        if not interactive:
            raise ValueError("Use tk adopt . in the wiki or tk adopt FOLDER.")
        print("  Where is your team wiki?", file=sys.stderr)
        print("  Drag a folder here, type a path, or press Return for:", file=sys.stderr)
        print(f"  {default} " + ("(existing)" if default.exists() else "(create)"), file=sys.stderr)
        print("  Folder: ", end="", file=sys.stderr, flush=True)
        value = input().strip()
        if not value:
            return default
        if value.startswith(("'", '"')) or "\\" in value:
            paths = shlex.split(value)
            if len(paths) != 1:
                raise ValueError("Choose one wiki folder.")
            value = paths[0]
    if not value or "://" in value or value.startswith("git@") or not value.isprintable():
        raise ValueError("Choose a local wiki folder. For a remote wiki, use tk connect.")
    path = Path(value).expanduser()
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        raise ValueError("Choose a wiki directory, not a file or link. For documents, use tk ingest.")
    if path.exists():
        return root_for(path)
    if not path.parent.is_dir() or any((p / ".git").exists() for p in path.resolve().parents):
        raise ValueError("Choose a new folder under an existing parent outside other repositories.")
    return path.resolve()


def root_for(folder):
    folder = Path(folder).expanduser().resolve(strict=True)
    if not folder.is_dir() or not str(folder).isprintable():
        raise ValueError("Choose an existing folder or run tk connect . inside the wiki.")
    found = subprocess.run(
        ["git", "-C", str(folder), "rev-parse", "--show-toplevel"],
        text=True,
        capture_output=True,
        check=False,
    )
    if found.returncode:
        return folder
    root = Path(found.stdout.removesuffix("\n")).resolve(strict=True)
    if not folder.is_relative_to(root):
        raise ValueError("The specified folder is not inside this Git checkout.")
    return root


def origin(root):
    """Use only the clone's original, credential-free HTTPS address for hosted setup."""
    result = subprocess.run(
        ["git", "-C", str(root), "config", "--local", "--get-all", "remote.origin.url"],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 1:
        return None
    if result.returncode or len(result.stdout.splitlines()) != 1:
        raise ValueError("Check the clone's origin. No files changed.")
    url = result.stdout.strip()
    if url.startswith("https://"):
        return connection.normalize(url)
    if url.startswith("git@") and ":" in url:
        host, repo = url[4:].split(":", 1)
        return connection.normalize(f"https://{host}/{repo}")
    if url.startswith("ssh://git@"):
        return connection.normalize("https://" + url[len("ssh://git@") :])
    if Path(url).is_absolute() or url.startswith("file://"):
        return None
    raise ValueError("Use a normal Git clone URL without credentials. No files changed.")


def blank(root, *, installed=False):
    """No untracked, staged, ignored, sparse or historical work may be taken over."""
    ignored = {".git", ".DS_Store"}
    if installed and (root / "ds-work/.install.lock").is_file():
        ignored.add("ds-work")
    if any(p.name not in ignored for p in root.iterdir()):
        return False
    if not (root / ".git").exists():
        return True
    return (
        (root / ".git").is_dir()
        and not (root / ".git").is_symlink()
        and not k.git(root, "for-each-ref")
        and not k.git(root, "ls-files")
        and not k.git(root, "rev-list", "--all", "--max-count=1")
    )


def seed(root, *, installed=False):
    """Transfer exactly one verified starter commit. Keep .git, origin and the unborn branch."""
    if not blank(root, installed=installed):
        raise ValueError(
            "Not an empty folder or a Team Knowledge wiki. Nothing replaced. "
            "For a source project or document, use tk ingest."
        )
    cloned = (root / ".git").exists()
    url = origin(root) if cloned else None
    branch = k.git(root, "symbolic-ref", "--short", "HEAD") if cloned else "main"
    cfg = connection.target(url, branch) if url else None
    files = bootstrap.starter(cfg, local_branch=branch)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        ref = bootstrap.first_commit(folder, files, branch)
        if not cloned:
            k.git(root, "init", "--quiet", "--template=", "-b", branch)
        if (
            not blank(root, installed=installed)
            or origin(root) != url
            or k.git(root, "symbolic-ref", "--short", "HEAD") != branch
        ):
            raise ValueError("The folder changed during setup. Check git status before retrying.")
        git = ["git", "-C", str(root), "-c", "core.hooksPath=/dev/null"]
        # Local transport only: never fetch from or push to origin during adoption.
        subprocess.run(
            [
                *git,
                "fetch",
                "-q",
                "--no-tags",
                "--no-write-fetch-head",
                "--no-recurse-submodules",
                str(folder),
                ref,
            ],
            check=True,
            capture_output=True,
            env={**os.environ, "GIT_ALLOW_PROTOCOL": "file"},
        )
        subprocess.run([*git, "merge", "-q", "--ff-only", ref], check=True, capture_output=True)
    if url:
        connection.save({"url": url, "branch": None, "prepared": ref}, root)
    return branch


def checkout(path, *, installed=False):
    root = root_for(path)
    if installed and root != Path(path).resolve():
        raise ValueError("Not a standalone empty checkout. Nothing replaced.")
    if (root / ".git").is_symlink() or (root / "knowledge.toml").is_symlink():
        raise ValueError("Choose a regular wiki checkout, not a linked configuration.")
    created = not (root / "knowledge.toml").is_file()
    if created:
        seed(root, installed=installed)
    record = connection.saved(root)
    if record:
        connection.target(record["url"], record["branch"] or "main")
    elif tomllib.loads((root / "knowledge.toml").read_text())["collection"]["provider"] != "local":
        # Derive the host from the clone, never from arbitrary wiki content.
        url = origin(root)
        if url:
            connection.target(url, "main")
    cfg = k.config(root)
    branch = cfg["knowledge"]["branch"]
    if cfg["collection"]["provider"] != "local":
        url = origin(root)
        if not url or url != k.repository_url(cfg) + ".git":
            raise ValueError("The wiki configuration does not match the clone's origin. Check the folder.")
    try:
        ref = k.published(root)
        if cfg["collection"]["provider"] != "local":
            k.verify_target(root, ref, cfg)
        k.check(root, ref)
        if not k.git(root, "ls-tree", "--name-only", ref, "--", "wiki/index.md"):
            raise ValueError
    except (ValueError, KeyError, TypeError, subprocess.SubprocessError):
        raise ValueError("Not a valid Team Knowledge checkout. Check its default branch.") from None
    pending = bool(record and not record["branch"])
    repository = record["url"] if record else (
        k.repository_url(cfg) + ".git" if cfg["collection"]["provider"] != "local" else None
    )
    return {
        **({"repository": repository} if repository else {}),
        "wiki": str(root),
        "branch": branch,
        "connection": "pending" if pending else "connected",
        "starter": "Created locally. Nothing pushed." if created else "Existing wiki. No files replaced.",
        "next": "Run tk init to review the first publication." if pending else "Run tk open.",
    }


if __name__ == "__main__":
    try:
        if sys.argv[1] == "--choose":
            result = choose(sys.argv[3] if len(sys.argv) > 3 else None, Path(sys.argv[2]), interactive=True)
            print(json.dumps(str(result)))
        else:
            print(json.dumps(checkout(sys.argv[1], installed=True)))
    except (EOFError, KeyError, TypeError, ValueError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"Could not adopt the wiki: {exc}")
