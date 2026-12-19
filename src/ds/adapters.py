"""The outside world: Docker, Snowflake through the `snow` CLI, and the project's own ML SDK.

Snowflake access is a named connection; SQL travels on stdin, never in arguments. Each class
here has a twin in fake.py that is used instead when DS_FAKE is set. The live statements follow
public Snowflake documentation.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import uuid
from pathlib import Path

from ds import config, core

RUNNER = config.PACKAGED / "mljob_runner.py"
MARK = "DS_MLJOB_RESPONSE"


def q(value: str) -> str:
    """A single-quoted SQL string literal."""
    return "'" + str(value).replace("\\", "\\\\").replace("'", "''") + "'"


def job_sql(fqn: str, pool: str, stage: str, spec_file: str, eais: list[str], wait: bool, warehouse: str) -> str:
    """The statement that starts one run of an SPCS job."""
    parts = [f"EXECUTE JOB SERVICE IN COMPUTE POOL {pool}", f"FROM @{stage} SPECIFICATION_FILE = {q(spec_file)}",
             f"NAME = {fqn}", f"ASYNC = {'FALSE' if wait else 'TRUE'}"]
    if warehouse:
        parts.append(f"QUERY_WAREHOUSE = {warehouse}")
    if eais:
        parts.append(f"EXTERNAL_ACCESS_INTEGRATIONS = ({', '.join(eais)})")
    return " ".join(parts)


def service_sql(fqn: str, pool: str, stage: str, spec_file: str, eais: list[str], low: int, high: int,
                exists: bool, warehouse: str) -> list[str]:
    """The statements that create a service, or upgrade the existing one in place."""
    settings = [f"MIN_INSTANCES = {int(low)}", f"MAX_INSTANCES = {int(high)}"]
    if warehouse:
        settings.append(f"QUERY_WAREHOUSE = {warehouse}")
    if eais:
        settings.append(f"EXTERNAL_ACCESS_INTEGRATIONS = ({', '.join(eais)})")
    source = f"FROM @{stage} SPECIFICATION_FILE = {q(spec_file)}"
    if exists:
        return [f"ALTER SERVICE {fqn} {source}", f"ALTER SERVICE {fqn} SET {' '.join(settings)}"]
    return [f"CREATE SERVICE {fqn} IN COMPUTE POOL {pool} {source} {' '.join(settings)}"]


class Keychain:
    """Give a named Great GUI PAT only to the Snowflake client that needs it."""

    def __init__(self, connection: str, name: str) -> None:
        """Validate the Keychain item name and the connection name used in Snowflake's environment."""
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name):
            raise core.UsageError("--keychain needs a Great GUI secret name")
        if not re.fullmatch(r"[A-Za-z0-9_]+", connection):
            raise core.UsageError("a Snowflake connection used with --keychain may contain only letters, digits and underscores")
        self.binding = f"SNOWFLAKE_CONNECTIONS_{connection.upper()}_TOKEN"
        self.name = name

    def wrap(self, argv: list[str], binding: str) -> list[str]:
        """Ask Great GUI to inject and redact the credential without handling it in ds."""
        executable = core.which(argv[0])
        if executable is None:
            raise core.DsError(f"{argv[0]} is not installed or not on PATH")
        return ["great-gui", "exec", "--env", f"{binding}=keychain:{self.name}", "--", executable, *argv[1:]]

    def snow(self, argv: list[str]) -> list[str]:
        """Run the named Snowflake CLI connection with PAT authentication selected explicitly."""
        return self.wrap([*argv, "--authenticator", "PROGRAMMATIC_ACCESS_TOKEN"], self.binding)


class Docker:
    """The local Docker CLI, and the registry login the `snow` CLI provides."""

    def __init__(self, keychain: Keychain | None = None) -> None:
        """Keep the credential reference for Snowflake's registry login."""
        self.keychain: Keychain | None = keychain

    def build(self, context: Path, files: list[tuple[str, Path]], tag: str, dockerfile: str, platform: str,
              from_image: str) -> None:
        """Build an image from a prepared context directory."""
        base = ["--build-arg", f"FROM_IMAGE={from_image}"] if from_image else []  # else the Dockerfile's own default
        core.checked(["docker", "build", "-t", tag, "-f", str(context / dockerfile), "--platform", platform, *base, str(context)],
                     "image build")

    def run(self, image: str, argv: list[str]) -> int:
        """Run one command inside an image and return its exit code."""
        return core.run(["docker", "run", "--rm", "--entrypoint", argv[0], image, *argv[1:]], capture=True).returncode

    def login(self, connection: str) -> None:
        """Log Docker in to the image registry of a Snowflake connection."""
        argv = ["snow", "spcs", "image-registry", "login", "--connection", connection]
        core.checked(self.keychain.snow(argv) if self.keychain else argv, "image registry login",
                     input="" if self.keychain else None)

    def push(self, local: str, remote: str) -> None:
        """Tag a local image with its remote name and push it."""
        core.checked(["docker", "tag", local, remote], "image tag")
        core.checked(["docker", "push", remote], "image push")


