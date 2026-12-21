"""Read a single committed documentation snapshot without checking out project files."""

import os
import re
import subprocess
import tempfile
from pathlib import Path

import connection
from safety import safe_path, screen
from sources import include

MAX_FILE = 512 * 1024
MAX_TOTAL = 16 * 1024 * 1024
MAX_DOCS = 250
FINDINGS = "docs/team-findings"  # where tk notes writes; never read back as project documents
DEFAULT_ERROR = "No clear default branch. Check origin/HEAD or select a checkout with a known default."
SOURCE_ERROR = "Use the root of a Git checkout or a GitHub or GitLab HTTPS clone URL without credentials."


def _git(repo, *args, online=False, optional=False, data=None):
    # Do not inherit a different checkout, fetch missing objects, or apply local replacement refs.
    env = os.environ.copy()
    for key in (
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_COMMON_DIR",
        "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_NAMESPACE",
    ):
        env.pop(key, None)
    https = online and "https" in env.get("GIT_ALLOW_PROTOCOL", "https").split(":")
    env.update(
        GIT_ALLOW_PROTOCOL="https" if https else "",
        GIT_NO_LAZY_FETCH="1",
        GIT_TERMINAL_PROMPT="0",
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_OPTIONAL_LOCKS="0",
    )
    try:
        result = subprocess.run(
            [
                "git",
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "core.fsmonitor=false",
                "-c",
                "http.followRedirects=false",
                *args,
            ],
            check=False,
            cwd=repo,
            env=env,
            input=data,
            capture_output=True,
            timeout=90 if online else 30,
        )
        if optional and result.returncode == 1:
            return b""
        result.check_returncode()
        return result.stdout
    except (OSError, subprocess.SubprocessError):
        if online:
            raise ValueError(
                "Cannot clone the source. Check its HTTPS URL, VPN and Git read access."
            ) from None
        raise ValueError(
            "Cannot read committed Git objects. Check the checkout and its default branch; "
            "use a complete clone for offline reading."
        ) from None


def _default(repo):
    prefix = "refs/remotes/origin/"
    head = _git(repo, "symbolic-ref", "-q", "--no-recurse", prefix + "HEAD", optional=True).decode().strip()
    if head:
        if not head.startswith(prefix):
            raise ValueError(DEFAULT_ERROR)
        return head, head.removeprefix(prefix)
    raw = _git(repo, "for-each-ref", "--format=%(refname)", "refs/heads/", prefix)
    refs = raw.decode().splitlines()
    branches = {ref.removeprefix(prefix): ref for ref in refs if ref.startswith(prefix)}
    if branches and len(branches) != 1:
        raise ValueError(DEFAULT_ERROR)
    if not branches:
        branches = {ref.removeprefix("refs/heads/"): ref for ref in refs if ref.startswith("refs/heads/")}
    for name in ("main", "trunk", "master"):
        if name in branches:
            return branches[name], name
    if len(branches) == 1:
        name, ref = branches.popitem()
        return ref, name
    raise ValueError(DEFAULT_ERROR)


def _eligible(path):
    # Extend the project filter to plain text, omitting instruction files as in library.select.
    if any(p.startswith("~$") for p in Path(path).parts):
        return False
    if Path(path).name.upper() in (
        "AGENTS.MD",
        "CLAUDE.MD",
        "SKILL.MD",
        "COPILOT-INSTRUCTIONS.MD",
        "GEMINI.MD",
    ):
        return False
    if path.startswith(FINDINGS + "/"):
        # What tk notes wrote back is about the project, not part of it.
        return False
    return include(path) or (path.startswith("docs/") and path.lower().endswith(".txt") and safe_path(path))


