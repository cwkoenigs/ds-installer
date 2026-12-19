"""`ds run`: run a command, or record and replay commands kept in RUNBOOK.md.

A command is stored as one reversibly quoted line and always executed as an argument list,
never through a shell, so spaces, quotes, `;`, `$` and `*` arrive in the child exactly as typed.
"""

from __future__ import annotations

import re
import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated

import typer

from ds import core, create, projects

FILE = "RUNBOOK.md"
_COMMAND = re.compile(r"^###\s+(`+)(.*)\1\s*$")
_ALIAS = re.compile(r"^-\s+Alias:\s*(.*?)\s*$")
_SECRET_OPTION = re.compile(r"^--?[\w-]*(password|passwd|token|secret|api[-_]?key|private[-_]?key|credential)[\w-]*(=.*)?$", re.IGNORECASE)
_SECRET_ASSIGNMENT = re.compile(r"^\w*(PASSWORD|PASSWD|TOKEN|SECRET|API_?KEY|PRIVATE_?KEY)\w*=.+", re.IGNORECASE)


def normalize(name: str) -> str:
    """A workflow name as it is stored: lower case, with anything else as single hyphens."""
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


@dataclass
class Entry:
    """One recorded command, and where it sits in RUNBOOK.md."""

    workflow: str
    command: str
    description: str = ""
    alias: str = ""
    other: list[str] = field(default_factory=list)  # lines ds does not manage; kept as they are
    start: int = -1
    end: int = -1

    def lines(self) -> list[str]:
        """The entry as RUNBOOK.md lines: a heading that quotes the command, its description, its alias."""
        longest = max((len(run) for run in re.findall(r"`+", self.command)), default=0)
        fence = "`" * (longest + 1)
        heading = f"### {fence} {self.command} {fence}" if longest else f"### `{self.command}`"
        body = (self.description.splitlines() if self.description else []) + [""]
        return [heading, *body, *([f"- Alias: {self.alias}"] if self.alias else []), *self.other, ""]


def root_for(start: Path | None = None) -> Path:
    """Use the same boundary as project discovery and deployment, or the current directory."""
    here = (start or Path.cwd()).resolve()
    return core.project_root(here) or here


def starter_actions(root: Path) -> dict[str, list[str]]:
    """Offer known commands only for matching files in the active project, including older scaffolds."""
    actions = {}
    try:
        metadata = projects.metadata(root)
        name = core.check_project_name(metadata["name"])
    except core.DsError:
        return {}
    package = core.package_name(name)
    source = root / "src" / package

    def unchanged(kind: str, file: str) -> bool:
        """Do not suggest a sample-specific action once its implementation has changed."""
        path = source / file
        template = create.TEMPLATES / kind / "src/__pkg__" / file
        try:
            return (path.is_file() and not path.is_symlink() and path.stat().st_size < 8192
                    and path.read_bytes() == template.read_bytes().replace(b"{{pkg}}", package.encode()).replace(b"{{name}}", name.encode()))
        except OSError:
            return False

    kind = None
    if (root / "ds.yaml").is_file() and (source / "job.py").is_file():
        kind = "ml"
    elif (root / "scripts/run_analysis.py").is_file():
        kind = "analysis"
    elif (source / "cli.py").is_file():
        scripts = metadata.get("scripts")
        if isinstance(scripts, dict) and scripts.get(name) == package + ".cli:main" and unchanged("python-cli", "cli.py"):
            kind = "python-cli"
        else:
            actions["Try the CLI"] = ["uv", "run", "python", "-m", package + ".cli", "--help"]
    elif (root / "app.py").is_file() and unchanged("streamlit-app", "data.py"):
        kind = "streamlit-app"
    elif unchanged("python-package", "metrics.py"):
        kind = "python-package"
    elif (root / "tests/test_import.py").is_file() and (source / "__init__.py").is_file() and not (root / "ds.yaml").exists():
        kind = "base"
    if kind:
        label, command, _ = create.example(kind, name)
        if kind == "ml" and not all(unchanged(kind, file) for file in ("job.py", "data.py", "pipeline.py")):
            label = "Run project job"
        actions[label] = command
    if (root / "tests").is_dir():
        actions["Run tests"] = ["uv", "run", "pytest", "-q"]
    return actions


