"""`ds deploy task`: run the project's job on a schedule, or when streams have new rows.

Delivery is at-least-once: a stream task starts its work first and consumes the stream rows after,
so a failure in between repeats the run instead of losing it. Keep the workload idempotent.
A dry run prints the statements; a real deploy also saves them to .ds/deploy_<task>.sql.
Deploying a task never runs the workload.
"""

from __future__ import annotations

import re
from typing import Annotated

import typer

from ds import adapters, artifacts, core, engine, options

SDK_SQL = "<the SQL that MLJobDefinition.to_sql() returns in the project environment at deploy time>"
LOG_COLUMNS = "TASK_NAME, STREAM_NAME, ROW_COUNT, CONSUMED_AT"
MINIMUM_SDK = (1, 48, 0)  # the first snowflake-ml-python with ML Job definitions
_SCHEDULE = re.compile(r"(USING CRON [\d*/,\-A-Za-z? ]+ [A-Za-z_/]+|\d+ (SECONDS?|MINUTES?|HOURS?))", re.IGNORECASE)


# --------------------------------------------------------------------------- the trigger


def names(value: object) -> list[str]:
    """A YAML list or a comma-separated string, as a list of non-empty names."""
    items = value if isinstance(value, list) else str(value or "").split(",")
    return [str(item).strip() for item in items if str(item).strip()]


def trigger_for(deploy: engine.Deploy, task: str, schedule: str | None, streams: str | None, log_table: str | None) -> dict:
    """The one trigger of this task: from the options, else from the task's entry under `tasks` in ds.yaml."""
    if schedule or streams:
        chosen, source = {"schedule": schedule, "streams": streams}, "the options"
    else:
        entry = deploy.project.tasks.get(task) or deploy.project.tasks.get(task.lower())
        if not isinstance(entry, dict):
            raise core.UsageError(f"no trigger: pass --schedule or --streams, or add {task} to `tasks` in ds.yaml")
        unknown = sorted(set(entry) - {"schedule", "streams", "log_table"})
        if unknown:
            raise core.UsageError(f"ds.yaml tasks.{task}: unknown key {unknown[0]} (known: schedule, streams, log_table)")
        chosen, source, log_table = entry, f"ds.yaml tasks.{task}", log_table or entry.get("log_table")
    trigger = {"schedule": str(chosen.get("schedule") or "").strip(), "streams": names(chosen.get("streams"))}
    if bool(trigger["schedule"]) == bool(trigger["streams"]):
        raise core.UsageError(f"{source} must give either a schedule or streams, not both and not neither")
    if trigger["schedule"] and not _SCHEDULE.fullmatch(trigger["schedule"]):
        raise core.UsageError(f"invalid schedule {trigger['schedule']!r}: use `USING CRON <expression> <timezone>` or `<n> MINUTES`")
    if trigger["streams"] and not log_table:
        raise core.UsageError(f"a stream task needs --log-table: a table with the columns {LOG_COLUMNS}, where each run records "
                              "the rows it consumed")
    database, schema = deploy.target.database, deploy.target.schema
    trigger["streams"] = [core.fqn(s, database, schema, "stream") for s in trigger["streams"]]
    trigger["log_table"] = core.fqn(str(log_table), database, schema, "log table") if log_table else ""
    return trigger


# --------------------------------------------------------------------------- the statements


def create_task(name: str, warehouse: str, clause: str, body: str) -> str:
    """One CREATE OR REPLACE TASK statement."""
    return f"CREATE OR REPLACE TASK {name}\n  WAREHOUSE = {warehouse}\n  {clause}\nAS\n{body}"


def stream_task(deploy: engine.Deploy) -> tuple[list[str], list[str]]:
    """One task that runs when every stream has new rows, then records in the log table what it consumed."""
    task, streams = deploy.name, deploy.trigger["streams"]
    bare = task.split(".")[-1]
    ready = " AND ".join(f"SYSTEM$STREAM_HAS_DATA({adapters.q(s)})" for s in streams)  # all of them, not any
    consume = "\n".join(  # reading a stream inside an INSERT is what moves it past the rows that triggered this run
        f"  INSERT INTO {deploy.trigger['log_table']} ({LOG_COLUMNS})\n    SELECT {adapters.q(bare)}, {adapters.q(s)}, COUNT(*), "
        f"CURRENT_TIMESTAMP() FROM {s};" for s in streams)
    body = f"BEGIN\n  {deploy.work};\n{consume}\nEND"
    return ([f"ALTER TASK IF EXISTS {task} SUSPEND", create_task(task, deploy.target.warehouse, f"WHEN {ready}", body),
             f"ALTER TASK {task} RESUME"], [task])


