"""Interactive slash menu over the same Typer command tree as the one-shot CLI."""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import subprocess
import sys
from collections import deque
from pathlib import Path

import typer
from canon_lib import ui_style as ui
from canon_lib import widgets
from prompt_toolkit.application import get_app_or_none, in_terminal
from rich.console import Console
from rich.text import Text
from typer.core import TyperCommand, TyperGroup
from typer.main import get_command

from ds import config, core, create, dev, generate, knowledge, projects, run, terminal

Node = TyperCommand | TyperGroup
APP_DIRS = (Path("/Applications"), Path.home() / "Applications") if sys.platform == "darwin" else ()
BUILTINS = {"edit": "open the project in your editor and exit",
            "help": "show keyboard shortcuts or type /help COMMAND", "exit": "return to the shell"}
HINTS = {
    "check": "see applicable rules and wiki collection status",
    "find": "search published rules and project evidence",
    "record": "preview a finding for project review",
    "projects": "browse and search local projects",
    "open": "switch projects by name or folder",
    "recent": "reopen a recent project",
    "info": "see Python, dependencies and deploy settings",
    "status": "check Git, environment and last deployment",
    "templates": "browse project templates",
    "templates list": "list templates and descriptions",
    "templates show": "browse files by template",
    "project resolve": "show the project and target",
    "deploy job": "build and submit a container job",
    "deploy ml-job": "submit a Python ML job",
    "deploy service": "create or update a service",
    "deploy task": "schedule a job or watch streams",
    "deploy logs": "read and save workload logs",
    "promote model": "copy a model version between schemas",
    "dev describe": "list commands and extension points",
    "dev new command": "start a command with a preview test",
    "dev new template": "extend an existing project template",
    "dev new step": "insert a step into one flow",
    "project": "resolve a project or object name",
    "create": "start a project from a template",
    "deploy": "preview a deployment or get logs",
    "promote": "copy a model version",
    "run": "choose a project task or enter a command",
    "history": "view deployment records",
    "doctor": "check this installation",
    "dev": "explore and extend ds",
    "dev new": "generate a command, template or step",
    "dev inspect": "trace a command to source and tests",
    "dev validate": "check architecture, lint and tests",
}


def catalog(app: typer.Typer) -> dict[str, Node]:
    """Index the live command tree, including generated commands and nested groups."""
    entries: dict[str, Node] = {}

    def walk(parent: TyperGroup, prefix: str) -> None:
        for word, node in parent.commands.items():
            path = prefix + word
            entries[path] = node
            if isinstance(node, TyperGroup):
                walk(node, path + " ")

    walk(get_command(app), "")
    return entries


def menu(entries: dict[str, Node]) -> dict[str, str]:
    """Add drill-down targets for inspection and template reads without duplicating a command registry."""
    paths = {path: HINTS.get(path, (node.help or "").split("\n")[0].rstrip(".")) for path, node in entries.items()}
    # Prioritize the common starting points, without hiding newly registered groups.
    first = ("create", "projects", "open", "recent", "info", "status", "run", "deploy")
    if os.getenv("DS_TK"):
        first = ("create", "find", "check", "record", "projects", "open", "status", "run")
    result = {**{name: paths[name] for name in first if name in paths}, **paths, **BUILTINS}
    result.update({f"dev inspect {name}": detail for name, detail in paths.items()})
    for kind in create.template_names():
        try:
            detail = create.manifest(kind)["description"].rstrip(".")
        except core.DsError:
            detail = "broken manifest; run /doctor"
        result[f"templates show {kind}"] = detail
    return result