class Snow:
    """Snowflake, through one named connection of the `snow` CLI."""

    poll_seconds = 3  # between two looks at a running workload

    def __init__(self, connection: str, keychain: Keychain | None = None) -> None:
        """Remember which connection and optional credential every statement goes through."""
        self.connection = connection
        self.keychain: Keychain | None = keychain

    def sql(self, statement: str, what: str) -> list[dict]:
        """Send one statement on stdin and return its rows, with column names in upper case."""
        argv = ["snow", "sql", "--stdin", "--connection", self.connection, "--format", "json"]
        done = core.checked(self.keychain.snow(argv) if self.keychain else argv, what, input=statement)
        try:
            rows = json.loads(done.stdout or "[]")
        except ValueError as exc:
            raise core.DsError(f"{what}: the Snowflake CLI returned something unreadable") from exc
        return [{str(key).upper(): value for key, value in row.items()} for row in rows if isinstance(row, dict)]

    def show(self, kind: str, fqn: str) -> list[dict]:
        """SHOW <kind> LIKE the object's name in its schema: one row when it exists, none when it does not."""
        database, schema, name = fqn.split(".")
        return self.sql(f"SHOW {kind} LIKE {q(name)} IN SCHEMA {database}.{schema}", f"lookup of {fqn}")

    def exists(self, kind: str, fqn: str) -> bool:
        """Whether a STAGE, IMAGE_REPOSITORY or TASK of that name is visible."""
        plural = {"STAGE": "STAGES", "IMAGE_REPOSITORY": "IMAGE REPOSITORIES", "TASK": "TASKS"}
        return bool(self.show(plural[kind], fqn))

    def status(self, fqn: str) -> str | None:
        """The state of a job or service (PENDING, RUNNING, DONE, FAILED, ...), or None when it does not exist."""
        rows = self.show("SERVICES", fqn)
        return str(rows[0].get("STATUS", "UNKNOWN")).upper() if rows else None

    def upload(self, stage: str, prefix: str, files: list[tuple[str, Path]]) -> None:
        """Copy exactly these files to @stage/prefix/."""
        with tempfile.TemporaryDirectory(prefix="ds-upload-") as tmp:  # exactly these files, nothing else
            for relative, path in files:
                out = Path(tmp) / relative
                out.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(path, out)
            argv = ["snow", "stage", "copy", tmp + "/", f"@{stage}/{prefix}", "--recursive", "--overwrite",
                    "--no-auto-compress", "--connection", self.connection]
            core.checked(self.keychain.snow(argv) if self.keychain else argv, f"upload to @{stage}",
                         input="" if self.keychain else None)

    def submit_job(self, fqn: str, pool: str, stage: str, spec_file: str, eais: list[str], wait: bool, replace: bool,
                   warehouse: str) -> str:
        """Start an SPCS job, dropping the previous one of that name first when asked. Returns its state."""
        if replace:
            self.sql(f"DROP SERVICE IF EXISTS {fqn}", "removal of the previous job")
        self.sql(job_sql(fqn, pool, stage, spec_file, eais, wait, warehouse), "job submission")
        return self.status(fqn) or "UNKNOWN"

    def apply_service(self, fqn: str, pool: str, stage: str, spec_file: str, eais: list[str], low: int, high: int,
                      exists: bool, warehouse: str) -> None:
        """Create a service, or upgrade the existing one in place."""
        for statement in service_sql(fqn, pool, stage, spec_file, eais, low, high, exists, warehouse):
            self.sql(statement, "service deployment")

    def run_script(self, statements: list[str], tasks: list[str]) -> None:
        """Send the statements of a task graph, one at a time and in order."""
        for statement in statements:
            self.sql(statement, "task deployment")

    def containers(self, fqn: str) -> list[str]:
        """The container names of a job or service."""
        rows = self.sql(f"SHOW SERVICE CONTAINERS IN SERVICE {fqn}", f"container lookup for {fqn}")
        return sorted({str(row["CONTAINER_NAME"]) for row in rows if row.get("CONTAINER_NAME")})

    def logs(self, fqn: str, container: str, limit: int = 1000) -> list[str]:
        """The latest log lines of one container."""
        rows = self.sql(f"SELECT SYSTEM$GET_SERVICE_LOGS({q(fqn)}, 0, {q(container)}, {int(limit)}) AS LOGS", "log read")
        return str(rows[0]["LOGS"] or "").splitlines() if rows else []

    def model(self, fqn: str) -> dict | None:
        """{versions, default} of a model, or None when it does not exist."""
        if not self.show("MODELS", fqn):
            return None
        rows = self.sql(f"SHOW VERSIONS IN MODEL {fqn}", f"version lookup for {fqn}")
        default = next((str(r["NAME"]) for r in rows if str(r.get("IS_DEFAULT_VERSION", "")).lower() == "true"), "")
        return {"versions": [str(r["NAME"]) for r in rows], "default": default}

    def copy_model(self, source: str, target: str, version: str, mode: str) -> None:
        """Copy one model version: create the model, add the version, or replace the version."""
        origin = f"FROM MODEL {source} VERSION {version}"
        if mode == "replace_version":
            self.sql(f"ALTER MODEL {target} DROP VERSION {version}", "model version replacement")
        create = f"CREATE MODEL {target} WITH VERSION {version} {origin}"
        self.sql(create if mode == "create" else f"ALTER MODEL {target} ADD VERSION {version} {origin}", "model copy")

    def set_default_version(self, fqn: str, version: str) -> None:
        """Make one version the model's default."""
        self.sql(f"ALTER MODEL {fqn} SET DEFAULT_VERSION = {version}", "default version update")


