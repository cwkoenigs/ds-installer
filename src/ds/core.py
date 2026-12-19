"""Shared basics: errors, console output, safe names and paths, artifact file lists, processes."""

from __future__ import annotations

import importlib.metadata
import keyword
import os
import re
import shutil
import subprocess
import sys
import tempfile
from contextvars import ContextVar
from pathlib import Path

from rich.console import Console
from rich.table import Table

OK = 0     # the command did what was asked
FAIL = 1   # something failed; the message says what
USAGE = 2  # wrong options or configuration


class DsError(Exception):
    """A failure reported to the user (exit 1)."""

    code = FAIL

    def __init__(self, message: str, *, data: dict | None = None, code: int | None = None) -> None:
        """Keep partial results (for example, a failed submission) available to callers."""
        super().__init__(message)
        self.data = data
        if code is not None:
            self.code = code


class UsageError(DsError):
    """Wrong options or configuration (exit 2)."""

    code = USAGE


def program() -> str:
    """Display the selected launcher, never an arbitrary value from the environment."""
    if os.getenv("DS_CLI_NAME") == "ck":
        return "ck"
    return "ds-preview" if Path(sys.argv[0]).name == "ds-preview" else "ds"


def version() -> str:
    """The installed version of ds; pyproject.toml is the only place it is written."""
    return importlib.metadata.version("ds")


# --------------------------------------------------------------------------- console

_consoles: dict[bool, Console] = {}
json_output: ContextVar[bool] = ContextVar("json_output", default=False)


def console(err: bool = False) -> Console:
    """A Rich console that never hard-wraps, so paths and identifiers stay intact."""
    if err not in _consoles:
        width = None if (sys.stderr if err else sys.stdout).isatty() else 240  # piped output keeps tables whole
        _consoles[err] = Console(stderr=err, soft_wrap=True, highlight=False, emoji=False, width=width)
    return _consoles[err]


def say(text: str = "", style: str | None = None) -> None:
    """Print one line to standard output, with secrets removed."""
    if not json_output.get():
        console().print(redact(str(text)), style=style, markup=False)


def error(text: str) -> None:
    """Print one `error:` line to standard error, with secrets removed."""
    console(err=True).print(f"error: {redact(str(text))}", style="bold red", markup=False)


def outcome(label: str, state: str, detail: str = "") -> None:
    """One result line: `label  STATE  detail`."""
    style = "red" if state in ("FAILED", "ERROR") else None
    say(f"  {label:<12} {state}" + (f"  {detail}" if detail else ""), style=style)


def table(title: str, columns: list[str], rows: list[list[object]]) -> None:
    """Print a table whose cells fold instead of being cut off."""
    if json_output.get():
        return
    grid = Table(title=title, title_justify="left")
    for column in columns:
        grid.add_column(column, overflow="fold")
    for row in rows:
        grid.add_row(*[redact("" if value is None else str(value)) for value in row])
    console().print(grid)


# --------------------------------------------------------------------------- secrets

SECRET_ENV = ("SNOWFLAKE_PASSWORD", "SNOWFLAKE_TOKEN", "SNOWFLAKE_PRIVATE_KEY_PASSPHRASE", "DS_SNOWFLAKE_KEYCHAIN_TOKEN")
_PROFILE_SECRETS = tuple(name for name in os.environ
                         if name.startswith("SNOWFLAKE_CONNECTIONS_") and name.endswith(("_TOKEN", "_PASSWORD")))
_URL_CREDENTIALS = re.compile(r"(?P<scheme>[a-z][a-z0-9+.-]*://)[^/\s:@]+(?::[^/\s@]*)?@", re.IGNORECASE)
_TOKEN_SHAPES = re.compile(r"\b(glpat-[\w-]{8,}|gh[pousr]_\w{20,}|sk-[\w-]{20,}|AKIA[0-9A-Z]{16})\b")


def redact(text: str) -> str:
    """Remove known secret values, URL credentials and recognisable token shapes from text."""
    for name in (*SECRET_ENV, *_PROFILE_SECRETS):
        value = os.environ.get(name, "")
        if len(value) >= 6:
            text = text.replace(value, "***")
    text = _URL_CREDENTIALS.sub(r"\g<scheme>***@", text)
    return _TOKEN_SHAPES.sub("***", text)


# --------------------------------------------------------------------------- names

NAME_RE = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_$]{0,254}")


def check_project_name(name: str) -> str:
    """Lowercase letters, digits and single hyphens, starting with a letter, so the package is importable."""
    if not NAME_RE.fullmatch(name or "") or len(name) > 64 or keyword.iskeyword(package_name(name)):
        raise UsageError(f"invalid project name {name!r}: use lowercase letters, digits and single hyphens, "
                         "starting with a letter, at most 64 characters")
    return name


def package_name(name: str) -> str:
    """The importable package of a project: lower case, with `-` as `_`."""
    return name.strip().lower().replace("-", "_")


def object_base(name: str) -> str:
    """The start of a project's Snowflake object names: upper case, with `-` as `_`."""
    return name.strip().upper().replace("-", "_")


def ident(value: str, what: str) -> str:
    """An unquoted Snowflake identifier, in upper case."""
    if not isinstance(value, str) or not IDENT_RE.fullmatch(value):
        raise UsageError(f"invalid {what}: {value!r} is not a plain Snowflake identifier")
    return value.upper()


