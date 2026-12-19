"""Discover local Python projects and report on them without loading code or connecting to Snowflake."""

from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path
from typing import Annotated

import typer

from ds import config, core, engine

RECENT_LIMIT = 20
Target = Annotated[str | None, typer.Argument(help="Project name or folder. Defaults to the current project.")]


def metadata(root: Path) -> dict:
    """Read only the project table. Local Python projects need not have a ds.yaml or a Snowflake-safe name."""
    path = root / "pyproject.toml"
    try:
        table = tomllib.loads(path.read_text(encoding="utf-8")).get("project")
    except (OSError, ValueError) as exc:
        raise core.UsageError(f"cannot read {path}: {exc}") from exc
    if not isinstance(table, dict) or not isinstance(table.get("name"), str) or not table["name"].strip():
        raise core.UsageError(f"{path} needs a [project] name")
    return table


def describe(root: Path) -> dict:
    """Stable identity for one project: the resolved directory, not just its display name."""
    root = root.resolve()
    table = metadata(root)
    return {"name": table["name"].strip(), "root": str(root), "has_deploy_config": (root / "ds.yaml").is_file()}


def current(start: Path | None = None) -> Path | None:
    """Find the nearest project file, including when started in a subdirectory."""
    root = core.project_root(start or Path.cwd())
    return root if root and (root / "pyproject.toml").is_file() else None


def recent_path() -> Path:
    """Keep recent projects in this workspace, preserving the original list for home installs."""
    workspace = Path(os.environ.get("DS_WORKSPACE", ""))
    if workspace.is_absolute() and workspace.resolve() != Path.home().resolve():
        return workspace / "ds-work" / "recent-projects.json"
    return Path.home() / ".ds" / "recent-projects.json"


def recent_roots() -> list[Path]:
    """Read recent locations without creating files or silently overwriting unreadable state."""
    path = recent_path()
    if not path.exists():
        return []
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise core.DsError(f"cannot read the recent project list: {path}") from exc
    if not isinstance(stored, list) or not all(isinstance(p, str) and Path(p).is_absolute() for p in stored):
        raise core.DsError(f"invalid recent project list: {path}")
    return [Path(p) for p in stored[:RECENT_LIMIT]]


def remember(root: Path) -> None:
    """Move a successfully opened folder to the front of the local list."""
    roots = [root.resolve(), *recent_roots()]
    paths = list(dict.fromkeys(str(path) for path in roots))[:RECENT_LIMIT]
    core.atomic_write(recent_path(), json.dumps(paths, indent=2) + "\n", mode=0o600)


def available(roots: list[Path]) -> list[dict]:
    """Skip missing, inaccessible and malformed neighbors. Explicit opens still report the error."""
    found = {}
    for path in roots:
        try:
            if not (path / "pyproject.toml").is_file():
                continue
            item = describe(path)
        except (OSError, core.DsError):
            continue
        found[item["root"]] = item
    return list(found.values())


def discover(directory: Path | None = None, origin: Path | None = None) -> list[dict]:
    """Inspect only direct children of the configured parent and nearby project folders, plus recent paths."""
    roots = []
    parents = set()
    if directory is not None:
        base = core.expand(directory).resolve()
        if not base.is_dir():
            raise core.UsageError(f"not a directory: {directory}")
        parents.add(base)
        roots.append(base)
    else:
        defaults = config.load_defaults()
        parent = core.expand(defaults.create.get("base_path") or ".").resolve()
        parents.add(parent)
        legacy = (Path.home() / "ds-work/projects").resolve()
        if parent == legacy or config.installed_projects() is not None:
            parents.update((legacy, Path.home() / "ds-projects"))
        for start in (origin or Path.cwd(), Path.cwd()):
            project = current(start)
            if project:
                roots.append(project)
            neighbor = project.parent if project else start
            if neighbor != Path(neighbor.anchor):
                parents.add(neighbor)
        try:
            roots.extend(recent_roots())
        except core.DsError:
            pass  # A broken history file must not prevent opening another project.
    for parent in parents:
        try:
            roots.extend(
                p for p in parent.iterdir() if not p.name.startswith(".") and not p.is_symlink() and p.is_dir()
            )
        except OSError as exc:
            if directory is not None:
                raise core.DsError(f"cannot list {parent}: {exc}") from exc
    return sorted(available(roots), key=lambda item: (item["name"].casefold(), item["root"]))