LABELS = {
    "--type": "Template",
    "--dir": "Parent folder",
    "--install": "Set up environment",
    "--git": "Initialize Git",
    "--extends": "Parent template",
    "--repo": "Source checkout",
    "--no-follow": "Read logs once",
    "--eai": "Access integrations",
    "--arg": "Arguments",
    "--keychain": "Keychain item",
    "--before": "Insert before",
    "--spec": "Specification",
    "--tag": "Image tag",
    "--skip-build": "Use existing image",
    "--wait": "Wait for completion",
    "--replace": "Replace running job",
    "--set-default": "Set as default",
}
EXAMPLES = {
    "find": "missing warehouse deliveries",
    "record": "Missing deliveries",
    "create": "weekly-forecast",
    "dev new command": "deploy notebook",
    "dev new step": "check_inputs",
    "dev new template": "weekly",
    "promote model": "forecast",
    "run": "uv run pytest",
}


def fields_for(path: str, node: TyperCommand) -> list[widgets.Field]:
    """Turn the actual CLI parameters into editable settings, with choices and project defaults."""
    defaults = config.load_defaults().create if path == "create" else {}
    fields = []
    for param in node.params:
        option = param.param_type_name == "option"
        key = param.opts[0] if option else param.name
        if key in ("--dry-run", "--knowledge-revision") or (key == "--purpose" and not os.getenv("DS_TK")):
            continue
        label = LABELS.get(key, key.removeprefix("--").replace("_", " ").replace("-", " ").capitalize())
        hint = (param.help or "").rstrip(".")
        default = "" if param.default is None else str(param.default)
        choices = None
        if getattr(param, "is_flag", False):
            default = "yes" if param.default or key == "--no-follow" else "no"
            choices = [("yes", "Yes"), ("no", "No")]
        elif key in ("--type", "--extends"):
            choices = [(kind, kind) for kind in create.template_names()]
            hint = "Choose the project files to start with"
        elif key == "--phase":
            choices = [(phase, phase) for phase in generate.PHASES]
        elif key == "--flow":
            _, data = dev.snapshot(None, announce=False)
            choices = [(flow, flow) for flow in data["flows"]]
        elif key == "--job-type":
            choices = [("", "Project default"), ("ml-job", "ML job"), ("spcs", "Container job")]
        elif key == "--dir":
            default = str(defaults.get("base_path") or ".")
        elif key == "--python-version":
            default = str(defaults.get("python_version") or "3.12")
        if param.multiple:
            hint = "Separate values with spaces; quote a value containing spaces"
        if key == "name" and path == "create":
            label, hint = "Project name", "Use lowercase letters, digits and single hyphens"
        example = EXAMPLES.get(path, "") if not option and not fields else ""
        fields.append(
            widgets.Field(key, label, default, hint=hint, required=param.required, choices=choices, example=example)
        )
    return fields


def arguments(node: TyperCommand, values: dict[str, str]) -> list[str]:
    """Build a literal argv from choices, including negative flags, repeated options and quoted names."""
    args = []
    for param in node.params:
        option = param.param_type_name == "option"
        key = param.opts[0] if option else param.name
        value = values.get(key, "")
        if not value:
            continue
        if getattr(param, "is_flag", False):
            enabled = value == "yes"
            if enabled != bool(param.default):
                args.append(key if enabled else param.secondary_opts[0])
        elif option:
            items = shlex.split(value) if param.multiple else [value]
            args.extend(f"{key}={item}" for item in items)
        elif param.nargs == -1:
            args.extend(shlex.split(value))
        else:
            args.append(value)
    return args


async def edit(field: widgets.Field, current: str) -> str | None:
    """Show all available choices together, with template descriptions or a focused text editor."""
    if not field.choices:
        return await terminal.ask(field.label, field.hint, current, "e.g. " + field.example if field.example else "")
    items = []
    selected = 0
    for i, (value, label) in enumerate(field.choices):
        if value == current:
            label += " (current)"
            selected = i
        detail = ""
        if field.key in ("--type", "--extends"):
            detail = create.manifest(value)["description"].rstrip(".")
        items.append((value, label, detail))
    return await terminal.pick(field.label, items, field.hint, selected)


