"""`ds deploy job`, `ds deploy ml-job` and `ds deploy service`: three ways to run the project in Snowflake.

Each command fills in what was asked for and runs one of the flows at the end of this file.
A flow is the whole story of one kind of deploy: read it top to bottom to see what happens, in order.
"""

from __future__ import annotations

from typing import Annotated

import typer

from ds import artifacts, core, engine, options

# --------------------------------------------------------------------------- deploy job


def job_is_free(deploy: engine.Deploy) -> None:
    """Refuse to replace a job that is still running, unless --replace was given."""
    deploy.previous = deploy.snow.status(deploy.name)
    if deploy.previous is not None and deploy.previous not in engine.ENDED and not deploy.replace:
        raise core.DsError(f"{deploy.name} is still {deploy.previous}; pass --replace to stop it and start a new run")


def submit_job(deploy: engine.Deploy) -> None:
    """Submit the SPCS job with EXECUTE JOB SERVICE, replacing a previous job of that name."""
    target, existed = deploy.target, deploy.previous is not None
    state = deploy.snow.submit_job(deploy.name, deploy.pool, deploy.stage, deploy.staged, list(target.eais), deploy.wait, existed,
                                   target.warehouse)
    deploy.objects.append({"type": "JOB_SERVICE", "name": deploy.name, "action": "REPLACE" if existed else "CREATE"})
    engine.observed(deploy, deploy.name, state if deploy.wait else None)


def job(
    tag: options.Tag = None,
    name: Annotated[str | None, typer.Option("--name", help="Job name; default PROJECT_JOB.")] = None,
    spec: Annotated[str, typer.Option("--spec", help="Job specification, relative to the project.")] = ".ds/spec/job_spec.yaml",
    skip_build: options.SkipBuild = False,
    wait: Annotated[bool, typer.Option("--wait", help="Wait for the job to finish and report how it ended.")] = False,
    replace: Annotated[bool, typer.Option("--replace", help="Allow replacing a job that is still running.")] = False,
    eai: options.Eai = None, schema: options.Schema = None, dry_run: options.DryRun = False,
    connection: options.Connection = None, keychain: options.Keychain = None,
) -> dict:
    """Build and push the project image, upload the job specification and submit an SPCS job."""
    deploy = engine.start("deploy job", schema, tag, eai, dry_run, connection=connection, keychain=keychain)
    deploy.name = deploy.target.fqn(engine.object_name(deploy, "JOB", name))
    deploy.pool = engine.need(deploy.target.compute_pool, "compute pool")
    deploy.spec, deploy.wait, deploy.replace = spec, wait, replace
    engine.fact(deploy, "Job", deploy.name + ("  (waits for it to finish)" if wait else ""))
    return engine.go(deploy, JOB_PREBUILT if skip_build else JOB)


# --------------------------------------------------------------------------- deploy ml-job


def submit_ml_job(deploy: engine.Deploy) -> None:
    """Submit the ML Job from the project's own environment, and record the job id Snowflake returns."""
    target = deploy.target
    response = deploy.sdk.call(deploy.project.root, {
        "action": "submit", "connection": target.connection, "database": target.database, "schema": target.schema,
        "source_dir": deploy.payload, "entrypoint": deploy.launcher, "compute_pool": deploy.pool, "stage_name": deploy.stage,
        "pip_requirements": deploy.requirements, "external_access_integrations": list(target.eais),
        "name": deploy.job, "args": deploy.args})
    try:
        actual = core.fqn(str(response.get("id") or ""), target.database, target.schema, "job id")
    except core.UsageError:
        raise core.DsError(f"the SDK returned an unusable job id {response.get('id')!r}, so the job's identity is UNKNOWN") from None
    deploy.objects.append({"type": "ML_JOB", "name": actual, "action": "CREATE"})  # the returned id, not the requested name
    engine.observed(deploy, actual, None)