def resolve(target: str | None, origin: Path | None = None) -> dict:
    """Resolve an explicit folder or an unambiguous local name. Never guess between duplicates."""
    if target is None:
        root = current()
        if root is None:
            raise core.DsError("no Python project here; use /projects to browse or /open with a folder")
        return describe(root)
    path = core.expand(target)
    if "/" in target or target in (".", "..", "~"):
        if not path.is_dir():
            raise core.UsageError(f"not a project folder: {target}")
        return describe(path)
    matches = [
        item
        for item in discover(origin=origin)
        if target.casefold() in (item["name"].casefold(), Path(item["root"]).name.casefold())
    ]
    if not matches:
        raise core.DsError(f"project {target!r} not found; use /projects or specify its full path")
    if len(matches) != 1:
        paths = ", ".join(item["root"] for item in matches)
        raise core.UsageError(f"more than one project matches {target!r}; use a full path: {paths}")
    return matches[0]


def matching(items: list[dict], query: str) -> list[dict]:
    """Case-insensitive substring search across project name and full path."""
    return [item for item in items if query.casefold() in (item["name"] + " " + item["root"]).casefold()]


def report(items: list[dict], empty: str) -> dict:
    """List projects with distinguishable paths, including a useful empty state."""
    if not items:
        core.say(empty)
    for item in items:
        core.say(f"  {item['name']:<22} {item['root']}")
    return {"projects": items, "count": len(items)}


def list_projects(
    query: Annotated[str, typer.Argument(help="Match part of a project name or path.")] = "",
    directory: Annotated[
        Path | None, typer.Option("--dir", help="Search only this folder and its immediate children.")
    ] = None,
) -> dict:
    """Browse local projects or search by name and path."""
    return report(
        matching(discover(directory), query), f"No matching projects. Try {core.program()} projects --dir PATH or {core.program()} create NAME."
    )


def open_project(target: Annotated[str, typer.Argument(help="Project name or path to its folder.")]) -> dict:
    """Resolve a project folder. In the interactive menu, /open also switches the active project."""
    item = resolve(target)
    core.say(item["root"])
    return item


def recent() -> dict:
    """Show recently opened projects, newest first, ignoring folders that no longer exist."""
    return report(available(recent_roots()), "No recent projects yet. Open a project in the interactive menu.")


def deployment(root: Path) -> dict:
    """Resolve only the local target and non-secret deploy settings, never credentials or arbitrary task data."""
    if not (root / "ds.yaml").is_file():
        return {"state": "not_configured"}
    local = {}
    try:
        defaults = config.load_defaults()
        project = config.load_project(defaults, start=root)
        local = {
            "entrypoint": project.text("entrypoint"),
            "tag": project.text("tag"),
            "connection": project.text("connection") or "default",
        }
        target = config.resolve_target(defaults, project)
        return {
            "state": "configured",
            **local,
            "database": target.database,
            "schema": target.schema,
            "schema_source": target.schema_source,
            "warehouse": target.warehouse,
            "compute_pool": target.compute_pool,
            "stage": target.stage,
            "repository": target.repository,
        }
    except core.DsError as exc:
        return {"state": "unresolved", "reason": str(exc), **local}