async def settings(name: str, node: TyperCommand, values: dict[str, str]) -> list[str] | None:
    """Collect missing inputs, then let the user review and change each value without remembering flags."""
    fields = fields_for(name, node)
    for field in fields:
        values.setdefault(field.key, field.value)
    subject = HINTS.get(name, name)
    title = "Create a project" if name == "create" else subject[:1].upper() + subject[1:]
    preview = any("--dry-run" in p.opts for p in node.params)
    action = "Preview changes" if preview else "Continue"
    note = "Nothing will be written" if preview else "Review before running"
    required = [field for field in fields if field.required]
    cursor = next((i for i, field in enumerate(required) if not values[field.key]), len(required))
    while cursor < len(required):
        field = required[cursor]
        value = await edit(field, values[field.key])
        if value is None:
            if cursor == 0:
                return None
            cursor -= 1
        elif value:
            values[field.key] = value
            cursor += 1
    selected = 0
    warning = ""
    while True:
        items = [("submit", action, note)]
        for field in fields:
            value = values[field.key]
            shown = dict(field.choices or []).get(value, value) or "Use default"
            if field.key == "--before" and not value:
                shown = "End of phase"
            if field.key == "--keychain" and value:
                shown = "Configured"
            items.append((field.key, field.label, core.redact(shown)))
        key = await terminal.pick(
            title, items, warning or "Select a setting to change it, or continue with these values.", selected
        )
        if key is None:
            return None
        if key == "submit":
            try:
                if name == "create":
                    core.check_project_name(values["name"])
                    create.python_range(values["--python-version"] or "3.12")
                return arguments(node, values)
            except (core.DsError, ValueError) as exc:
                warning = core.redact(str(exc))
                continue
        selected = next(i for i, item in enumerate(items) if item[0] == key)
        field = fields[selected - 1]
        value = await edit(field, values[key])
        if value is not None:
            if field.required and not value:
                warning = f"{field.label} is required"
                continue
            values[key] = value
            warning = ""
            selected = 0


def starter_actions() -> dict[str, list[str]]:
    """Offer literal commands only from the project root where they would run."""
    root = projects.current()
    return run.starter_actions(root) if root and root == Path.cwd().resolve() else {}


def project_editor(root: Path) -> tuple[str, str] | None:
    """Prefer Cortex Code desktop. The separate cortex chat CLI is not a folder opener."""
    for name, app, command in (("Cortex Code", "Cortex Code", "coco"), ("VS Code", "Visual Studio Code", "code")):
        candidates = [folder / f"{app}.app/Contents/Resources/app/bin/code" for folder in APP_DIRS]
        if executable := core.which(command):
            candidates.append(Path(executable))
        for path in candidates:
            if (path.is_absolute() and path.is_file() and os.access(path, os.X_OK)
                    and not path.is_relative_to(root) and not path.resolve().is_relative_to(root)):
                return name, str(path)
    return None


def editor_step() -> tuple[str, str] | None:
    """Only offer an editor for the active project, never a parent repository."""
    root = projects.current()
    editor = project_editor(root) if root else None
    return (f"Open in {editor[0]}", "/edit") if editor else None


def next_step(completed: str = "") -> tuple[str, str] | None:
    """Suggest just one action. Enter on a run suggestion opens its review, never a subprocess."""
    if not completed and (edit_project := editor_step()):
        return edit_project
    actions = starter_actions()
    if not completed:
        for label, argv in actions.items():
            return label, display(["run", "--", *argv])
    elif "Run tests" in actions and "pytest" not in shlex.split(completed):
        return "Run tests", display(["run", "--", *actions["Run tests"]])
    if os.getenv("DS_TK") and (Path.cwd() / "standards.json").is_file():
        return "Check team guidance", "/check"
    return editor_step()


