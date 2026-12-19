"""FAKE snowflake.ml.jobs: records what it was asked to submit and returns a suffixed job id."""

import hashlib
import os
import shutil
import sys
from pathlib import Path

from snowflake._fixture import STATE, config, event, put_object


class MLJob:
    def __init__(self, job_id: str, status: str):
        self.id, self.status = job_id, status


def _manifest(directory: str) -> list[dict]:
    root = Path(directory)
    return [{"path": p.relative_to(root).as_posix(), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
            for p in sorted(root.rglob("*")) if p.is_file()]


def submit_directory(dir_path, *, entrypoint, compute_pool, stage_name, args=None, pip_requirements=None,
                     external_access_integrations=None, session=None, job_name=None):
    cfg = config()
    if "ml_no_response" in cfg["fail"]:  # log noise and a clean exit, but no response for the caller
        print("job submitted OK")
        sys.stdout.flush()
        os._exit(0)
    if "submit" in cfg["fail"]:
        raise RuntimeError("submission rejected (fake: submit)")
    job_id = f"{session.database}.{session.schema}.{job_name}_{cfg['ml_suffix']}"
    event("job.submit", type="ML_JOB", requested=job_name, object=job_id, entrypoint=entrypoint, pool=compute_pool,
          stage=stage_name, args=list(args or []), pip_requirements=list(pip_requirements or []),
          eais=list(external_access_integrations or []), connection=session.connection,
          python=sys.version.split()[0], executable=sys.executable, files=[f["path"] for f in _manifest(dir_path)])
    put_object(job_id, "ML_JOB", "PENDING")
    shutil.copytree(dir_path, STATE / "sent" / "mljob" / job_id, dirs_exist_ok=True)  # a copy to inspect
    return MLJob(job_id, "PENDING")


class MLJobDefinition:
    def __init__(self, name: str):
        self.name = name

    @classmethod
    def register(cls, dir_path, *, entrypoint, compute_pool, stage_name, name=None, args=None, pip_requirements=None,
                 external_access_integrations=None, session=None):
        if "submit" in config()["fail"]:
            raise RuntimeError("definition registration rejected (fake: submit)")
        event("definition.register", name=name, entrypoint=entrypoint, pool=compute_pool, stage=stage_name,
              database=session.database, schema=session.schema, files=[f["path"] for f in _manifest(dir_path)])
        return cls(name)

    def to_sql(self, use_async: bool = True) -> str:
        return f"CALL FIXTURE_SDK_RUN_DEFINITION('{self.name}', {str(bool(use_async)).upper()})"