def parse(text: str) -> tuple[list[str], list[Entry]]:
    """The file's lines and the recorded entries found in them."""
    lines, entries = text.splitlines(), []
    workflow, current, fenced = "general", None, False
    for number, line in enumerate(lines):
        fenced ^= line.lstrip().startswith("```")
        heading = not fenced and re.match(r"^#{1,3}\s", line)
        if heading and current is not None:
            current.end, current = number, None
        match = _COMMAND.match(line) if heading else None
        if match:
            current = Entry(workflow, match[2][1:-1] if len(match[1]) > 1 else match[2], start=number)
            entries.append(current)
        elif heading and line.startswith("## "):
            workflow = normalize(line[3:]) or "general"
        elif current is not None and line.strip():
            alias = _ALIAS.match(line)
            if alias:
                current.alias = alias[1]
            elif line.startswith("- ") or current.alias or current.other:
                current.other.append(line)
            else:
                current.description = (current.description + "\n" + line).strip("\n")
    if current is not None:
        current.end = len(lines)
    return lines, entries


def load(root: Path, must_exist: bool = True) -> tuple[list[str], list[Entry]]:
    """RUNBOOK.md of this root, as its lines and its entries; an empty runbook when it may be missing."""
    path = root / FILE
    if path.is_symlink():
        core.project_file(root, FILE, "runbook")
    if not path.is_file():
        if path.exists() or path.is_symlink():
            raise core.DsError(f"expected a runbook file at {path}")
        if must_exist:
            raise core.DsError(f"no {FILE} in {root}; use run list to see available commands")
        return ["# Runbook", ""], []
    return parse(path.read_text(encoding="utf-8"))


def carries_secret(argv: list[str]) -> str | None:
    """Why a command visibly carries a secret, or None. Best effort: it cannot judge every command."""
    for arg in argv:
        if _SECRET_OPTION.match(arg) or _SECRET_ASSIGNMENT.match(arg):
            return arg.split("=")[0]
        if core.redact(arg) != arg:
            return "a credential in an argument"
    return None


def record(root: Path, argv: list[str], workflow: str | None, alias: str | None, description: str | None) -> Entry:
    """Add a command to RUNBOOK.md, or update it when the same command is already there."""
    reason = carries_secret(argv)
    if reason:
        raise core.UsageError(f"not recorded and not run: the command carries a secret ({reason}). "
                         "Pass secrets through the environment and record the command without them.")
    if alias is not None and (not re.fullmatch(r"[A-Za-z0-9][\w.-]*", alias) or alias.lower() == "list"):
        raise core.UsageError(f"invalid alias {alias!r}")
    wanted = normalize(workflow) if workflow else None
    if workflow and not wanted:
        raise core.UsageError(f"invalid workflow name {workflow!r}")
    command = shlex.join(argv)
    lines, entries = load(root, must_exist=False)
    if alias and any(e.alias.lower() == alias.lower() and e.command != command for e in entries):
        raise core.UsageError(f"alias {alias!r} already names another command")
    entry: Entry | None = next((e for e in entries if e.command == command and wanted in (None, e.workflow)), None)
    if entry:  # the same command again: update it in place instead of adding a duplicate
        entry.alias = alias or entry.alias
        entry.description = description if description is not None else entry.description
        lines[entry.start:entry.end] = entry.lines()
    else:
        entry = Entry(wanted or "general", command, description or "", alias or "")
        last = max((e.end for e in entries if e.workflow == entry.workflow), default=None)
        if last is None:
            while lines and not lines[-1].strip():
                lines.pop()
            lines += ["", f"## {entry.workflow}", "", *entry.lines()]
        else:
            lines[last:last] = ([""] if lines[last - 1].strip() else []) + entry.lines()
    core.atomic_write(root / FILE, "\n".join(lines).rstrip("\n") + "\n")
    return entry


def execute(argv: list[str], cwd: Path | None = None) -> int:
    """Run one argument list with the terminal attached; return its exit code the way a shell would."""
    try:
        if core.json_output.get():
            # Keep the child's streams off the result channel, without buffering a whole build in memory.
            with subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  text=True, errors="replace") as child:
                for line in child.stdout:
                    sys.stderr.write(core.redact(line))
                code = child.wait()
        else:
            code = subprocess.run(argv, cwd=cwd, check=False).returncode
    except FileNotFoundError:
        core.error(f"program not found: {argv[0]}")
        return 127
    except PermissionError:
        core.error(f"not executable: {argv[0]}")
        return 126
    return 128 - code if code < 0 else code