def run_output(args: list[str], out: Console) -> int:
    """Stream a local command live and keep a bounded, redacted tail in the session."""
    argv = [sys.executable, "-P", "-m", "ds", "run", *args]
    tail = deque(maxlen=40)
    count = 0
    with subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors="replace", env=dict(os.environ, NO_COLOR="1", PYTHONUNBUFFERED="1")) as child:
        for line in child.stdout:
            safe = core.redact("".join(ch for ch in line.expandtabs() if ch.isprintable()))
            print(safe, flush=True)
            tail.append(terminal.clip(safe, 1600))
            count += 1
        code = child.wait()
    label = next((label for label, cmd in starter_actions().items() if args == ["--", *cmd]), "")
    subject = {"Run sample pipeline": "Pipeline", "Run tests": "Tests", "Run analysis": "Analysis"}.get(label, "Command")
    if code in (130, -2):  # shell exit code or direct SIGINT
        out.print(ui.outcome("warn", "Local app stopped" if label == "Start local app" else f"{subject} interrupted"))
    elif code:
        out.print(ui.outcome("err", f"{subject} failed", f"exit {code}"))
    else:
        out.print(ui.outcome("ok", f"{subject} finished"))
    if count > len(tail):
        out.print(ui.hint(f"Last {len(tail)} lines of {count}"))
    for line in tail:
        out.print(Text("    " + line))
    if not any(tail):
        out.print(ui.hint("The command produced no output"))
    return code


async def run_menu() -> list[str] | None:
    """Offer local workflows and literal command entry, without executing anything on selection."""
    _, entries = run.load(run.root_for(), must_exist=False)
    starters = starter_actions()
    items = [("starter:" + label, label, shlex.join(cmd)) for label, cmd in starters.items()]
    if entries:
        items.append(("list", "View runbook", "Show saved commands"))
    workflows = list(dict.fromkeys(entry.workflow for entry in entries if entry.workflow != "list"))
    for workflow in workflows:
        count = sum(entry.workflow == workflow for entry in entries)
        items.append(("workflow:" + workflow, workflow, f"Run {count} recorded step{'s' if count != 1 else ''}"))
    items.append(("command", "Custom command", "Enter a program and its arguments"))
    selected = await terminal.pick("What would you like to run?", items, "Review before running")
    if selected is None:
        return None
    if selected.startswith("starter:"):
        return ["--", *starters[selected.removeprefix("starter:")]]
    if selected == "command":
        line = await terminal.ask(
            "Run a command", "Arguments are passed literally, without a shell", "", EXAMPLES["run"]
        )
        return ["--", *shlex.split(line)] if line else None
    return [selected.removeprefix("workflow:")]


def activate(item: dict, out: Console, *, created: bool = False) -> None:
    """Switch this CLI process only; a history write failure must not hide a successful switch."""
    root = Path(item["root"])
    os.chdir(root)
    os.environ["PWD"] = str(root)
    os.environ["DS_SESSION_PROJECT"] = str(root)
    screen = get_app_or_none()
    name = core.redact(item["name"])
    if isinstance(screen, terminal.Screen):
        screen.project = name
        screen.suggestion = next_step()
    if not created:
        out.print(ui.outcome("ok", f"Opened {name}"))
    try:
        projects.remember(root)
    except (OSError, core.DsError) as exc:
        out.print(ui.outcome("warn", "Could not save recent projects", core.redact(str(exc))))


async def project_menu(name: str, args: list[str], out: Console) -> str:
    """Open by exact name or folder, or browse nearby and recent projects with live filtering."""
    screen = get_app_or_none()
    origin = screen.origin if isinstance(screen, terminal.Screen) else None
    query = " ".join(args)
    if name == "open" and query:
        activate(projects.resolve(query, origin), out)
        return ""
    if name == "recent":
        items = projects.available(projects.recent_roots())
        if not items:
            out.print(ui.hint("No recent projects. Try /projects or /open with a folder."))
            return ""
        title = "Recent projects"
    else:
        items = projects.discover(origin=origin)
        title = "Open a project" if name == "open" else "Projects"
    current = projects.current()
    rows = []
    for item in items:
        path = Path(item["root"])
        label = item["name"] + (" (active)" if path == current else "")
        short = str(Path("~") / path.relative_to(Path.home())) if path.is_relative_to(Path.home()) else str(path)
        rows.append((str(path), core.redact(label), core.redact(short)))
    target = await terminal.browse(title, rows, query)
    if target == "":
        target = await terminal.ask(
            "Open a project", "Enter a folder containing pyproject.toml", "", "~/projects/example"
        )
    if not target:
        return "/"
    activate(projects.resolve(target, origin), out)
    return ""