def scheduled_definition(deploy: engine.Deploy) -> tuple[list[str], list[str]]:
    """One task that starts the ML Job definition on a schedule. Every run gets its own name, so nothing needs clearing first."""
    task, schedule = deploy.name, f"SCHEDULE = {adapters.q(deploy.trigger['schedule'])}"
    return ([f"ALTER TASK IF EXISTS {task} SUSPEND", create_task(task, deploy.target.warehouse, schedule, deploy.work),
             f"ALTER TASK {task} RESUME"], [task])


def scheduled_job(deploy: engine.Deploy) -> tuple[list[str], list[str]]:
    """A root task that clears away the previous finished run, and a child task that starts the SPCS job."""
    target, task, job = deploy.target, deploy.name, deploy.job
    root, schedule = f"{task}_CLEANUP", f"SCHEDULE = {adapters.q(deploy.trigger['schedule'])}"
    cleanup = ("DECLARE\n  active INTEGER DEFAULT 0;\n"
               f"  still_active EXCEPTION (-20001, 'the previous {job} run is still active; it was left alone and no new run was started');\n"
               "BEGIN\n"
               f"  SHOW SERVICES LIKE {adapters.q(job)} IN SCHEMA {target.database}.{target.schema};\n"
               "  SELECT COUNT(*) INTO :active FROM TABLE(RESULT_SCAN(LAST_QUERY_ID())) WHERE \"status\" IN ('PENDING', 'RUNNING');\n"
               "  IF (active > 0) THEN\n    RAISE still_active;\n  END IF;\n"
               f"  DROP SERVICE IF EXISTS {target.fqn(job)};\nEND")
    return ([f"ALTER TASK IF EXISTS {root} SUSPEND",  # stop an existing graph before replacing it
             create_task(root, target.warehouse, schedule, cleanup), create_task(task, target.warehouse, f"AFTER {root}", deploy.work),
             f"ALTER TASK {task} RESUME", f"ALTER TASK {root} RESUME"],  # child first, then the root that schedules it
            [root, task])


def statements(deploy: engine.Deploy) -> tuple[list[str], list[str]]:
    """The ordered statements of the task graph, and the names of the tasks they create."""
    if deploy.trigger["streams"]:
        return stream_task(deploy)
    return scheduled_job(deploy) if deploy.spcs else scheduled_definition(deploy)


# --------------------------------------------------------------------------- the functions of the flows


def job_statement(deploy: engine.Deploy) -> None:
    """Settle the statement one run of the task executes: EXECUTE JOB SERVICE for the project's job."""
    target = deploy.target
    deploy.work = adapters.job_sql(target.fqn(deploy.job), deploy.pool, deploy.stage, deploy.staged, list(target.eais),
                                   deploy.wait, target.warehouse)


def definition_placeholder(deploy: engine.Deploy) -> None:
    """Stand in for the statement the SDK returns, until `register_definition` has run."""
    deploy.work = SDK_SQL


def announce(deploy: engine.Deploy) -> None:
    """Print the statements in a dry run, where nothing is saved, and say how a stream task delivers."""
    if deploy.dry_run:
        deploy.preview_sql = statements(deploy)[0]
        core.say(";\n\n".join(deploy.preview_sql) + ";\n", style="dim")
    if deploy.trigger["streams"]:
        core.say("Delivery is at-least-once: work starts before the stream rows are consumed, so keep the workload idempotent.")


def register_definition(deploy: engine.Deploy) -> None:
    """Register an ML Job definition from the project's own environment, and keep the statement that starts it."""
    target, root = deploy.target, deploy.project.root
    version = str(deploy.sdk.call(root, {"action": "sdk_version"})["version"])
    if tuple(int(part) for part in version.split(".")[:3] if part.isdigit()) < MINIMUM_SDK:
        raise core.DsError(f"the project's snowflake-ml-python is {version}; ML Job tasks need 1.48.0 or newer")
    response = deploy.sdk.call(root, {
        "action": "register_definition", "connection": target.connection, "database": target.database,
        "schema": target.schema, "source_dir": deploy.payload, "entrypoint": deploy.launcher, "compute_pool": deploy.pool,
        "stage_name": deploy.stage, "pip_requirements": deploy.requirements,
        "external_access_integrations": list(target.eais), "name": deploy.job, "args": [], "use_async": not deploy.wait})
    deploy.work = str(response.get("sql") or "").strip().rstrip(";")  # the SDK's own SQL, used exactly as returned
    if not deploy.work:
        raise core.DsError("the SDK returned no SQL for the registered definition")
    engine.note(deploy, "definition", "REGISTERED", f"{response.get('definition') or deploy.job} (a definition, not a run)")


