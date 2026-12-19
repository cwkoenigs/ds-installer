"""`ds deploy logs`: read what the project's latest deployment, or a named object, has logged."""

from __future__ import annotations

import sys
import time
from datetime import datetime
from typing import Annotated

import typer

from ds import core, engine, fake, options

LOGGABLE = ("JOB_SERVICE", "SERVICE", "ML_JOB")  # the record types that have logs


def log_object(deploy: engine.Deploy, name: str | None) -> str:
    """The object to read: an exact name, a bare name in the target schema, or the project's latest deployment."""
    history = [item["name"] for record in reversed(engine.records(deploy.project.root)) for item in record.get("objects", [])
               if item.get("type") in LOGGABLE]
    if name is None:
        if not history:
            raise core.DsError(f"{engine.RECORDS} has no job or service for this project; deploy one, or pass --name")
        return history[0]
    wanted = core.fqn(name, deploy.target.database, deploy.target.schema, "name")
    if name.count(".") == 2 or deploy.snow.status(wanted) is not None:
        return wanted
    base = wanted.split(".")[-1]  # an ML Job's real name carries a generated suffix
    match = next((n for n in history if n.split(".")[-1] == base or n.split(".")[-1].startswith(base + "_")), None)
    if match is None:
        raise core.DsError(f"{wanted} does not exist and no recorded deployment matches {name!r}")
    return match


def one_container(deploy: engine.Deploy, fqn: str, container: str | None) -> str:
    """The container to read: the one asked for, or the only one the object has."""
    names = deploy.snow.containers(fqn)
    if container and container not in names:
        raise core.DsError(f"{fqn} has no container {container!r}; it has: {', '.join(names)}")
    if not container and len(names) != 1:
        raise core.DsError(f"{fqn} has {len(names)} containers ({', '.join(names)}); pass --container")
    return container or names[0]


def unseen(previous: list[str], current: list[str]) -> list[str]:
    """Lines not shown yet, by position and overlap, so identical lines that really repeat are all kept."""
    if current[:len(previous)] == previous:
        return current[len(previous):]
    for size in range(min(len(previous), len(current)), 0, -1):
        if previous[-size:] == current[:size]:
            return current[size:]
    return current


def logs(
    name: Annotated[str | None, typer.Option("--name", help="DATABASE.SCHEMA.NAME or a bare name; default is the latest deployment.")] = None,
    container: Annotated[str | None, typer.Option("--container", help="Needed when the object has several containers.")] = None,
    no_follow: Annotated[bool, typer.Option("--no-follow", help="Read once instead of polling until the workload ends.")] = False,
    connection: options.Connection = None, keychain: options.Keychain = None,
) -> dict:
    """Read the logs of the project's latest deployment, or of a named object. Exit 1 when the workload failed."""
    deploy = engine.start("deploy logs", connection=connection, keychain=keychain)
    fqn = log_object(deploy, name)
    state = deploy.snow.status(fqn)
    if state is None:
        raise core.DsError(f"{fqn} does not exist any more, so there are no logs to read")
    container = one_container(deploy, fqn, container)
    core.say(f"logs of {fqn}, container {container}", style="dim")
    shown: list[str] = []
    previous: list[str] = []
    while True:
        current = [core.redact(line) for line in deploy.snow.logs(fqn, container)]
        fresh = unseen(previous, current)
        if not core.json_output.get():
            sys.stdout.write("".join(line + "\n" for line in fresh))
            sys.stdout.flush()
        shown, previous = shown + fresh, current
        if state in engine.ENDED or no_follow:
            break
        time.sleep(deploy.snow.poll_seconds)
        state = deploy.snow.status(fqn) or "GONE"
    saved = deploy.project.root / ".ds" / "logs" / f"{fqn.split('.')[-1].lower()}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.log"
    core.atomic_write(saved, "\n".join(shown) + ("\n" if shown else ""))
    core.say(f"{len(shown)} lines saved to {saved}", style="dim")
    data = {"object": fqn, "container": container, "status": state, "fake": fake.directory() is not None,
            "path": str(saved), "line_count": len(shown), "lines": shown}
    if state == "FAILED":
        raise core.DsError(f"{fqn} FAILED", data=data)
    core.say(f"{fqn} is {state}" + ("" if state in engine.ENDED else " (not finished)"))
    return data
