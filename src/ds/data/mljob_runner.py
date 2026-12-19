"""Runs inside the *project's* environment, never the ds CLI's.

One request file in, exactly one marked JSON line out:  DS_MLJOB_RESPONSE:<nonce>:<json>
The nonce comes from the caller, so ordinary log output cannot be mistaken for the response.
"""

import inspect
import json
import os
import sys


def _accepted(function, candidates: dict) -> dict:
    """Keep the keyword arguments this SDK version accepts."""
    parameters = inspect.signature(function).parameters
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in parameters.values()):
        return candidates
    return {key: value for key, value in candidates.items() if key in parameters}


def main() -> int:
    with open(sys.argv[1], encoding="utf-8") as handle:
        request = json.load(handle)
    mark = f"DS_MLJOB_RESPONSE:{request['nonce']}:"

    def respond(payload: dict, code: int = 0) -> int:
        print(mark + json.dumps(payload), flush=True)
        return code

    use_keychain = sys.argv[2:] == ["--keychain"]
    token = os.environ.pop("DS_SNOWFLAKE_KEYCHAIN_TOKEN", None) if use_keychain else None
    if use_keychain and not token:
        return respond({"error": "keychain_token_missing", "detail": "Great GUI did not supply the PAT"}, 2)
    try:
        from snowflake.ml import jobs
        from snowflake.ml import version as ml_version
        from snowflake.snowpark import Session
    except ImportError as exc:
        return respond({"error": "sdk_missing",
                        "detail": f"snowflake-ml-python is not importable in the project environment ({exc}); run `uv sync`"}, 3)
    sdk = str(getattr(ml_version, "VERSION", "0"))
    action = request["action"]
    if action == "sdk_version":
        return respond({"version": sdk})
    try:
        connection = {"connection_name": request["connection"]}
        if token is not None:
            connection.update(authenticator="PROGRAMMATIC_ACCESS_TOKEN", token=token,
                              token_file_path=None, client_store_temporary_credential=False)
        session = Session.builder.configs(connection).create()
        session.use_database(request["database"])
        session.use_schema(request["schema"])
        common = {
            "entrypoint": request["entrypoint"], "compute_pool": request["compute_pool"],
            "stage_name": request["stage_name"], "pip_requirements": request["pip_requirements"],
            "external_access_integrations": request["external_access_integrations"], "session": session,
        }
        if action == "submit":
            function = jobs.submit_directory
            named = next((k for k in ("job_name", "name") if k in _accepted(function, {"job_name": 1, "name": 1})), None)
            kwargs = _accepted(function, {**common, "args": request["args"]})
            if named:
                kwargs[named] = request["name"]
            job = function(request["source_dir"], **kwargs)
            return respond({"id": str(job.id), "status": str(job.status), "name_applied": bool(named), "sdk_version": sdk})
        if action == "register_definition":
            if tuple(int(p) for p in sdk.split(".")[:3] if p.isdigit()) < (1, 48, 0):
                return respond({"error": "sdk_too_old", "detail": f"snowflake-ml-python {sdk} < 1.48.0"}, 4)
            function = jobs.MLJobDefinition.register
            kwargs = _accepted(function, {**common, "args": request["args"], "name": request["name"]})
            definition = function(request["source_dir"], **kwargs)
            return respond({"definition": str(getattr(definition, "name", request["name"])),
                            "sql": str(definition.to_sql(use_async=request["use_async"])), "sdk_version": sdk})
        return respond({"error": "unknown_action", "detail": action}, 2)
    except Exception as exc:  # the SDK's own failures are reported, never swallowed
        return respond({"error": "sdk_error", "detail": f"{type(exc).__name__}: {exc}"}, 5)


if __name__ == "__main__":
    sys.exit(main())