def info(target: Target = None) -> dict:
    """Show project metadata, declared dependencies and the local deployment target."""
    item = resolve(target)
    root = Path(item["root"])
    table = metadata(root)
    declared = table.get("dependencies", [])
    if not isinstance(declared, list) or not all(isinstance(dep, str) for dep in declared):
        raise core.UsageError(f"{root}/pyproject.toml: project.dependencies must be a list of strings")
    deps = [dep.partition("@")[0].strip() + " @ [direct reference]" if "@" in dep else dep for dep in declared]
    deploy = deployment(root)
    core.say(f"  {item['name']}  {table.get('version', '')}")
    core.say(f"  Folder        {root}")
    core.say(f"  Python        {table.get('requires-python') or 'not specified'}")
    core.say(f"  Dependencies  {', '.join(deps) or 'none declared'}")
    if deploy["state"] == "configured":
        core.say(f"  Target        {deploy['database']}.{deploy['schema']}  ({deploy['connection']})")
    else:
        core.say(f"  Target        {deploy.get('reason', 'not configured (no ds.yaml)')}")
    for key in ("warehouse", "compute_pool", "stage", "repository", "entrypoint", "tag"):
        if deploy.get(key):
            core.say(f"  {key.replace('_', ' ').capitalize():<14}{deploy[key]}")
    return {
        **item,
        "version": table.get("version"),
        "requires_python": table.get("requires-python"),
        "dependencies": deps,
        "deployment": deploy,
    }


def git_status(root: Path) -> dict:
    """Read the branch, revision and worktree state without refreshing the index or fetching."""
    if not core.which("git"):
        return {"state": "unavailable"}
    result = core.run(
        [
            "git",
            "--no-optional-locks",
            "-c",
            "core.fsmonitor=false",
            "status",
            "--porcelain=v2",
            "--branch",
            "--untracked-files=normal",
        ],
        cwd=root,
        capture=True,
    )
    if result.returncode:
        return {"state": "not_a_repository" if not core.find_up(root, (".git",)) else "unavailable"}
    lines = result.stdout.splitlines()
    header = dict(line[2:].split(" ", 1) for line in lines if line.startswith("# branch."))
    commit = header.get("branch.oid")
    return {
        "state": "dirty" if any(not line.startswith("# ") for line in lines) else "clean",
        "branch": header.get("branch.head"),
        "commit": None if commit == "(initial)" else commit,
    }


def environment(root: Path) -> dict:
    """Inspect the project's .venv without starting an interpreter from the project."""
    folder = root / ".venv"
    if not folder.exists():
        return {"state": "missing"}
    python = folder / "bin/python"
    try:
        lines = (folder / "pyvenv.cfg").read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return {"state": "incomplete"}
    values = {key.strip(): value.strip() for line in lines if "=" in line for key, value in [line.split("=", 1)]}
    return {
        "state": "present" if python.is_file() and os.access(python, os.X_OK) else "incomplete",
        "version": values.get("version_info") or values.get("version"),
    }


def status(target: Target = None) -> dict:
    """Check Git, the local Python environment and the last recorded deployment. No network access."""
    item = resolve(target)
    root = Path(item["root"])
    git, env = git_status(root), environment(root)
    records = engine.records(root)
    latest = None
    if records:
        latest = {key: records[-1].get(key) for key in ("time", "command", "status", "fake", "database", "schema")}
    core.say(f"  {item['name']}  {root}")
    revision = str(git.get("commit") or "")[:8]
    summary = "  ".join(value for value in (git.get("branch"), revision, git["state"].replace("_", " ")) if value)
    core.say(f"  Git           {summary}")
    core.say(f"  Environment   .venv {env['state']}  {env.get('version') or ''}")
    if latest:
        source = " (simulated)" if latest["fake"] else ""
        dest = f"  {latest['database']}.{latest['schema']}" if latest["database"] and latest["schema"] else ""
        core.say(f"  Last record   {latest['time']}  {latest['command']}{dest}  {latest['status']}{source}")
        if latest["status"] == "submitted":
            core.say("  Submitted is not a completed run. Check deployment logs for the outcome.")
    else:
        core.say("  Last record   none recorded")
    return {**item, "git": git, "environment": env, "last_deployment": latest}
