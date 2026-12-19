"""Scaffold ds extensions in a source checkout, preserving the existing code and regenerating its map."""

from __future__ import annotations

import ast
import builtins
import keyword
import re
import shutil
import symtable
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated

import typer

from ds import config, core, dev, options

Description = Annotated[str | None, typer.Option("--description", help="One line describing the new extension.")]
CLI = "src/ds/cli.py"
INIT = "src/ds/__init__.py"
TEMPLATES = "src/ds/data/templates"
PHASES = ("prepare", "check", "local", "remote")


@dataclass
class Plan:
    """The original and proposed text of each touched file, keyed by checkout-relative path."""

    root: Path
    before: dict[str, str | None] = field(default_factory=dict)
    after: dict[str, str] = field(default_factory=dict)

    def path(self, relative: str) -> Path:
        """Only edit ordinary files in the checkout, not links or their targets."""
        path = self.root / relative
        if not path.is_relative_to(self.root) or path.resolve() != path or path.is_symlink():
            raise core.DsError(f"unsafe path or symlink: {relative}")
        return path

    def read(self, relative: str) -> str:
        """Remember the exact original text, including newline style, before a targeted edit."""
        path = self.path(relative)
        if not path.is_file():
            raise core.DsError(f"missing checkout file: {relative}")
        text = path.read_bytes().decode("utf-8")
        self.before[relative] = text
        return text

    def new(self, relative: str, content: str) -> None:
        """Reserve an unused filename; never turn a create into an overwrite."""
        if self.path(relative).exists() or relative in self.before:
            raise core.DsError(f"{relative} already exists; nothing was written")
        self.before[relative] = None
        self.after[relative] = content

    def map_candidate(self) -> str:
        """Run the trusted checkout's generator on a disposable copy before changing the real sources."""
        with tempfile.TemporaryDirectory(prefix="ds-scaffold-") as directory:
            stage = Path(directory)
            for folder in ("src/ds", "tests"):
                shutil.copytree(self.root / folder, stage / folder, symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
            (stage / "scripts").mkdir()
            for file in ("pyproject.toml", "scripts/structure.py"):
                shutil.copyfile(self.path(file), stage / file)
            for relative, text in self.after.items():
                core.atomic_write(stage / relative, text)
            core.checked([sys.executable, "scripts/structure.py"], "checking the proposed extension", cwd=stage)
            return (stage / dev.MAP).read_text(encoding="utf-8")

    def apply(self) -> None:
        """Write validated edits, restoring already-written files if a later edit fails."""
        self.after[dev.MAP] = self.map_candidate()
        written: list[str] = []
        created: list[Path] = []
        try:
            for relative, text in self.after.items():
                path = self.path(relative)
                original = self.before[relative]
                if original is None:
                    if not path.parent.exists():
                        path.parent.mkdir()
                        created.append(path.parent)
                    with path.open("x", encoding="utf-8", newline="") as out:
                        written.append(relative)
                        out.write(text)
                else:
                    if path.read_bytes() != original.encode("utf-8"):
                        raise core.DsError(f"{relative} changed during generation; retry after reviewing it")
                    core.atomic_write(path, text)
                    written.append(relative)
        except BaseException:
            for relative in reversed(written):
                old = self.before[relative]
                if old is None:
                    self.path(relative).unlink(missing_ok=True)
                else:
                    core.atomic_write(self.path(relative), old)
            for folder in reversed(created):
                folder.rmdir()
            raise

    def finish(self, kind: str, name: str, test: str, dry_run: bool) -> dict:
        """Return the same file plan for preview and apply, plus the focused test and validation command."""
        self.read(dev.MAP)
        for path, text in self.after.items():
            if path.endswith(".py"):
                parse(text, path)
        changes = [{"path": path, "action": "create" if old is None else "update"} for path, old in self.before.items()]
        if not dry_run:
            try:
                self.apply()
            except OSError as exc:
                raise core.DsError(f"could not scaffold {kind} {name}: {exc}") from exc
        core.say(f"{'Dry run' if dry_run else 'Generated'}: {kind} {name} in {self.root}")
        for change in changes:
            core.say(f"  {change['action']:<12} {change['path']}")
        verify = [f"uv run --locked pytest {test}", "uv run --locked ds --json dev validate"]
        for instruction in verify:
            core.say(f"  {instruction}")
        return {"kind": kind, "name": name, "root": str(self.root), "dry_run": dry_run, "changes": changes, "verify": verify}


def begin(repo: Path | None) -> Plan:
    """Require a real source checkout, never an installed copy of ds."""
    root = dev.checkout(repo)
    if root is None:
        raise core.UsageError("run inside the ds source checkout or pass --repo PATH")
    return Plan(root)


def slug(value: str) -> str:
    """Accept one plain CLI word, safe for use in a module name and a path."""
    if not core.NAME_RE.fullmatch(value) or len(value) > 64:
        raise core.UsageError(f"invalid name {value!r}; use lowercase letters, digits and single hyphens, up to 64 characters")
    return value


def summary(description: str | None, default: str) -> str:
    """One line of prose for a Python docstring or template description."""
    text = default if description is None else description.strip()
    if not text or not text.isprintable():
        raise core.UsageError("--description must be one non-empty line")
    return text


def parse(text: str, file: str) -> ast.Module:
    """Check syntax without importing or executing the edited source."""
    try:
        return ast.parse(text, filename=file)
    except SyntaxError as exc:
        raise core.DsError(f"{file}:{exc.lineno}: {exc.msg}") from exc


def assignment(tree: ast.Module, name: str) -> ast.Assign:
    """Find a single top-level assignment rather than matching text in a comment or a string."""
    found = [
        node
        for node in tree.body
        if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == name for target in node.targets)
    ]
    if len(found) != 1:
        raise core.DsError(f"expected one literal assignment to {name}; nothing was written")
    return found[0]


