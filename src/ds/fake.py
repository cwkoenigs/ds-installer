"""Fake Docker, Snowflake and ML SDK, used only when DS_FAKE=<directory> is set.

They let you try ds, and let the tests run, without an account. Every call is appended to
<directory>/events.jsonl, state lives in <directory>/snowflake.json, and a copy of everything
that would have left the machine is kept under <directory>/sent/ for inspection.

<directory>/config.json steers them:
  final_state   state a job ends in (default DONE; use FAILED to simulate a failing workload)
  missing       stage and repository names that should not exist (default: everything exists)
  ml_suffix     suffix the fake ML SDK adds to a job name (default X7Q9)
  ml_sdk_version, containers, models, verify_fail
  fail          list of things to break: build, push, upload, submit, model_copy, ml_sdk_missing, ml_no_response
"""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

from ds import adapters, config, core

FAKE_SDK = config.PACKAGED / "fake_sdk"
DEFAULTS = {"final_state": "DONE", "missing": [], "ml_suffix": "X7Q9", "ml_sdk_version": "1.48.0", "containers": None,
            "models": {}, "verify_fail": [], "fail": []}


def directory() -> Path | None:
    """The directory DS_FAKE names, or None when the real tools are in use."""
    value = os.environ.get("DS_FAKE", "")
    if value and not Path(value).is_dir():
        raise core.UsageError(f"DS_FAKE is not a directory: {value}")
    return Path(value) if value else None


def settings(directory: Path) -> dict:
    """The fakes' settings: DEFAULTS with config.json on top."""
    file = directory / "config.json"
    return {**DEFAULTS, **(json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {})}


def fail(directory: Path, name: str, what: str) -> None:
    """Fail here when config.json lists this name under `fail`."""
    if name in settings(directory)["fail"]:
        raise core.DsError(f"{what} failed (fake: {name})")


def event(directory: Path, kind: str, **data: object) -> None:
    """Append one line to events.jsonl: what a real tool would have been asked to do."""
    with open(directory / "events.jsonl", "a", encoding="utf-8") as out:
        out.write(core.redact(json.dumps({"kind": kind, **data}, sort_keys=True, default=str)) + "\n")


def keep(directory: Path, name: str, files: list[tuple[str, Path]]) -> None:
    """Keep a copy of files that would have left the machine, under sent/<name>/."""
    for relative, path in files:
        out = directory / "sent" / name / relative
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, out)


def state(directory: Path) -> dict:
    """What the fake Snowflake holds: objects, models and local images."""
    file = directory / "snowflake.json"
    data = json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}
    return {"objects": {}, "models": {}, "images": [], **data}


def save(directory: Path, data: dict) -> None:
    """Write the fake Snowflake's state back."""
    core.atomic_write(directory / "snowflake.json", json.dumps(data, indent=1, sort_keys=True))


def put(directory: Path, kind: str, fqn: str, status: str) -> None:
    """Create or replace one object in the fake Snowflake."""
    data = state(directory)
    data["objects"][fqn] = {"type": kind, "state": status}
    save(directory, data)


class FakeDocker(adapters.Docker):
    """Docker that builds and pushes nothing, and records what it was asked."""

    def __init__(self, directory: Path) -> None:
        """Remember where the fake keeps its state."""
        self.dir = directory

    def build(self, context: Path, files: list[tuple[str, Path]], tag: str, dockerfile: str, platform: str,
              from_image: str) -> None:
        """Record the build and keep a copy of the files that went into it."""
        fail(self.dir, "build", "image build")
        keep(self.dir, f"image/{tag.replace(':', '_')}", files)
        data = state(self.dir)
        data["images"] = sorted({*data["images"], tag})
        save(self.dir, data)
        event(self.dir, "image.build", tag=tag, dockerfile=dockerfile, platform=platform, from_image=from_image,
              files=[relative for relative, _ in files])

    def run(self, image: str, argv: list[str]) -> int:
        """Record the command; exit 1 when it mentions something listed under `verify_fail`."""
        event(self.dir, "image.run", image=image, argv=argv)
        return 1 if any(bad in " ".join(argv) for bad in settings(self.dir)["verify_fail"]) else 0

    def login(self, connection: str) -> None:
        """Record the registry login."""
        event(self.dir, "image.login", connection=connection)

    def push(self, local: str, remote: str) -> None:
        """Record the push; refuse an image that was never built."""
        fail(self.dir, "push", "image push")
        if local not in state(self.dir)["images"]:
            raise core.DsError(f"local image {local} does not exist (fake); build it first")
        event(self.dir, "image.push", image=remote)


