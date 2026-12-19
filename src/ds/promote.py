"""`ds promote model`: copy one model version from one database and schema to another."""

from __future__ import annotations

import dataclasses
from typing import Annotated

import typer

from ds import core, engine


def place(value: str, option: str) -> tuple[str, str]:
    """DATABASE.SCHEMA as a pair of identifiers."""
    parts = value.split(".")
    if len(parts) != 2:
        raise core.UsageError(f"{option} takes DATABASE.SCHEMA, not {value!r}")
    return core.ident(parts[0], "database"), core.ident(parts[1], "schema")


def model_versions(deploy: engine.Deploy) -> None:
    """Check the source has the version, and decide how it lands in the target: create, add or replace."""
    origin, target, version = deploy.origin, deploy.name, deploy.version
    there = deploy.snow.model(origin)
    if there is None or version not in [v.upper() for v in there["versions"]]:
        raise core.DsError(f"{origin} has no version {version}" if there else f"{origin} does not exist or is not visible")
    existing = deploy.snow.model(target)
    if existing is None:
        deploy.mode = "create"
    elif version not in [v.upper() for v in existing["versions"]]:
        deploy.mode = "add_version"
    elif deploy.replace:
        deploy.mode = "replace_version"
    else:
        raise core.DsError(f"{target} already has version {version}; pass --replace-version to replace it")


def copy_model(deploy: engine.Deploy) -> None:
    """Copy the version into the target: CREATE MODEL, or ALTER MODEL ... ADD VERSION."""
    deploy.snow.copy_model(deploy.origin, deploy.name, deploy.version, deploy.mode)
    deploy.objects.append({"type": "MODEL", "name": deploy.name, "action": "CREATE" if deploy.mode == "create" else "ALTER"})
    deploy.status = "deployed"
    engine.note(deploy, "model", "COPIED", f"{deploy.origin} {deploy.version} -> {deploy.name} ({deploy.mode.replace('_', ' ')})")


def set_default_version(deploy: engine.Deploy) -> None:
    """Make the copied version the target model's default."""
    deploy.snow.set_default_version(deploy.name, deploy.version)
    engine.note(deploy, "default", "SET", f"{deploy.name} now defaults to {deploy.version}")


def model(
    model_name: Annotated[str, typer.Argument(metavar="MODEL", help="Model name.")],
    version: Annotated[str, typer.Argument(metavar="VERSION", help="Version to copy.")],
    source: Annotated[str, typer.Option("--from", help="Where the model is now: DATABASE.SCHEMA.")],
    destination: Annotated[str, typer.Option("--to", help="Where to copy it: DATABASE.SCHEMA.")],
    set_default: Annotated[bool, typer.Option("--set-default/--no-set-default", help="Make the copied version the target's default.")] = True,
    replace_version: Annotated[bool, typer.Option("--replace-version", help="Replace the version if the target already has it.")] = False,
    dry_run: Annotated[bool, typer.Option("--dry-run", help="Show the plan and stop.")] = False,
) -> dict:
    """Copy one model version from one database and schema to another."""
    deploy = engine.start("promote model", dry_run=dry_run)
    base, dest = place(source, "--from"), place(destination, "--to")
    if base == dest:
        raise core.UsageError("--from and --to are the same place")
    deploy.target = dataclasses.replace(deploy.target, database=dest[0], schema=dest[1], schema_source="--to")
    name = core.ident(model_name, "model name")
    deploy.origin, deploy.name = f"{base[0]}.{base[1]}.{name}", f"{dest[0]}.{dest[1]}.{name}"
    deploy.version, deploy.replace = core.ident(version, "version"), replace_version
    engine.fact(deploy, "Model", f"{deploy.origin} version {deploy.version} -> {deploy.name}")
    return engine.go(deploy, PROMOTE if set_default else PROMOTE_COPY_ONLY)


# --------------------------------------------------------------------------- the flows

PROMOTE = engine.Flow(
    prepare=[],
    check=[model_versions],
    local=[],
    remote=[copy_model, set_default_version],
)
PROMOTE_COPY_ONLY = engine.Flow(  # --no-set-default
    prepare=[],
    check=[model_versions],
    local=[],
    remote=[copy_model],
)