def _documents(repo, revision):
    tree = _git(repo, "ls-tree", "-rz", revision, "--", "README.md", "docs")
    selected = {}
    ignored = 0
    for row in filter(None, tree.split(b"\0")):
        meta, path = row.split(b"\t", 1)
        mode, kind, oid = meta.split()
        path = os.fsdecode(path)
        if mode not in (b"100644", b"100755") or kind != b"blob" or not _eligible(path):
            ignored += 1
            continue
        screen(path, "source path")
        selected[path] = oid
        if len(selected) > MAX_DOCS:
            raise ValueError("Too many documents. Select a source with at most 250 eligible documents.")
    if not selected:
        raise ValueError(
            "No eligible committed documents. Add README.md or .md, .rst or .txt files under docs/."
        )

    # Size-check only eligible blobs and enforce both budgets before reading any contents.
    request = b"".join(oid + b"\n" for oid in selected.values())
    sizes = _git(repo, "cat-file", "--batch-check=%(objectsize)", data=request).splitlines()
    if len(sizes) != len(selected) or not all(n.isdigit() for n in sizes):
        raise ValueError("Missing source documents. Use a complete Git clone.")
    sizes = list(map(int, sizes))
    if max(sizes) > MAX_FILE or sum(sizes) > MAX_TOTAL:
        raise ValueError("Split oversized documents. Limits: 512 KiB per file and 16 MiB total.")
    blobs = _git(repo, "cat-file", "--batch", data=request)
    files = {}
    offset = 0
    for (path, oid), size in zip(selected.items(), sizes):
        header = oid + b" blob " + str(size).encode() + b"\n"
        if not blobs.startswith(header, offset):
            raise ValueError("Incomplete Git snapshot. Use a complete Git clone.")
        offset += len(header)
        content = blobs[offset : offset + size]
        offset += size + 1
        if len(content) != size:
            raise ValueError("Incomplete Git snapshot. Use a complete Git clone.")
        if not screen(content.decode("utf-8-sig"), "source document").strip():
            ignored += 1
            continue
        files[path] = content
    if not files:
        raise ValueError("No nonempty committed documents. Add text to README.md or docs/ first.")
    return files, ignored


def _snapshot(repo, name):
    ref, branch = _default(repo)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./+-]*", branch):
        raise ValueError(DEFAULT_ERROR)
    screen(branch, "source branch")
    screen(name, "repository name")
    revision = _git(repo, "rev-parse", "--verify", ref + "^{commit}").decode().strip()
    if not re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", revision):
        raise ValueError(DEFAULT_ERROR)
    files, ignored = _documents(repo, revision)
    return {"name": name, "branch": branch, "revision": revision, "files": files, "ignored": ignored}


def read(source: str) -> dict:
    try:
        if "://" not in source and not source.startswith("git@"):
            repo = Path(source).expanduser()
            if (
                not source
                or repo.is_symlink()
                or (repo / ".git").is_symlink()
                or not (repo / ".git").exists()
            ):
                raise ValueError(SOURCE_ERROR)
            repo = repo.resolve()
            if Path(os.fsdecode(_git(repo, "rev-parse", "--show-toplevel").rstrip(b"\n"))).resolve() != repo:
                raise ValueError(SOURCE_ERROR)
            return _snapshot(repo, repo.name)
        try:
            url = connection.normalize(source)
        except ValueError:
            raise ValueError(SOURCE_ERROR) from None
        screen(url, "source URL")
        with tempfile.TemporaryDirectory() as tmp:
            if _git(tmp, "ls-remote", "--get-url", url).rstrip(b"\n") != url.encode():
                raise ValueError("Git rewrote the source URL. Check your Git URL rewrite settings.")
            _git(
                tmp,
                "-c",
                f"http.{url}.followRedirects=false",
                "clone",
                "--bare",
                "--depth=1",
                "--single-branch",
                "--no-tags",
                "--no-recurse-submodules",
                "--template=",
                "--",
                url,
                "snapshot",
                online=True,
            )
            return _snapshot(Path(tmp) / "snapshot", url.rsplit("/", 1)[1].removesuffix(".git"))
    except UnicodeError:
        raise ValueError("Use UTF-8 for source documents and default branch names.") from None
    except (OSError, RuntimeError):
        raise ValueError("Check the source checkout and available temporary storage.") from None