def ml_job(
    entrypoint: Annotated[str | None, typer.Option("--entrypoint", help="Module (pkg.job) or .py file; default deploy.entrypoint.")] = None,
    name: Annotated[str | None, typer.Option("--name", help="Requested job name; Snowflake may add a suffix.")] = None,
    arg: Annotated[list[str] | None, typer.Option("--arg", help="Argument for the entrypoint; repeatable. Use --arg=--mode for dashes.")] = None,
    eai: options.Eai = None, schema: options.Schema = None, dry_run: options.DryRun = False,
    connection: options.Connection = None, keychain: options.Keychain = None,
) -> dict:
    """Build the project wheel and submit a Python ML Job from the project's own environment. No Docker."""
    deploy = engine.start("deploy ml-job", schema, None, eai, dry_run, connection=connection, keychain=keychain)
    deploy.job = engine.object_name(deploy, "JOB", name)
    deploy.pool = engine.need(deploy.target.compute_pool, "compute pool")
    deploy.entrypoint, deploy.args = entrypoint or "", list(arg or [])
    engine.fact(deploy, "ML Job", f"{deploy.target.fqn(deploy.job)} in pool {deploy.pool}  (Snowflake may add a suffix to the name)")
    return engine.go(deploy, ML_JOB)


# --------------------------------------------------------------------------- deploy service


def apply_service(deploy: engine.Deploy) -> None:
    """Create the service, or upgrade the existing one in place. A service is never dropped."""
    target, exists = deploy.target, deploy.snow.status(deploy.name) is not None
    deploy.snow.apply_service(deploy.name, deploy.pool, deploy.stage, deploy.staged, list(target.eais), deploy.low, deploy.high,
                              exists, target.warehouse)
    deploy.objects.append({"type": "SERVICE", "name": deploy.name, "action": "ALTER" if exists else "CREATE"})
    deploy.status = "deployed"
    engine.note(deploy, "readiness", "NOT_OBSERVED", "the service was created or upgraded; check that it is up with `ds deploy logs`")


def service(
    tag: options.Tag = None,
    name: Annotated[str | None, typer.Option("--name", help="Service name; default PROJECT_SERVICE.")] = None,
    spec: Annotated[str, typer.Option("--spec", help="Service specification, relative to the project.")] = ".ds/spec/service_spec.yaml",
    skip_build: options.SkipBuild = False,
    min_instances: Annotated[int, typer.Option("--min-instances", min=1, help="Fewest instances.")] = 1,
    max_instances: Annotated[int, typer.Option("--max-instances", min=1, help="Most instances.")] = 1,
    eai: options.Eai = None, schema: options.Schema = None, dry_run: options.DryRun = False,
    connection: options.Connection = None, keychain: options.Keychain = None,
) -> dict:
    """Build and push the project image and create a long-lived SPCS service, or upgrade the existing one in place."""
    if min_instances > max_instances:
        raise core.UsageError("--min-instances cannot be larger than --max-instances")
    deploy = engine.start("deploy service", schema, tag, eai, dry_run, connection=connection, keychain=keychain)
    deploy.name = deploy.target.fqn(engine.object_name(deploy, "SERVICE", name))
    deploy.pool = engine.need(deploy.target.compute_pool, "compute pool")
    deploy.spec, deploy.low, deploy.high = spec, min_instances, max_instances
    engine.fact(deploy, "Service", f"{deploy.name}  ({min_instances}-{max_instances} instances)")
    return engine.go(deploy, SERVICE_PREBUILT if skip_build else SERVICE)


# --------------------------------------------------------------------------- the flows

JOB = engine.Flow(
    prepare=[artifacts.image_name, artifacts.image_settings, artifacts.spec_settings],
    check=[job_is_free],
    local=[artifacts.build_image, artifacts.verify_image],
    remote=[artifacts.registry_login, artifacts.push_image, artifacts.upload_spec, submit_job],
)
JOB_PREBUILT = engine.Flow(  # --skip-build: the image is already in the repository
    prepare=[artifacts.image_name, artifacts.spec_settings],
    check=[job_is_free],
    local=[],
    remote=[artifacts.upload_spec, submit_job],
)
ML_JOB = engine.Flow(
    prepare=[artifacts.wheel_settings],
    check=[],
    local=[artifacts.build_wheel],
    remote=[submit_ml_job],
)
SERVICE = engine.Flow(
    prepare=[artifacts.image_name, artifacts.image_settings, artifacts.spec_settings],
    check=[],
    local=[artifacts.build_image, artifacts.verify_image],
    remote=[artifacts.registry_login, artifacts.push_image, artifacts.upload_spec, apply_service],
)
SERVICE_PREBUILT = engine.Flow(  # --skip-build: the image is already in the repository
    prepare=[artifacts.image_name, artifacts.spec_settings],
    check=[],
    local=[],
    remote=[artifacts.upload_spec, apply_service],
)
