"""Options that several deploy commands share, written once so they read the same everywhere."""

from __future__ import annotations

from typing import Annotated

import typer

Connection = Annotated[str | None, typer.Option("--connection", help="Use this named Snowflake connection for this run.")]
Keychain = Annotated[str | None, typer.Option("--keychain", help="Use this Great GUI Keychain PAT for headless Snowflake authentication.")]
Tag = Annotated[str | None, typer.Option("--tag", help="Image tag; default is deploy.tag.")]
Eai = Annotated[list[str] | None, typer.Option("--eai", help="External access integration; repeatable; replaces deploy.eais.")]
Schema = Annotated[str | None, typer.Option("--schema", help="Target schema for this run.")]
DryRun = Annotated[bool, typer.Option("--dry-run", help="Show the plan and stop.")]
SkipBuild = Annotated[bool, typer.Option("--skip-build", help="Use the image that is already pushed.")]
