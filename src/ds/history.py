"""`ds history`: this project's deployment records."""

from __future__ import annotations

from typing import Annotated

import typer

from ds import config, core, engine


def row(record: dict) -> list[object]:
    """One deployment record as a table row."""
    objects = ", ".join(f"{o['action']} {o['type']} {o['name'].split('.')[-1]}" for o in record.get("objects", []))
    return [
        record.get("time"),
        record.get("command"),
        record.get("by"),
        f"{record.get('database')}.{record.get('schema')}",
        str(record.get("status")) + (" (fake)" if record.get("fake") else ""),
        objects,
        str(record.get("git_commit") or "")[:8] + ("+dirty" if record.get("dirty") else ""),
    ]


def history(
    limit: Annotated[
        int | None, typer.Option("--limit", min=1, help="Most records to return (JSON default: 20; text: all).")
    ] = None,
    offset: Annotated[int, typer.Option("--offset", min=0, help="Skip this many newest records.")] = 0,
) -> dict:
    """Show this project's deployment records, newest first."""
    project = config.load_project(config.load_defaults())
    found = list(reversed(engine.records(project.root)))
    total = len(found)
    if limit is None and core.json_output.get():
        limit = 20
    found = found[offset : offset + limit if limit else None]
    end = offset + len(found)
    data = {
        "project": project.name,
        "records": found,
        "total": total,
        "offset": offset,
        "next_offset": end if end < total else None,
    }
    if not total:
        core.say(f"{project.name} has no deployment records yet ({engine.RECORDS})")
        return data
    if not found:
        core.say(f"no deployments at offset {offset}")
        return data
    core.table(
        f"{project.name}: {len(found)} deployment{'' if len(found) == 1 else 's'}",
        ["time", "command", "by", "target", "result", "objects", "commit"],
        [row(record) for record in found],
    )
    if any(record.get("status") == "submitted" for record in found):
        core.say(
            "`submitted` means the job was accepted, not that it finished; `ds deploy logs` shows how it ended.", style="dim"
        )
    return data