def create_and_open(args: list[str], out: Console) -> None:
    """Open only the exact destination returned by a successful, confirmed project creation."""
    result = core.run([sys.executable, "-P", "-m", "ds", "--json", "create", *args], capture=True)
    response = json.loads(result.stdout)
    data = response.get("data") or {}
    steps = {step["name"]: step for step in data.get("steps", [])}
    if result.returncode or not response["ok"]:
        screen = get_app_or_none()
        if isinstance(screen, terminal.Screen) and steps.get("skeleton", {}).get("status") == "CREATED":
            screen.suggestion = (f"Open {data['project']} folder", display(["open", data["directory"]]))
        for step in steps.values():
            if step["status"] in ("FAILED", "PENDING"):
                level = "err" if step["status"] == "FAILED" else "warn"
                out.print(ui.outcome(level, step["name"], core.redact(step["detail"])))
        raise core.DsError(response["error"]["message"])
    if data.get("dry_run") is False:
        activate(projects.describe(Path(data["directory"])), out, created=True)
        pending = steps["git"]["status"] == "PENDING"
        heading = "Project created" if pending else "Project ready"
        out.print(ui.outcome("ok", f"{heading}: {data['project']}"))
        env = f"Python {data['python_version']} ready" if steps["environment"]["status"] == "READY" else "Environment not installed"
        repo = {"PENDING": "Git initialized", "COMMITTED": "Local Git only", "SKIPPED": "Git not initialized"}[steps["git"]["status"]]
        out.print(ui.hint(ui.G.sep.join((f"{len(data['files'])} files", env, repo))))
        if pending:
            out.print(ui.outcome("warn", "Git", core.redact(steps["git"]["detail"])))
        if data.get("knowledge") and not data["knowledge"]["standards"]:
            out.print(ui.labelled("Team wiki", "No standards apply to this project"))


def invoke(argv: list[str]) -> int:
    """Use this interpreter's ds, not another installation on PATH. No shell expansion."""
    return core.run([sys.executable, "-P", "-m", "ds", *argv]).returncode


async def execute(argv: list[str], *, interactive: bool = False, tty: bool = False) -> int:
    """Keep ordinary results in the workspace. Give terminal programs the real TTY while they run."""
    screen = get_app_or_none()
    if not isinstance(screen, terminal.Screen):
        return invoke(argv)
    if argv[0] == "run" and interactive and not tty and not run.carries_secret(argv):
        out = ui.console(file=screen.transcript, color="NO_COLOR" not in os.environ,
                         force_terminal=True, width=screen.output.get_size().columns)
        async with in_terminal():
            print("Running locally. Press Ctrl+C to stop.", flush=True)
            try:
                return run_output(argv[1:], out)
            except KeyboardInterrupt:
                out.print(ui.outcome("warn", "Run interrupted"))
                return 130
    if interactive:
        async with in_terminal():
            code = invoke(argv)
            input("Press Enter to return to the menu ")
        status = f"failed (exit {code})" if code else "finished"
        screen.transcript.write(f"  {argv[0]} {status}. Output was shown in the terminal.\n")
        return code
    env = None
    if argv[0] in ("check", "find", "record", "create") and "NO_COLOR" not in os.environ:
        env = dict(os.environ, FORCE_COLOR="1", COLUMNS=str(screen.output.get_size().columns))
    result = core.run([sys.executable, "-P", "-m", "ds", *argv], capture=True, env=env)
    screen.transcript.write(result.stdout + result.stderr)
    return result.returncode


def display(argv: list[str]) -> str:
    """Show a copyable slash command without echoing known secret arguments."""
    if run.carries_secret(argv):
        return "/" + argv[0] + " [arguments hidden]"
    return core.redact("/" + shlex.join(argv))