class FakeSnow(adapters.Snow):
    """Snowflake that lives in snowflake.json. It never sends a statement anywhere."""

    poll_seconds = 0

    def __init__(self, directory: Path) -> None:
        """Remember where the fake keeps its state."""
        super().__init__("fake")
        self.dir = directory

    def sql(self, statement: str, what: str) -> list[dict]:
        """Refuse: a fake that fell through to real SQL would be a bug."""
        raise core.DsError(f"{what}: the fake Snowflake has no answer for this statement")

    def exists(self, kind: str, fqn: str) -> bool:
        """Stages and repositories exist unless listed under `missing`; tasks exist once deployed."""
        if kind in ("STAGE", "IMAGE_REPOSITORY"):
            return fqn.split(".")[-1] not in settings(self.dir)["missing"]
        return fqn in state(self.dir)["objects"]

    def status(self, fqn: str) -> str | None:
        """Each look moves a job one step: PENDING, RUNNING, then the configured final state."""
        data = state(self.dir)
        found = data["objects"].get(fqn)
        if found is None:
            return None
        if found["state"] == "PENDING":
            found["state"] = "RUNNING"
        elif found["state"] == "RUNNING" and found["type"] != "SERVICE":
            found["state"] = settings(self.dir)["final_state"]
        save(self.dir, data)
        return found["state"]

    def upload(self, stage: str, prefix: str, files: list[tuple[str, Path]]) -> None:
        """Record the upload and keep a copy of the files."""
        fail(self.dir, "upload", f"upload to @{stage}")
        keep(self.dir, f"stage/{stage}/{prefix}", files)
        event(self.dir, "stage.upload", stage=stage, prefix=prefix, files=[relative for relative, _ in files])

    def submit_job(self, fqn: str, pool: str, stage: str, spec_file: str, eais: list[str], wait: bool, replace: bool,
                   warehouse: str) -> str:
        """Record the submission; the job starts PENDING, or in its final state when waited for."""
        fail(self.dir, "submit", f"submission of {fqn}")
        status = settings(self.dir)["final_state"] if wait else "PENDING"
        put(self.dir, "JOB_SERVICE", fqn, status)
        event(self.dir, "job.submit", object=fqn, pool=pool, stage=stage, spec=spec_file, eais=eais, wait=wait, replace=replace,
              warehouse=warehouse)
        return status

    def apply_service(self, fqn: str, pool: str, stage: str, spec_file: str, eais: list[str], low: int, high: int,
                      exists: bool, warehouse: str) -> None:
        """Record the service as created or upgraded, and running."""
        fail(self.dir, "submit", f"deployment of {fqn}")
        put(self.dir, "SERVICE", fqn, "RUNNING")
        event(self.dir, "service.apply", object=fqn, pool=pool, spec=spec_file, eais=eais, min_instances=low, max_instances=high,
              upgrade=exists)

    def run_script(self, statements: list[str], tasks: list[str]) -> None:
        """Record the statements and mark the tasks as started."""
        fail(self.dir, "submit", "task deployment")
        for fqn in tasks:
            put(self.dir, "TASK", fqn, "STARTED")
        event(self.dir, "sql.script", statements=statements, tasks=tasks)

    def containers(self, fqn: str) -> list[str]:
        """The configured container names, or one that fits the object's type."""
        kind = state(self.dir)["objects"].get(fqn, {}).get("type")
        return settings(self.dir)["containers"] or [{"JOB_SERVICE": "ml-job", "SERVICE": "ml-service"}.get(kind, "main")]

    def logs(self, fqn: str, container: str, limit: int = 1000) -> list[str]:
        """A few log lines that fit the object's state."""
        status = state(self.dir)["objects"][fqn]["state"]
        event(self.dir, "logs.read", object=fqn, container=container)
        lines = [f"starting {fqn.split('.')[-1]}", "heartbeat", "heartbeat"]
        if status in ("DONE", "FAILED"):
            lines.append("status=complete" if status == "DONE" else "status=failed exit=7")
        return [] if status == "PENDING" else lines[-limit:]

    def model(self, fqn: str) -> dict | None:
        """A model from the fake's state, else from the `models` setting."""
        return state(self.dir)["models"].get(fqn) or settings(self.dir)["models"].get(fqn)

    def copy_model(self, source: str, target: str, version: str, mode: str) -> None:
        """Add the version to the target model in the fake's state."""
        fail(self.dir, "model_copy", f"model copy {source} -> {target}")
        data = state(self.dir)
        model = data["models"].setdefault(target, {"versions": [], "default": ""})
        model["versions"] = sorted({*model["versions"], version})
        save(self.dir, data)
        event(self.dir, "model.copy", source=source, target=target, version=version, mode=mode)

    def set_default_version(self, fqn: str, version: str) -> None:
        """Record the default version in the fake's state."""
        data = state(self.dir)
        data["models"].setdefault(fqn, {"versions": [version]})["default"] = version
        save(self.dir, data)
        event(self.dir, "model.default", model=fqn, version=version)


class FakeMlSdk(adapters.MlSdk):
    """The real runner in the project's real environment, with a fake snowflake-ml-python put in front."""

    def __init__(self, directory: Path) -> None:
        """Remember where the fake keeps its state."""
        super().__init__()
        self.dir = directory

    def environment(self) -> dict[str, str]:
        """The usual environment, with the packaged fake SDK first on PYTHONPATH."""
        env = dict(os.environ)
        if "ml_sdk_missing" not in settings(self.dir)["fail"]:  # the fake SDK stands in for snowflake-ml-python
            env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(FAKE_SDK), env.get("PYTHONPATH", "")]))
        return env
