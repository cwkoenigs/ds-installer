"""Read packaged templates and resolve project targets without running a build or opening a connection."""

from __future__ import annotations

from typing import Annotated

import typer

from ds import config, core, create, options


def templates() -> dict:
    """List the installed template IDs, descriptions and parent templates."""
    items = [{"id": kind, **create.manifest(kind)} for kind in create.template_names()]
    for item in items:
        core.say(f"  {item['id']:<12} {item['description']}")
    return {"templates": items}


def show(
    kind: Annotated[str, typer.Argument(metavar="TYPE", help="Template ID from the templates list.")],
    file: Annotated[str | None, typer.Option("--file", help="Read one unrendered file using its exact listed path.")] = None,
) -> dict:
    """Show inherited template files or read one raw file before creating a project."""
    create.check_kind(kind)
    files = create.template_files(kind)
    if file is not None:
        if file not in files:
            raise core.UsageError(f"no such file in {kind!r}; use a path from {core.program()} templates show {kind}")
        text = files[file].read_text(encoding="utf-8")
        if not core.json_output.get():
            typer.echo(core.redact(text), nl=False)
        return {"id": kind, "file": file, "content": text}
    layers = create.layers(kind)
    core.say(f"{kind}: {create.manifest(kind)['description']}")
    core.say(f"  layers       {', '.join(layers)}")
    for path in sorted(files):
        core.say(f"    {path}")
    return {"id": kind, **create.manifest(kind), "layers": layers, "files": sorted(files)}


def resolve(
    name: Annotated[str | None, typer.Argument(help="Optional bare or fully qualified Snowflake object name.")] = None,
    schema: options.Schema = None,
    connection: options.Connection = None,
) -> dict:
    """Resolve the local project's deploy target and optional object name. Does not check existence."""
    defaults = config.load_defaults()
    project = config.load_project(defaults)
    target = config.resolve_target(defaults, project, schema)
    profile = connection if connection is not None else target.connection
    qualified = core.fqn(name, target.database, target.schema) if name is not None else None
    core.say(f"  project      {project.name}  ({project.root})")
    core.say(f"  connection   {profile}")
    core.say(f"  target       {target.database}.{target.schema}  (schema from {target.schema_source})")
    if qualified:
        core.say(f"  object       {qualified}")
    return {
        "project": project.name,
        "root": str(project.root),
        "connection": profile,
        "database": target.database,
        "schema": target.schema,
        "schema_source": target.schema_source,
        "object": qualified,
    }