def project_preview(args: list[str], out: Console) -> list[str] | None:
    """Summarize the same no-write plan as the CLI and keep its full file list available on demand."""
    result = core.run([sys.executable, "-P", "-m", "ds", "--json", "create", "--dry-run", *args], capture=True)
    response = json.loads(result.stdout)
    if result.returncode or not response["ok"]:
        out.print(ui.outcome("err", response["error"]["message"]))
        return None
    data = response["data"]
    out.print(Text("  Project preview", style="bold"))
    dest = Path(data["directory"])
    home = Path.home()
    location = Path("~") / dest.relative_to(home) if dest.is_relative_to(home) else dest
    out.print(ui.labelled("Location", core.redact(str(location))))
    out.print(
        ui.labelled(
            "Template",
            ui.G.sep.join((data["template"], f"Python {data['python_version']}", f"{len(data['files'])} files")),
        )
    )
    if receipt := data.get("knowledge"):
        revision = receipt["knowledge_revision"]
        rules = len(receipt["standards"])
        detail = f"{rules} applicable standard{'s' if rules != 1 else ''}" if rules else "No standards apply to this project"
        out.print(ui.labelled("Team wiki", detail))
        knowledge.show([row for row in data["guidance"] if row[0] != "standards"], out)
        args.append("--knowledge-revision=" + revision)
    steps = ["write files"]
    if data["install"]:
        steps.append("set up environment")
    if data["git"]:
        steps.append("initialize Git")
    out.print(ui.labelled("Setup", ui.G.sep.join(steps)))
    out.print()
    return data["files"]


def recording_only(args: list[str]) -> bool:
    """Recognize a save-only request without mistaking literal child arguments for flags."""
    flags = args[:args.index("--")] if "--" in args else args
    return "--no-run" in flags and "--add" in flags


async def confirm(name: str, args: list[str], editable: bool, files: list[str] | None = None) -> str | None:
    """Require an explicit choice for writes, command execution and log retrieval."""
    remote = name.startswith(("deploy ", "promote ")) and not os.getenv("DS_FAKE")
    if name == "create":
        action, detail = "Create project", "Set up and open in this session"
    elif name == "record":
        action, detail = "Save local note", "No commit or wiki publication"
    elif name == "run":
        if recording_only(args):
            action, detail = "Save command", "Add to the runbook without running"
        else:
            label = next((label for label, cmd in starter_actions().items() if args == ["--", *cmd]), "")
            title = label or "Run command"
            command = display(["run", *args]).removeprefix("/run -- ")
            items = [("yes", "Run locally", "Show the result here"), ("back", "Cancel", "Do not run")]
            if run.carries_secret(args):
                items = [("back", "Cancel", "Do not run"), ("tty", "Run in terminal", "Output will not be saved here")]
            elif not label:
                items.reverse()
                items.append(("tty", "Interactive terminal", "For programs that need keyboard input"))
            return await terminal.pick(title + "?", items, command)
    elif name == "deploy logs":
        action, detail = "Read logs", "Fetch logs and save a local copy"
    elif remote:
        action, detail = "Apply to Snowflake", "Run the live deployment plan"
    elif name.startswith("dev new "):
        action, detail = "Generate files", "Update this checkout and its map"
    else:
        action, detail = "Apply changes", "Run the command without --dry-run"
    items = [("back", "Cancel", "Return without running"), ("yes", action, detail)]
    if editable:
        items.append(("edit", "Edit settings", "Keep your current choices"))
    if files is not None:
        items.append(("files", "View files", f"See all {len(files)} paths before creating"))
    return await terminal.pick(
        action + "?", items, "No changes made yet" if files is not None else display([*name.split(), *args])
    )