def deploy_task(deploy: engine.Deploy) -> None:
    """Suspend, create or replace, then resume the task graph, and save the statements to .ds/deploy_<task>.sql."""
    sql, tasks = statements(deploy)
    existing = {fqn for fqn in tasks if deploy.snow.exists("TASK", fqn)}
    deploy.snow.run_script(sql, tasks)
    core.atomic_write(deploy.project.root / ".ds" / f"deploy_{deploy.name.split('.')[-1].lower()}.sql",
                      f"-- {deploy.name}, as deployed\n\n" + ";\n\n".join(sql) + ";\n")
    deploy.objects += [{"type": "TASK", "name": fqn, "action": "REPLACE" if fqn in existing else "CREATE"} for fqn in tasks]
    deploy.status = "deployed"
    engine.note(deploy, "workload", "NOT_OBSERVED", "the task is deployed; no run of it has been observed")


# --------------------------------------------------------------------------- the command


def task(
    name: Annotated[str | None, typer.Option("--name", help="Task name; default PROJECT_TASK.")] = None,
    job_name: Annotated[str | None, typer.Option("--job-name", help="Job the task runs; default PROJECT_JOB.")] = None,
    schedule: Annotated[str | None, typer.Option("--schedule", help="For example: USING CRON 7 6 * * * UTC.")] = None,
    streams: Annotated[str | None, typer.Option("--streams", help="Comma-separated streams; every one must have new rows.")] = None,
    log_table: Annotated[str | None, typer.Option("--log-table", help="For --streams: table that records the rows each run consumed.")] = None,
    job_type: Annotated[str | None, typer.Option("--job-type", help="spcs or ml-job; default ml-job when deploy.entrypoint is set.")] = None,
    wait: Annotated[bool, typer.Option("--wait", help="Each task run waits for its job to finish.")] = False,
    spec: Annotated[str, typer.Option("--spec", help="Job specification (SPCS).")] = ".ds/spec/job_spec.yaml",
    tag: options.Tag = None, eai: options.Eai = None, schema: options.Schema = None, dry_run: options.DryRun = False,
    connection: options.Connection = None, keychain: options.Keychain = None,
) -> dict:
    """Create a task that runs the project's job on a schedule, or when streams have new rows."""
    deploy = engine.start("deploy task", schema, tag, eai, dry_run, connection=connection, keychain=keychain)
    kind = job_type or ("ml-job" if deploy.project.text("entrypoint") else "spcs")
    if kind not in ("spcs", "ml-job"):
        raise core.UsageError(f"invalid --job-type {kind!r}: spcs or ml-job")
    bare = engine.object_name(deploy, "TASK", name)
    deploy.name = deploy.target.fqn(bare)
    deploy.job = engine.object_name(deploy, "JOB", job_name)
    deploy.pool = engine.need(deploy.target.compute_pool, "compute pool")
    engine.need(deploy.target.warehouse, "warehouse")
    deploy.trigger = trigger_for(deploy, bare, schedule, streams, log_table)
    deploy.wait = wait or bool(deploy.trigger["streams"])  # a stream task must see a failed run before it consumes the rows
    deploy.spec, deploy.spcs = spec, kind == "spcs"
    when = "when streams have new rows" if deploy.trigger["streams"] else f"on the schedule {deploy.trigger['schedule']}"
    engine.fact(deploy, "Task", f"{deploy.name}  (runs {'SPCS job' if deploy.spcs else 'ML Job'} {deploy.job} {when})")
    return engine.go(deploy, TASK_SPCS if deploy.spcs else TASK_ML_JOB)


# --------------------------------------------------------------------------- the flows

TASK_SPCS = engine.Flow(  # the task runs the SPCS job from the image that is already pushed
    prepare=[artifacts.image_name, artifacts.spec_settings, job_statement, announce],
    check=[],
    local=[],
    remote=[artifacts.upload_spec, deploy_task],
)
TASK_ML_JOB = engine.Flow(  # the task runs an ML Job definition registered from the project's environment
    prepare=[artifacts.wheel_settings, definition_placeholder, announce],
    check=[],
    local=[artifacts.build_wheel],
    remote=[register_definition, deploy_task],
)
