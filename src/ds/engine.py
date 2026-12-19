"""How every deploy runs: prepare, show the plan, check, run the steps in order, record the result.

A command fills in a Deploy with what was asked for and hands it to `go` with a Flow. The plan is
always printed first and `--dry-run` stops there. Steps stop at the first failure. Once a remote
step has started, one line saying what was deployed is appended to .ds/deployments.jsonl, also
when the command then fails. A submitted job is never called finished.
"""

from __future__ import annotations

import getpass
import inspect
import json
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path

from ds import adapters, config, core, fake

RECORDS = ".ds/deployments.jsonl"
ENDED = ("DONE", "FAILED", "SUSPENDED")  # states a job or service does not leave by itself


@dataclass
class Deploy:
    """One deployment: where it goes, what was asked for, and what happened. Every function of a flow takes it."""

    # Where it goes and how it gets there.
    command: str                # "deploy job", "promote model", ...
    project: config.Project
    target: config.Target
    docker: adapters.Docker
    snow: adapters.Snow
    sdk: adapters.MlSdk
    dry_run: bool = False

    # What was asked for. The command sets these; the flow's prepare functions settle the rest.
    tag: str = ""               # image tag: --tag, else deploy.tag
    name: str = ""              # the job, service, task or model being deployed, fully qualified
    job: str = ""               # bare job name, for an ML Job and for the job a task runs
    pool: str = ""              # compute pool
    spec: str = ""              # specification file, relative to the project
    entrypoint: str = ""        # ML Job entrypoint: a module such as pkg.job, or a .py file
    args: list[str] = field(default_factory=list)  # arguments for the ML Job entrypoint
    wait: bool = False          # wait for the job to finish
    replace: bool = False       # replace what is in the way: a running job, or an existing model version
    low: int = 1                # service: fewest instances
    high: int = 1               # service: most instances
    trigger: dict = field(default_factory=dict)  # task: {schedule, streams, log_table}
    spcs: bool = False          # task: it runs an SPCS job (otherwise an ML Job definition)
    origin: str = ""            # promote: the model being copied, fully qualified
    version: str = ""           # promote: the version being copied

    # Settled by the prepare functions, before the plan is shown.
    stage: str = ""             # stage for specifications and ML Job payloads
    staged: str = ""            # where the specification lands on the stage
    local_image: str = ""       # <project>:<tag>
    remote_image: str = ""      # <registry>/<database>/<schema>/<repository>/<project>:<tag>
    facts: list[tuple[str, str]] = field(default_factory=list)       # lines of the plan: label, text
    files: list[str] = field(default_factory=list)                   # project files that must exist before anything runs
    must_exist: list[tuple[str, str]] = field(default_factory=list)  # (STAGE | IMAGE_REPOSITORY, name): checked, never created

    # Handed from one function of the flow to a later one.
    previous: str | None = None  # state of the job that already has this name; None when there is none
    mode: str = ""               # promote: create | add_version | replace_version
    payload: str = ""            # ML Job: directory holding the wheel and a copy of src/
    launcher: str = ""           # ML Job: the file the job starts
    requirements: list[str] = field(default_factory=list)  # ML Job: what pip installs in the job
    preview_sql: list[str] = field(default_factory=list)  # task SQL shown before deployment
    work: str = ""               # task: the statement one run of the task executes

    # What happened.
    remote_started: bool = False  # a remote step has started, so there is something to record
    status: str = ""              # submitted | completed | failed | deployed
    objects: list[dict] = field(default_factory=list)                # what was really created or changed: type, name, action
    notes: list[tuple[str, str, str]] = field(default_factory=list)  # result lines: label, state, detail
    temporary: list[Path] = field(default_factory=list)              # directories to remove at the end


Step = Callable[[Deploy], None]


@dataclass(frozen=True)
class Flow:
    """One kind of deploy, as four ordered lists of functions. Each function takes the Deploy and returns nothing."""

    prepare: list[Step]  # settle names and validate what was asked for; contacts nothing; wrong input is a UsageError
    check: list[Step]    # read-only looks at Snowflake, after the plan and before the first step
    local: list[Step]    # steps that only touch this machine
    remote: list[Step]   # steps that reach the registry or Snowflake


# --------------------------------------------------------------------------- what flow functions use