async def dispatch(line: str, entries: dict[str, Node], out: Console) -> str:
    """Handle a slash command and return the next draft, preserving the menu on cancellation."""
    if not line.startswith("/"):
        raise core.UsageError("type / to browse commands, or ? for shortcuts")
    words = shlex.split(line[1:])
    if words == ["edit"]:
        root = projects.current()
        if root is None:
            raise core.UsageError("Choose a project with /open first.")
        editor = project_editor(root)
        if not editor:
            raise core.UsageError(f"Open {root} in your editor. Neither Cortex Code nor VS Code was found.")
        label, launcher = editor
        core.checked([launcher, "--new-window", str(root)], f"Open {label}", cwd=root)
        # The handoff completes this session. Do not restart the sample/check/editor cycle.
        if isinstance(screen := get_app_or_none(), terminal.Screen):
            screen.suggestion = None
            screen.handoff = (label, root)
        else:
            report_handoff(out, label, root)
        return ""
    if words == ["help"]:
        for key, detail in terminal.SHORTCUTS:
            out.print(ui.labelled(key, detail))
        out.print(ui.hint("Try /help deploy job to see all options"))
        return ""
    if words[:1] == ["help"] and " ".join(words[1:]) in entries:
        await execute([*words[1:], "--help"])
        return ""
    name = next(
        (
            " ".join(words[:n])
            for n in range(1, len(words) + 1)
            if isinstance(entries.get(" ".join(words[:n])), TyperCommand)
        ),
        None,
    )
    if not name:
        raise core.UsageError("unknown or incomplete command; type / to browse")
    node = entries[name]
    head = name.split()
    args = words[len(head) :]
    preview = any("--dry-run" in p.opts for p in node.params)
    parent = terminal.back("/" + name)
    guided = not args and (preview or any(p.required for p in node.params) or name == "deploy logs")
    values: dict[str, str] = {}
    if name in ("projects", "open", "recent") and not any(arg.startswith("-") for arg in args):
        return await project_menu(name, args, out)
    if name == "run" and not args:
        args = await run_menu()
        if not args:
            return parent
    screen = get_app_or_none()
    transcript = screen.transcript if isinstance(screen, terminal.Screen) else None
    start = transcript.tell() if transcript else 0
    while True:
        if guided:
            args = await settings(name, node, values)
            if args is None:
                return parent
        files = None
        if preview:
            preview_only = any(flag in args for flag in ("--dry-run", "--help", "-h"))
            if name == "create" and not preview_only and (guided or os.getenv("DS_TK")):
                files = project_preview(args, out)
                code = int(files is None)
            else:
                code = await execute([*head, "--dry-run", *args])
            if preview_only:
                return ""
            if code:
                if (
                    guided
                    and await terminal.pick(
                        "Preview failed",
                        [("edit", "Edit settings", "Keep your inputs"), ("back", "Cancel", "Return to commands")],
                    )
                    == "edit"
                ):
                    continue
                return ""
        elif name != "deploy logs" and (
            name != "run" or (args[:1] == ["list"] and len(args) <= 2 and "--" not in args)
        ):
            code = await execute([*head, *args], interactive=name == "dev validate" and "--quick" not in args)
            if name == "check" and not args and not code and isinstance(screen, terminal.Screen):
                screen.suggestion = editor_step()
                if not screen.suggestion and (root := projects.current()):
                    out.print(ui.hint(f"Open {core.redact(str(root))} in your editor to start working."))
            return ""
        decision = await confirm(name, args, guided, files)
        while decision == "files" and files is not None:
            for file in files:
                out.print(ui.hint(file))
            decision = await confirm(name, args, guided, files)
        if guided and decision in ("edit", None):
            continue
        if decision not in ("yes", "tty"):
            if name == "run":
                out.print(ui.hint("Cancelled. Nothing ran."))
            return parent if guided else ""
        if name == "create":
            if transcript and start <= transcript.tell():
                transcript.seek(start)
                transcript.truncate()
            if not isinstance(screen, terminal.Screen):
                create_and_open(args, out)
            else:
                # Never leave a stale Cancel / "No changes made" panel during uv sync.
                async with in_terminal():
                    print("Creating your project. " + (
                        "The first setup may need to download packages." if "--no-install" not in args
                        else "Setting up local files."
                    ), flush=True)
                    try:
                        create_and_open(args, out)
                    except KeyboardInterrupt:
                        screen.suggestion = None
                        out.print(ui.outcome("warn", "Setup interrupted", "Check the destination before retrying."))
        elif name == "run":
            if recording_only(args):
                await execute(["run", *args])
                return ""
            code = await execute(["run", *args], interactive=True, tty=decision == "tty")
            if isinstance(screen, terminal.Screen):
                screen.suggestion = next_step(display(["run", *args])) if code == 0 else ("View local commands", "/run")
        else:
            await execute([*head, *args], interactive=head[0] in ("deploy", "promote"))
        return ""