def replay(root: Path, steps: list[Entry]) -> int:
    """Run the steps in order from the runbook root and stop at the first failure. `cd` moves later steps only."""
    cwd = root
    for step in steps:
        argv = shlex.split(step.command)
        core.say(f"$ {step.command}", style="dim")
        if argv[:1] == ["cd"]:
            target = (cwd / core.expand(argv[1] if len(argv) > 1 else "~")).resolve()
            if len(argv) > 2 or not target.is_dir():
                core.error(f"cd: not a directory: {' '.join(argv[1:])} (from {cwd})")
                return core.FAIL
            cwd = target
        elif argv:
            code = execute(argv, cwd)
            if code != 0:
                core.error(f"this step exited {code}; the remaining steps were not run")
                return code
    return core.OK


def result(code: int, *, recorded: bool = False, executed: bool = True) -> dict:
    """Keep child exit codes, including when recording succeeded but execution failed."""
    data = {"recorded": recorded, "executed": executed, "exit_code": code if executed else None}
    if code:
        if core.json_output.get():
            raise core.DsError(f"command exited {code}", code=code, data=data)
        raise typer.Exit(code)
    return data


def run(
    args: Annotated[list[str] | None, typer.Argument(help="A command, a workflow or alias name, or `list`.")] = None,
    add: Annotated[bool, typer.Option("--add", help="Record the command in RUNBOOK.md, then run it.")] = False,
    no_run: Annotated[bool, typer.Option("--no-run", help="With --add: record the command without running it.")] = False,
    description: Annotated[str | None, typer.Option("--description", "-d", help="Description for a recorded command.")] = None,
    workflow: Annotated[str | None, typer.Option("--workflow", "-w", help="Section to record into.")] = None,
    alias: Annotated[str | None, typer.Option("--alias", "-a", help="Short name for a recorded command.")] = None,
) -> dict:
    """Run a command, or record and replay commands kept in RUNBOOK.md.

    Options go before the command; put `--` before the child's own options:
    run --add -w checks -a smoke -- uv run pytest -q
    """
    args, root = list(args or []), root_for()
    literal = "--" in sys.argv  # everything after `--` is the child's and is never interpreted
    if not args:
        raise core.UsageError("nothing to run: give a command, a workflow or alias name, or `list`")
    if add:
        entry = record(root, args, workflow, alias, description)
        core.say(f"recorded in {root / FILE} under {entry.workflow}: {entry.command}", style="dim")
        return result(core.OK if no_run else execute(args), recorded=True, executed=not no_run)
    if no_run or workflow or alias or description:
        raise core.UsageError("--no-run, --workflow, --alias and --description only apply with --add")
    if not literal and args[0] == "list" and len(args) <= 2:
        _, entries = load(root, must_exist=False)
        chosen = [e for e in entries if len(args) == 1 or e.workflow == normalize(args[1])]
        if not chosen and len(args) == 2:
            raise core.DsError(f"no workflow named {args[1]!r} in {root / FILE}")
        starters = starter_actions(root) if len(args) == 1 else {}
        if starters:
            core.say(f"Local commands · run from {root}")
            for label, command in starters.items():
                core.say(f"  {label}: {shlex.join(command)}")
        if chosen:
            core.table(str(root / FILE), ["workflow", "alias", "command", "description"],
                       [[e.workflow, e.alias, e.command, e.description.splitlines()[0] if e.description else ""] for e in chosen])
        else:
            core.say("No saved commands yet. To save one in the menu, use /run --add --no-run --alias NAME -- COMMAND.")
        return {"path": str(root / FILE), "starters": [
            {"label": label, "command": shlex.join(command)} for label, command in starters.items()
        ], "entries": [
            {"workflow": e.workflow, "alias": e.alias, "command": e.command, "description": e.description} for e in chosen
        ]}
    if not literal and len(args) == 1 and (root / FILE).is_file():
        _, entries = load(root)
        steps = [e for e in entries if e.workflow == normalize(args[0])]
        steps = steps or [e for e in entries if e.alias and e.alias.lower() == args[0].lower()][:1]
        if steps:
            return result(replay(root, steps))
    return result(execute(args))