def fqn(value: str, database: str, schema: str, what: str = "object") -> str:
    """DATABASE.SCHEMA.NAME; a bare name is placed in the given database and schema."""
    parts = value.split(".")
    if len(parts) == 1:
        parts = [database, schema, value]
    if len(parts) != 3:
        raise UsageError(f"invalid {what} {value!r}: use NAME or DATABASE.SCHEMA.NAME")
    return ".".join(ident(part, what) for part in parts)


# --------------------------------------------------------------------------- paths and files


def expand(path: str | os.PathLike) -> Path:
    """A path with `~` replaced by the home directory."""
    return Path(os.path.expanduser(str(path)))


def find_up(start: Path, names: tuple[str, ...]) -> Path | None:
    """The first `directory/name` that exists, walking from start up to the filesystem root."""
    here = start.resolve()
    for directory in (here, *here.parents):
        for name in names:
            if (directory / name).exists():
                return directory / name
    return None


def project_root(start: Path) -> Path | None:
    """Stop at the nearest Python project, deployment, Git or explicitly opened boundary."""
    here = start.resolve()
    selected = os.environ.get("DS_SESSION_PROJECT")
    for folder in (here, *here.parents):
        if str(folder) == selected or any((folder / marker).exists() or (folder / marker).is_symlink()
                                          for marker in ("pyproject.toml", "ds.yaml", ".git", "standards.json")):
            return folder
    return None


def inside(child: Path, parent: Path) -> bool:
    """True when child is strictly inside parent, after following symlinks."""
    child, parent = child.resolve(), parent.resolve()
    return child != parent and child.is_relative_to(parent)


def project_file(root: Path, relative: str, what: str = "file") -> Path:
    """A caller-supplied relative path, resolved inside the project; absolute and escaping paths are refused."""
    if not relative or Path(relative).is_absolute() or not inside(root / relative, root):
        raise UsageError(f"{what} must be a relative path inside the project: {relative!r}")
    return (root / relative).resolve()


def atomic_write(path: Path, text: str, mode: int | None = None) -> None:
    """Write UTF-8 text through a temporary file and a rename. Never writes through a symlink."""
    if path.is_symlink():
        raise DsError(f"refusing to write through a symlink: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    if mode is None:
        mode = (path.stat().st_mode & 0o777) if path.exists() else 0o644
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as out:
            out.write(text)
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


# Files that never go into an image, a wheel or a stage.
_EXCLUDED_DIRS = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache",
                  ".ipynb_checkpoints", "node_modules", ".ssh", ".snowflake", ".aws"}
_EXCLUDED_FILE = re.compile(
    r"(^\.env($|\.(?!example$).*))|(\.(pem|key|p12|pfx|jks|keystore)$)|(^id_(rsa|dsa|ecdsa|ed25519)(\.pub)?$)"
    r"|(^(credentials|connections|secrets)(\.\w+)?$)|(^\.netrc$)|(^\.pypirc$)|(\.pyc$)|(^\.DS_Store$)", re.IGNORECASE)


def excluded(relative: str) -> bool:
    """True for a path that must never leave the machine (secrets, keys, caches, VCS data, ds's own logs)."""
    parts = Path(relative).parts
    if parts[:2] == (".ds", "logs") or any(part in _EXCLUDED_DIRS for part in parts[:-1]):
        return True
    return bool(_EXCLUDED_FILE.search(parts[-1]))


def collect_files(root: Path, entries: list[str]) -> list[tuple[str, Path]]:
    """(relative path, file) for the named files and directories under root, without excluded files.

    A symlink that points outside the project is an error, not something to follow.
    """
    found: dict[str, Path] = {}
    for entry in entries:
        base = root / entry
        if not base.exists():
            continue
        project_file(root, entry, "artifact entry")
        for path in [base] if base.is_file() else sorted(p for p in base.rglob("*") if p.is_file()):
            relative = path.relative_to(root).as_posix()
            if excluded(relative):
                continue
            if not inside(path, root):
                raise DsError(f"{relative} is a symlink that leaves the project; it will not be packaged")
            found[relative] = path
    return sorted(found.items())


# --------------------------------------------------------------------------- processes


def which(tool: str) -> str | None:
    """The full path of a program on PATH, or None."""
    return shutil.which(tool)


def run(argv: list[str], *, cwd: Path | None = None, env: dict[str, str] | None = None, capture: bool = False,
        input: str | None = None) -> subprocess.CompletedProcess:
    """Run an argument list (never a shell string). Captured output is redacted."""
    try:
        done = subprocess.run([str(arg) for arg in argv], cwd=cwd, env=env, input=input, capture_output=capture, check=False,
                              text=True if (capture or input is not None) else None)
    except FileNotFoundError as exc:
        raise DsError(f"{argv[0]} is not installed or not on PATH") from exc
    if capture:
        done.stdout, done.stderr = redact(done.stdout or ""), redact(done.stderr or "")
    return done


def checked(argv: list[str], what: str, *, cwd: Path | None = None, env: dict[str, str] | None = None,
            input: str | None = None) -> subprocess.CompletedProcess:
    """run() with captured output; a nonzero exit becomes a DsError that names the step."""
    done = run(argv, cwd=cwd, env=env, capture=True, input=input)
    if done.returncode != 0:
        tail = (done.stderr or done.stdout).strip().splitlines()[-6:]
        raise DsError(f"{what} failed (exit {done.returncode}): " + " | ".join(tail))
    return done