async def session(app: typer.Typer, initial: str) -> None:
    """Keep relative config and simulation paths anchored to launch, and restore the caller's directory on exit."""
    origin = Path.cwd()
    saved = {key: os.environ.get(key) for key in ("DS_DEFAULTS", "DS_FAKE", "PWD", "DS_SESSION_PROJECT")}
    try:
        for key in ("DS_DEFAULTS", "DS_FAKE"):
            if saved[key]:
                os.environ[key] = str(core.expand(saved[key]).absolute())
        await command_loop(app, initial)
    finally:
        os.chdir(origin)
        for key, value in saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


async def command_loop(app: typer.Typer, initial: str) -> None:
    """Stay at the prompt across commands, cancellations and errors. Keep command history in memory only."""
    entries = catalog(app)
    paths = menu(entries)
    history: list[str] = []
    screen = get_app_or_none()
    active = isinstance(screen, terminal.Screen)
    tag = screen.tag if active else "ds"
    if active:
        try:
            project = projects.resolve(None)
            screen.project = core.redact(project["name"])
            if project["root"] == str(Path.cwd()):
                os.environ["DS_SESSION_PROJECT"] = project["root"]
        except core.DsError:
            screen.project = ""
    if active and screen.project:
        screen.suggestion = next_step()
    if active and tag == "ck" and not initial:
        initial = "/"
    out = ui.console(
        color="NO_COLOR" not in os.environ,
        file=screen.transcript if active else None,
        force_terminal=active,
        width=screen.output.get_size().columns if active else None,
    )
    while True:
        try:
            line = await terminal.prompt(tag, paths, history, initial)
            initial = ""
            if line in ("/exit", "/quit"):
                return
            words = shlex.split(line)
            sensitive = run.carries_secret(words)
            if not sensitive and (not history or history[-1] != line):
                history.append(line)
            if words and words[0] not in ("/create", "/run"):
                out.print(ui.hint(core.redact(line) if not sensitive else words[0] + " [arguments hidden]"))
            if active and words and words[0] not in ("/run", "/create", "/open", "/projects", "/recent"):
                screen.suggestion = None
            initial = await dispatch(line, entries, out)
            if active and screen.handoff:
                return
        except (KeyboardInterrupt, EOFError):
            return
        except (core.DsError, ValueError, OSError) as exc:
            out.print(ui.outcome("err", core.redact(str(exc))))
        out.print()


def report_handoff(out: Console, label: str, root: Path) -> None:
    """Leave the project location on the normal terminal after restoring the alternate screen."""
    home = Path.home()
    folder = f"~/{root.relative_to(home)}" if root.is_relative_to(home) else str(root)
    out.print(ui.labelled(label, f"Requested a new window for {core.redact(folder)}"))
    out.print(ui.hint("Continue in the editor. If no window appears, open the folder above."))


def start(app: typer.Typer, initial: str = "") -> None:
    """Open the slash prompt in an interactive terminal."""
    try:
        work = session(app, initial)
        if sys.stdin.isatty() and sys.stdout.isatty():
            screen = terminal.Screen(core.program())
            asyncio.run(screen.interact(work))
            if screen.handoff:
                report_handoff(ui.console(color="NO_COLOR" not in os.environ), *screen.handoff)
        else:
            asyncio.run(work)
    except KeyboardInterrupt:
        return
