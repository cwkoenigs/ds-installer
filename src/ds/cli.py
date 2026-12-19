"""The `ds` command: every command it has, and the function that runs each one."""

from __future__ import annotations

import io
import json
import sys
from contextlib import redirect_stdout
from typing import Annotated

import typer

from ds import (
    core,
    create,
    deploy,
    dev,
    discover,
    doctor,
    generate,
    history,
    knowledge,
    logs,
    projects,
    promote,
    run,
    shell,
    task,
)

# The whole command tree. Each prefix names a group; the final word is the command.
COMMANDS = {
    "doctor": doctor.doctor,
    "templates list": discover.templates,
    "templates show": discover.show,
    "projects": projects.list_projects,
    "open": projects.open_project,
    "recent": projects.recent,
    "info": projects.info,
    "status": projects.status,
    "project resolve": discover.resolve,
    "create": create.create,
    "find": knowledge.find,
    "check": knowledge.check,
    "record": knowledge.record,
    "run": run.run,
    "deploy job": deploy.job,
    "deploy ml-job": deploy.ml_job,
    "deploy service": deploy.service,
    "deploy task": task.task,
    "deploy logs": logs.logs,
    "promote model": promote.model,
    "history": history.history,
    "dev describe": dev.describe,
    "dev inspect": dev.inspect,
    "dev validate": dev.validate,
    "dev new command": generate.command,
    "dev new template": generate.template,
    "dev new step": generate.step,
}
GROUPS = {
    "dev new": "Scaffold a command, template or deployment step in a ds checkout. Preview with --dry-run.",
    "dev": "Explore the ds architecture, trace a command or validate a source checkout.",
    "templates": "List project types and inspect their files before creating anything.",
    "project": "Resolve the project, target and object names without contacting Snowflake.",
    "deploy": "Deploy this project to Snowflake and read what it logged.",
    "promote": "Promote a model to another environment.",
}
CONTEXT = {"run": {"allow_interspersed_args": False}}  # `ds run` hands every later argument to the command it runs


def show_version(value: bool) -> None:
    """Print the version and stop, when --version was given."""
    if value:
        print(f"{core.program()} {core.version()}")
        raise typer.Exit()


def root(
    version: Annotated[
        bool, typer.Option("--version", "-V", callback=show_version, is_eager=True, help="Show the version.")
    ] = False,
    machine: Annotated[bool, typer.Option("--json", help="Return one JSON result. Put this before the command.")] = False,
) -> None:
    """Create projects, repeat local work, deploy Python workloads to Snowflake and see what was deployed.

    In a terminal, start without arguments and type / to browse commands.
    """
    core.json_output.set(machine)


def build() -> typer.Typer:
    """The Typer app, built from COMMANDS in the order written there."""
    app = typer.Typer(
        name=core.program(),
        add_completion=False,
        no_args_is_help=True,
        rich_markup_mode="rich",
        pretty_exceptions_enable=False,
        context_settings={"help_option_names": ["-h", "--help"]},
    )
    app.callback()(root)
    groups: dict[str, typer.Typer] = {}
    for name, function in COMMANDS.items():
        *parts, leaf = name.split()
        parent = app
        for depth, word in enumerate(parts, 1):
            group = " ".join(parts[:depth])
            if group not in groups:
                groups[group] = typer.Typer(help=GROUPS[group], no_args_is_help=True, rich_markup_mode="rich")
                parent.add_typer(groups[group], name=word)
            parent = groups[group]
        parent.command(leaf, context_settings=CONTEXT.get(name))(function)
    return app


app = build()


def sanitized(value: object) -> object:
    """Redact individual strings before encoding, including values containing quotes or newlines."""
    if isinstance(value, str):
        return core.redact(value)
    if isinstance(value, dict):
        return {key: sanitized(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [sanitized(item) for item in value]
    return value


def json_main(args: list[str]) -> int:
    """Run the same command handlers, returning one result or one error, including for parser failures."""
    code, message, data = core.OK, "", None
    try:
        # Typer prints help and version directly and returns an exit code instead of a command result.
        with redirect_stdout(io.StringIO()) as help_text:
            result = app(args=args, prog_name=core.program(), standalone_mode=False)
        if isinstance(result, int):
            code = result
            if code:
                message = "interrupted" if code == 130 else "command failed"
            else:
                data = {"text": help_text.getvalue().strip()}
        else:
            data = result
    except core.DsError as exc:
        code, message, data = exc.code, str(exc), exc.data
    except typer.TyperException as exc:
        code, message = exc.exit_code, exc.format_message() or "missing subcommand; use --help"
    except (KeyboardInterrupt, typer.Abort):
        code, message = 130, "interrupted"
    except OSError as exc:
        code, message = core.FAIL, str(exc)
    except (ValueError, LookupError, TypeError, AttributeError):
        # Third-party errors can include credentials, request bodies or the full command line.
        code, message = core.FAIL, "unexpected failure; check the project, configuration and installed tools"
    error = {"code": code, "message": message} if code else None
    try:
        document = json.dumps(sanitized({"ok": not code, "data": data, "error": error}), allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        code = core.FAIL
        document = json.dumps({"ok": False, "data": None, "error": {"code": code, "message": "invalid JSON result"}})
    print(document)
    return code


def main() -> None:
    """Select output mode before parsing so invalid options also get the requested error format."""
    args = sys.argv[1:]
    if args in ([], ["/"]) and sys.stdin.isatty() and sys.stdout.isatty():
        shell.start(app, initial="/" if args else "")
        return
    if args == ["doctor", "--json"]:
        args.reverse()
    if args[:1] == ["--json"]:
        sys.exit(json_main(args))
    try:
        app(prog_name=core.program())
    except core.DsError as exc:
        core.error(str(exc))
        sys.exit(exc.code)
    except KeyboardInterrupt:
        sys.exit(130)