class MlSdk:
    """The project's own snowflake-ml-python, reached by running the packaged runner in the project's environment.

    ds itself never imports the ML SDK. With a lock file the environment is frozen; without one
    the existing environment is used as it is.
    """

    def __init__(self, keychain: Keychain | None = None) -> None:
        """Keep the credential reference for SDK requests that connect to Snowflake."""
        self.keychain: Keychain | None = keychain

    def environment(self) -> dict[str, str]:
        """The environment variables the runner starts with."""
        return dict(os.environ)

    def call(self, root: Path, request: dict) -> dict:
        """Run one request in the project's environment and return its one marked response."""
        nonce = uuid.uuid4().hex
        with tempfile.TemporaryDirectory(prefix="ds-request-") as tmp:
            request_file = Path(tmp) / "request.json"
            request_file.write_text(json.dumps({**request, "nonce": nonce}), encoding="utf-8")
            mode = ["--frozen"] if (root / "uv.lock").is_file() else ["--no-sync"]
            python = ["uv", "run", "--project", str(root), *mode, "python"]
            runner = [str(RUNNER), str(request_file)]
            environment = self.environment()
            auth: Keychain | None = self.keychain if request["action"] != "sdk_version" else None
            if auth:
                # Let uv prepare the project before the PAT is injected into its Python process.
                executable = core.checked([*python, "-c", "import sys; print(sys.executable)"],
                                          "selecting the project interpreter", cwd=root, env=environment).stdout.strip()
                argv = auth.wrap([executable, *runner, "--keychain"], "DS_SNOWFLAKE_KEYCHAIN_TOKEN")
            else:
                argv = [*python, *runner]
            done = core.run(argv, cwd=root, env=environment, capture=True, input="" if auth else None)
        marked = [line for line in done.stdout.splitlines() if line.startswith(f"{MARK}:{nonce}:")]
        tail = " | ".join((done.stderr or done.stdout).strip().splitlines()[-5:])
        if len(marked) != 1:
            raise core.DsError(f"the project environment gave no clear answer (exit {done.returncode}), so the outcome of "
                               f"{request['action']} is UNKNOWN. Check Snowflake for a submitted job before trying again. {tail}")
        response = json.loads(marked[0].split(":", 2)[2])
        if done.returncode != 0 or response.get("error"):
            raise core.DsError(f"{request['action']} failed in the project environment ({response.get('error', 'failed')}): "
                               f"{response.get('detail') or tail}")
        return response