def start(command: str, schema: str | None = None, tag: str | None = None, eais: list[str] | None = None,
          dry_run: bool = False, *, connection: str | None = None, keychain: str | None = None) -> Deploy:
    """Load the defaults file and the project, resolve the target, and pick the real tools or the fakes."""
    defaults = config.load_defaults()
    project = config.load_project(defaults)
    target = config.resolve_target(defaults, project, schema, eais)
    if connection is not None:
        target = replace(target, connection=connection)
    auth = adapters.Keychain(target.connection, keychain) if keychain is not None else None
    directory = fake.directory()
    if directory is None:
        return Deploy(command, project, target, adapters.Docker(auth), adapters.Snow(target.connection, auth), adapters.MlSdk(auth),
                      dry_run=dry_run, tag=tag or "")
    core.say(f"FAKE: Docker and Snowflake are simulated; nothing real is contacted. State: {directory}", style="bold magenta")
    return Deploy(command, project, target, fake.FakeDocker(directory), fake.FakeSnow(directory), fake.FakeMlSdk(directory),
                  dry_run=dry_run, tag=tag or "")


def need(value: str, what: str) -> str:
    """A setting that must not be empty."""
    if not value:
        raise core.UsageError(f"no {what} is configured (`deploy` in the defaults file or in ds.yaml)")
    return value


def object_name(deploy: Deploy, suffix: str, override: str | None) -> str:
    """The bare name of the project's job, service or task: the --name given, else <PROJECT>_<SUFFIX>."""
    return core.ident(override, "name") if override else f"{core.object_base(deploy.project.name)}_{suffix}"


def fact(deploy: Deploy, label: str, text: str) -> None:
    """Add one line to the plan."""
    deploy.facts.append((label, text))


def note(deploy: Deploy, label: str, state: str, detail: str = "") -> None:
    """Add one line to the result."""
    deploy.notes.append((label, state, detail))


def temp(deploy: Deploy, prefix: str) -> Path:
    """A temporary directory that is removed when the deploy ends."""
    path = Path(tempfile.mkdtemp(prefix=prefix))
    deploy.temporary.append(path)
    return path


def observed(deploy: Deploy, fqn: str, state: str | None) -> None:
    """Record what is known about the workload itself. Being submitted is not being finished."""
    if state is None:
        deploy.status = "submitted"
        note(deploy, "workload", "NOT_OBSERVED", "submitted is not finished; follow it with `ds deploy logs`")
    elif state == "FAILED":
        deploy.status = "failed"
        raise core.DsError(f"{fqn} was submitted and then FAILED")
    else:
        deploy.status = "completed" if state == "DONE" else "submitted"
        note(deploy, "workload", state, fqn)


# --------------------------------------------------------------------------- running a flow


def call(step: Step, deploy: Deploy) -> None:
    """Run one function of a flow. This is the only place where ds calls a function it was handed."""
    step(deploy)


def summary(step: Step) -> str:
    """What a step does: the first line of its docstring."""
    return (inspect.getdoc(step) or "").split("\n")[0]


def show_plan(deploy: Deploy, flow: Flow) -> dict:
    """Print where the deploy goes, what it settled on, and its steps in order."""
    target = deploy.target
    core.say(f"Project  {deploy.project.name}")
    core.say(f"Target   {target.database}.{target.schema}  connection {target.connection}  (schema from {target.schema_source})")
    for label, text in deploy.facts:
        core.say(f"{label:<8} {text}")
    steps = []
    for number, step in enumerate([*flow.local, *flow.remote], 1):
        where = "local" if step in flow.local else "remote"
        steps.append({"phase": where, "name": step.__name__, "description": summary(step)})
        core.say(f"  {number}. {where:<6} {step.__name__:<20} {summary(step)}")
    return {
        "command": deploy.command, "project": deploy.project.name, "dry_run": deploy.dry_run,
        "fake": fake.directory() is not None, "target": {
            "database": target.database, "schema": target.schema, "schema_source": target.schema_source,
            "connection": target.connection,
        },
        "plan": {"name": deploy.name or target.fqn(deploy.job), "facts": dict(deploy.facts),
                 "steps": steps, "sql": deploy.preview_sql, "files": deploy.files,
                 "requires": [{"type": kind, "name": name} for kind, name in deploy.must_exist]},
        "status": "planned", "objects": [], "notes": [], "recorded": False,
    }