def insert_line(text: str, line: int, content: str) -> str:
    """Insert before a one-based source line without reformatting the surrounding file."""
    lines = text.splitlines(keepends=True)
    newline = "\r\n" if "\r\n" in text else "\n"
    lines.insert(line - 1, (content + "\n").replace("\n", newline))
    return "".join(lines)


def register(plan: Plan, name: str, module: str) -> None:
    """Wire a new handler into the import block, command registry, optional group and package module list."""
    text = plan.read(CLI)
    tree = parse(text, CLI)
    commands = assignment(tree, "COMMANDS").value
    groups = assignment(tree, "GROUPS").value
    if not isinstance(commands, ast.Dict) or not isinstance(groups, ast.Dict):
        raise core.DsError("expected literal COMMANDS and GROUPS dictionaries")
    existing = {ast.literal_eval(key) for key in commands.keys}
    group = name.rpartition(" ")[0]
    parents = ast.literal_eval(groups)
    if name in existing or name in parents or group in existing:
        raise core.UsageError(f"command or group already exists or conflicts with {name!r}")
    imports = [node for node in tree.body if isinstance(node, ast.ImportFrom) and node.module == "ds"]
    if len(imports) != 1 or imports[0].lineno == imports[0].end_lineno:
        raise core.DsError("expected a single multiline 'from ds import' block in cli.py")
    block = imports[0]
    if module in {alias.name for alias in block.names}:
        raise core.DsError(f"{module} is already imported")
    position = next((alias.lineno for alias in block.names if alias.name > module), block.end_lineno)
    edits = [(position, f"    {module},"), (commands.end_lineno, f'    "{name}": {module}.main,')]
    if group and group not in parents:
        edits.append((groups.end_lineno, f'    "{group}": "Commands for {group}.",'))
    for line, addition in sorted(edits, reverse=True):
        text = insert_line(text, line, addition)
    plan.after[CLI] = text
    init = plan.read(INIT)
    modules = assignment(parse(init, INIT), "__all__").value
    if not isinstance(modules, ast.List) or module in ast.literal_eval(modules):
        raise core.DsError(f"cannot add {module} to __all__")
    position = next((item.lineno for item in modules.elts if ast.literal_eval(item) > module), modules.end_lineno)
    plan.after[INIT] = insert_line(init, position, f'    "{module}",')


def command(
    name: Annotated[list[str], typer.Argument(help="NAME or GROUP NAME, for example: deploy notebook.")],
    description: Description = None,
    repo: dev.Repo = None,
    dry_run: options.DryRun = False,
) -> dict:
    """Generate a registered command with a dry-run stub and a smoke test."""
    plan = begin(repo)
    words = [slug(word) for part in name for word in part.split(" ")]
    if len(words) not in (1, 2):
        raise core.UsageError("use NAME or GROUP NAME")
    label = " ".join(words)
    module = "cmd_" + "_".join(words).replace("-", "_")
    doc = summary(description, f"Scaffold for ds {label}.")
    register(plan, label, module)
    plan.new(
        f"src/ds/{module}.py",
        f'''"""The ds {label} command."""

from ds import core, options


def main(dry_run: options.DryRun = False) -> dict:
    {doc!r}
    # Replace this preview with the command's plan before implementing any writes.
    if not dry_run:
        raise core.DsError("{label} is not implemented; use --dry-run to preview the scaffold")
    core.say("Dry run: {label} is a scaffold; nothing was changed")
    return {{"command": "{label}", "dry_run": True, "status": "scaffold"}}
''',
    )
    test = f"tests/test_{module}.py"
    args = ", ".join(f'"{part}"' for part in words)
    plan.new(
        test,
        f"""import json


def test_{module}_preview(lab):
    done = lab.ds("--json", {args}, "--dry-run")
    assert done.returncode == 0, done.stdout + done.stderr
    assert json.loads(done.stdout)["data"]["dry_run"] is True
    assert not lab.events()
""",
    )
    return plan.finish("command", label, test, dry_run)


