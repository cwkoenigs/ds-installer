"""Agent development interface: read the architecture map, trace a command and check a ds checkout."""

from __future__ import annotations

import sys
import tomllib
from pathlib import Path
from typing import Annotated

import typer

from ds import config, core

Repo = Annotated[Path | None, typer.Option("--repo", help="Root of the ds source checkout; defaults to searching upwards.")]
MAP = "structure.yaml"
REFRESH = "uv run python scripts/structure.py"
EXTENSIONS = {
    "command": "dev new command [GROUP] NAME registers a dry-run stub in COMMANDS and adds a test.",
    "module": "List new modules in src/ds/__init__.py. Import whole modules and annotate parameters.",
    "step": "dev new step NAME --flow MODULE.FLOW --phase PHASE wires one typed no-op into a flow.",
    "template": "dev new template TYPE --extends base creates an inherited manifest and a creation test.",
    "test": "Use lab.ds in tests/ with lab.fake() for simulated infrastructure. Check text and --json.",
}


def checkout(repo: Path | None) -> Path | None:
    """Find the ds sources, never mistaking a generated project or an unrelated map for this repository."""
    here = Path.cwd().resolve()
    for candidate in [core.expand(repo).resolve()] if repo else [here, *here.parents]:
        project = candidate / "pyproject.toml"
        if not (candidate / "src/ds/cli.py").is_file() or not project.is_file():
            continue
        try:
            metadata = tomllib.loads(project.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise core.UsageError(f"cannot read {project}: {exc}") from exc
        if metadata.get("project", {}).get("name") == "ds":
            return candidate
    if repo:
        raise core.UsageError(f"not a ds source checkout: {repo}; expected pyproject.toml and src/ds/cli.py")
    return None


def snapshot(repo: Path | None, *, announce: bool = True) -> tuple[dict, dict]:
    """Read a local map or the one shipped with ds; never run code to discover a command."""
    root = checkout(repo)
    packaged = Path(__file__).with_name(MAP)
    if root is None and not packaged.is_file() and Path(__file__).parent.parent.name == "src":
        root = Path(__file__).resolve().parents[2]  # editable installation, invoked outside its checkout
    path = root / MAP if root else packaged
    if not path.is_file():
        raise core.DsError(f"missing {path}; run `{REFRESH}` in the ds checkout")
    data = config.load_yaml(path, "ds architecture map")
    if data.get("package") != "ds" or not all(isinstance(data.get(k), dict) for k in ("commands", "files", "flows")):
        raise core.DsError(f"invalid ds map: {path}; regenerate it with `{REFRESH}`")
    source = {"kind": "checkout" if root else "installed", "path": str(path), "version": data.get("version")}
    if announce:
        core.say(f"  {source['kind']} map: {path}")
    return source, data


def describe(repo: Repo = None) -> dict:
    """List commands, modules and extension points from the checkout or installed map."""
    source, data = snapshot(repo)
    commands = {name: entry["does"] for name, entry in data["commands"].items()}
    modules = {name: entry["for"] for name, entry in data["files"].items()}
    core.say(f"  {len(commands)} commands, {len(data['flows'])} flows, {len(modules)} modules")
    for name, description in commands.items():
        core.say(f"    {name:<18} {description}")
    core.say("  extension points")
    for kind, tip in EXTENSIONS.items():
        core.say(f"    {kind:<12} {tip}")
    core.say(f"  trace: {Path(sys.argv[0]).name} dev inspect deploy job")
    core.say(f"  in the checkout: {REFRESH}  then  uv run ds dev validate")
    return {
        "source": source,
        "commands": commands,
        "global_options": data.get("global_options", {}),
        "modules": modules,
        "flows": list(data["flows"]),
        "extensions": EXTENSIONS,
        "refresh": REFRESH,
        "validate": "uv run ds dev validate",
    }


def inspect(
    command: Annotated[list[str], typer.Argument(help="Exact command, for example: deploy job.")],
    repo: Repo = None,
) -> dict:
    """Trace a command to its handler, dependencies, flow steps and direct test examples."""
    source, data = snapshot(repo)
    name = " ".join(" ".join(command).split())
    entry = data["commands"].get(name)
    if not entry:
        matches = [key for key in data["commands"] if key.startswith(name + " ")]
        hint = "choose " + ", ".join(matches) if matches else "see ds dev describe"
        raise core.UsageError(f"unknown command {name!r}; {hint}")
    module, function = entry["runs"].split(".", 1)
    file = data["files"][f"{module}.py"]
    location = entry.get("source", f"src/ds/{module}.py")
    calls = file.get("calls", {}).get(function, [])
    flows = {key: data["flows"][key] for key in entry.get("flows", [])}
    steps = {}
    core.say(f"  {name}: {entry['does']}")
    core.say(f"  handler      {entry['runs']}  ({location})")
    core.say(f"  calls        {', '.join(calls) or 'none'}")
    for section in ("arguments", "options"):
        for flag, detail in entry.get(section, {}).items():
            core.say(f"    {flag:<22} {detail}")
    for key, phases in flows.items():
        core.say(f"  {key}")
        for phase, functions in phases.items():
            core.say(f"    {phase:<10} {', '.join(functions) or '-'}")
            for step in functions:
                owner, symbol = step.split(".", 1)
                info = data["files"][f"{owner}.py"]
                steps[step] = {
                    "file": f"src/ds/{owner}.py",
                    "does": info["functions"][symbol],
                    "calls": info.get("calls", {}).get(symbol, []),
                }
    tests = entry.get("tests", [])
    core.say("  direct test examples" if tests else "  no direct test examples indexed")
    for test in tests:
        core.say(f"    {test}")
    return {
        "source": source,
        "command": name,
        "does": entry["does"],
        "handler": entry["runs"],
        "location": location,
        "arguments": entry.get("arguments", {}),
        "options": entry.get("options", {}),
        "uses": file.get("uses", []),
        "calls": calls,
        "flows": flows,
        "steps": steps,
        "tests": tests,
    }


def validate(
    repo: Repo = None,
    quick: Annotated[bool, typer.Option("--quick", help="Check only architecture, command contracts and map freshness.")] = False,
) -> dict:
    """Run the checkout's map checker, Ruff and pytest. Reports failures without rewriting the map."""
    root = checkout(repo)
    if root is None:
        raise core.UsageError("validation needs a ds source checkout; run there or pass --repo PATH")
    if not (root / "scripts/structure.py").is_file():
        raise core.DsError(f"missing ds map checker in {root}: expected scripts/structure.py")
    checks = [("structure", [sys.executable, "scripts/structure.py", "--check"])]
    if not quick:
        checks += [
            ("ruff", ["uv", "run", "--locked", "ruff", "check"]),
            ("pytest", ["uv", "run", "--locked", "python", "-m", "pytest"]),
        ]
    results = []
    for label, argv in checks:
        try:
            process = core.run(argv, cwd=root, capture=True)
            code = process.returncode
            output = (process.stdout + "\n" + process.stderr).strip()
        except core.DsError as exc:
            code, output = exc.code, str(exc)
        status = "failed" if code else "passed"
        detail = output[-4000:]
        results.append(
            {"name": label, "status": status, "exit_code": code, "output": detail, "truncated": len(output) > len(detail)}
        )
        core.outcome(label, status.upper())
        if detail:
            core.say(detail)
    report = {"root": str(root), "quick": quick, "checks": results}
    failed = [item["name"] for item in results if item["exit_code"]]
    if failed:
        raise core.DsError(f"validation failed: {', '.join(failed)}", data=report)
    return report