def run_flow(deploy: Deploy, flow: Flow) -> None:
    """Check that everything needed is there, then run the local steps and the remote steps, announcing each."""
    for relative in deploy.files:
        if not core.project_file(deploy.project.root, relative).is_file():
            raise core.DsError(f"missing file: {relative}")
    for kind, name in deploy.must_exist:
        if not deploy.snow.exists(kind, name):
            raise core.DsError(f"{kind.replace('_', ' ').lower()} {name} does not exist or is not visible; ds does not create it")
    for check in flow.check:
        call(check, deploy)
    steps = [*flow.local, *flow.remote]
    for number, step in enumerate(steps, 1):
        core.say(f"[{number}/{len(steps)}] {step.__name__}: {summary(step)}")
        deploy.remote_started = deploy.remote_started or step in flow.remote
        call(step, deploy)


def show_result(deploy: Deploy, status: str) -> None:
    """Print the notes the steps left, the objects they changed, and the final status."""
    core.say("Result" + ("  (FAKE: not a Snowflake deployment)" if fake.directory() else ""))
    for label, state, detail in deploy.notes:
        core.outcome(label, state, detail)
    for item in deploy.objects:
        core.outcome("object", item["action"], f"{item['type']} {item['name']}")
    core.outcome("status", (status or "nothing deployed").upper(), f"recorded in {RECORDS}" if deploy.remote_started else "")


def go(deploy: Deploy, flow: Flow) -> dict:
    """Run one flow: prepare and show the plan, then (unless --dry-run) check, run the steps and record the result."""
    for prepare in flow.prepare:
        call(prepare, deploy)
    data = show_plan(deploy, flow)
    if deploy.dry_run:
        core.say("Dry run: nothing was built, contacted or deployed.")
        return data
    failure: core.DsError | None = None
    try:
        run_flow(deploy, flow)
    except core.DsError as exc:
        failure = exc
    finally:
        for path in deploy.temporary:
            shutil.rmtree(path, ignore_errors=True)
    status = deploy.status if (failure is None or deploy.status == "failed") else "error"
    if deploy.remote_started:
        record(deploy, status, failure)
    show_result(deploy, status)
    data.update(status=status, objects=deploy.objects, recorded=deploy.remote_started,
                notes=[{"name": label, "status": state, "detail": detail} for label, state, detail in deploy.notes])
    if failure is not None:
        failure.data = data
        raise failure
    return data


# --------------------------------------------------------------------------- the deployment record


def git_output(root: Path, args: list[str]) -> str:
    """The output of one git command in the project, or nothing when git is missing or the command fails."""
    if not core.which("git"):
        return ""
    done = core.run(["git", *args], cwd=root, capture=True)
    return done.stdout.strip() if done.returncode == 0 else ""


def record(deploy: Deploy, status: str, failure: core.DsError | None) -> None:
    """Append one line to .ds/deployments.jsonl: who deployed what, where, from which commit, and how it went."""
    root, target = deploy.project.root, deploy.target
    changed = [line[3:] for line in git_output(root, ["status", "--porcelain"]).splitlines() if not line[3:].startswith(".ds/")]
    line = {
        "time": datetime.now(UTC).isoformat(timespec="seconds"), "command": deploy.command,
        "project": deploy.project.name, "by": getpass.getuser(), "connection": target.connection,
        "database": target.database, "schema": target.schema, "status": status, "objects": deploy.objects,
        "tag": deploy.tag if deploy.remote_image else "", "git_commit": git_output(root, ["rev-parse", "HEAD"]),
        "dirty": bool(changed), "error": core.redact(str(failure)) if failure else "", "fake": fake.directory() is not None,
    }
    path = root / RECORDS
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as out:
        out.write(json.dumps(line) + "\n")


def records(root: Path) -> list[dict]:
    """Every deployment record of the project, oldest first."""
    path = root / RECORDS
    if not path.is_file():
        return []
    found = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            item = json.loads(line)
            if not isinstance(item, dict) or not isinstance(item.get("objects", []), list):
                raise TypeError("expected a deployment record")
            for obj in item.get("objects", []):
                if not isinstance(obj, dict) or not all(isinstance(obj.get(key), str) for key in ("name", "type", "action")):
                    raise TypeError("invalid deployment object")
            found.append(item)
        except (ValueError, TypeError) as exc:
            raise core.DsError(f"{path}:{number} is not a valid JSON deployment record; fix or remove it") from exc
    return found