def template(
    name: Annotated[str, typer.Argument(help="New template ID.")],
    extends: Annotated[str, typer.Option("--extends", help="Existing template to inherit from.")] = "base",
    description: Description = None,
    repo: dev.Repo = None,
    dry_run: options.DryRun = False,
) -> dict:
    """Create an inherited template manifest and a test comparing preview and created files."""
    plan = begin(repo)
    folder = f"{TEMPLATES}/{slug(name)}"
    if plan.path(folder).exists():
        raise core.DsError(f"template {name!r} already exists")
    if not plan.path(f"{TEMPLATES}/{slug(extends)}/template.yaml").is_file():
        raise core.UsageError(f"unknown parent template {extends!r}; see {core.program()} templates list")
    doc = summary(description, f"A {name} project.")
    plan.new(f"{folder}/template.yaml", config.dump_yaml({"description": doc, "extends": extends}))
    identifier = name.replace("-", "_")
    test = f"tests/test_template_{identifier}.py"
    plan.new(
        test,
        f'''import json


def test_template_{identifier}(lab):
    args = ["sample-project", "--type", "{name}", "--no-install", "--no-git"]
    preview = lab.ds("--json", "create", *args, "--dry-run")
    root = lab.code / "sample-project"
    assert preview.returncode == 0 and not root.exists(), preview.stdout + preview.stderr
    created = lab.ds("create", *args)
    assert created.returncode == 0, created.stdout + created.stderr
    paths = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())
    assert paths == json.loads(preview.stdout)["data"]["files"]
''',
    )
    return plan.finish("template", name, test, dry_run)


def wire_step(text: str, nodes: ast.List, module: str, function: str, before: str | None) -> str:
    """Splice a single name into a literal phase list, preserving comments and existing step order."""
    if before is not None:
        matches = [
            node
            for node in nodes.elts
            if before == ast.unparse(node) or (isinstance(node, ast.Name) and before == f"{module}.{node.id}")
        ]
        if len(matches) != 1:
            raise core.UsageError(f"--before must identify exactly one step in this phase: {before!r}")
        line, column = matches[0].lineno, matches[0].col_offset
        addition = f"{function}, "
    elif nodes.elts:
        line, column = nodes.elts[-1].end_lineno, nodes.elts[-1].end_col_offset
        addition = f", {function}"
    else:
        line, column = nodes.lineno, nodes.col_offset + 1
        addition = function
    # AST columns count UTF-8 bytes, not characters.
    lines = text.encode("utf-8").splitlines(keepends=True)
    original = lines[line - 1]
    lines[line - 1] = original[:column] + addition.encode("utf-8") + original[column:]
    return b"".join(lines).decode("utf-8")


def step(
    name: Annotated[str, typer.Argument(help="New step function name, for example: check_inputs.")],
    flow: Annotated[str, typer.Option("--flow", help="Exact flow ID from dev inspect, such as deploy.JOB.")],
    phase: Annotated[str, typer.Option("--phase", help="prepare, check, local or remote.")],
    before: Annotated[
        str | None, typer.Option("--before", help="Insert before this step; otherwise append to the phase.")
    ] = None,
    description: Description = None,
    repo: dev.Repo = None,
    dry_run: options.DryRun = False,
) -> dict:
    """Wire a typed no-op into one flow variant and add a registration test. Never run the flow."""
    plan = begin(repo)
    function = slug(name.replace("_", "-")).replace("-", "_")
    if keyword.iskeyword(function) or hasattr(builtins, function):
        raise core.UsageError(f"reserved step name {name!r}")
    if not re.fullmatch(r"[a-z][a-z0-9_]*\.[A-Z][A-Z0-9_]*", flow) or phase not in PHASES:
        raise core.UsageError(f"use --flow module.FLOW and --phase one of {', '.join(PHASES)}")
    module, constant = flow.split(".")
    path = f"src/ds/{module}.py"
    if not plan.path(path).is_file():
        raise core.UsageError(f"unknown flow {flow!r}; see ds dev describe")
    text = plan.read(path)
    tree = parse(text, path)
    if function in symtable.symtable(text, path, "exec").get_identifiers():
        raise core.UsageError(f"{function} is already defined or used in {path}")
    flows = [
        node
        for node in tree.body
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and ast.unparse(node.value.func) == "engine.Flow"
    ]
    selected = [node for node in flows if any(isinstance(target, ast.Name) and target.id == constant for target in node.targets)]
    if len(selected) != 1:
        raise core.UsageError(f"unknown or ambiguous flow {flow!r}; see ds dev describe")
    nodes = next((kw.value for kw in selected[0].value.keywords if kw.arg == phase), None)
    if not isinstance(nodes, ast.List):
        raise core.DsError(f"{flow}.{phase} must be a literal list")
    text = wire_step(text, nodes, module, function, before)
    doc = "Scaffold only (no-op): " + summary(description, function.replace("_", " "))
    stub = f"""def {function}(deploy: engine.Deploy) -> None:
    {doc!r}
    # Implement the {phase} step here, then update its docstring and test.


"""
    plan.after[path] = insert_line(text, flows[0].lineno, stub)
    test = f"tests/test_step_{module}_{function}.py"
    plan.new(
        test,
        f"""from ds import {module}


def test_{function}_registration():
    assert {flow}.{phase}.count({module}.{function}) == 1
""",
    )
    return {**plan.finish("step", function, test, dry_run), "flow": flow, "phase": phase, "before": before}
