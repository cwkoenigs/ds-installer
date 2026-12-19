"""Check the installation and local setup without authenticating or contacting Snowflake."""

from __future__ import annotations

import sys

from ds import config, core, create, fake

NEEDED = {"uv": "project environments and wheel builds", "git": "local repositories"}
OPTIONAL = {"docker": "deploy job and deploy service", "snow": "every Snowflake step"}


def finding(label: str, ok: bool, detail: str, needed: bool = True) -> dict:
    """One local check, distinguishing an optional missing tool from a broken installation."""
    return {"name": label, "status": "OK" if ok else "BROKEN" if needed else "MISSING", "detail": detail}


def resources() -> dict:
    """Check shipped manifests, their inheritance chains, defaults and the ML Job runner."""
    kinds = create.template_names()
    if not kinds:
        return finding("resources", False, f"no project templates in {create.TEMPLATES}")
    try:
        for kind in kinds:
            create.template_files(kind)
    except core.DsError as exc:
        return finding("resources", False, str(exc))
    missing = [name for name in ("defaults.yaml", "mljob_runner.py") if not (config.PACKAGED / name).is_file()]
    return finding("resources", not missing, f"missing {', '.join(missing)}" if missing else f"templates for {', '.join(kinds)}")


def doctor() -> dict:
    """Check installation, templates, defaults, tools and simulation mode. Never tests a login."""
    checks = [finding("python", sys.version_info >= (3, 12), sys.version.split()[0]), resources()]
    data = {
        "version": core.version(),
        "python": sys.executable,
        "checks": checks,
        "templates": create.template_names(),
        "defaults": None,
        "mode": "live",
        "fake_directory": None,
        "auth": {"source": "named_connection", "verified": False},
        "network_checked": False,
    }
    try:
        defaults = config.load_defaults()
        base = str(core.expand(defaults.create.get("base_path") or "."))
        data["defaults"] = {
            "path": str(defaults.path),
            "source": defaults.source,
            "base_path": base,
            "missing_target_keys": [key for key in ("database", "schema") if not defaults.deploy.get(key)],
        }
        checks.append(finding("defaults", True, f"{defaults.path}  ({defaults.source})"))
    except core.DsError as exc:
        checks.append(finding("defaults", False, str(exc)))
    try:
        directory = fake.directory()
        if directory:
            data.update(mode="fake", fake_directory=str(directory), auth={"source": "not_required", "verified": False})
            checks.append(finding("simulation", True, f"FAKE: {directory}"))
    except core.DsError as exc:
        data.update(mode="invalid", auth={"source": "not_required", "verified": False})
        checks.append(finding("simulation", False, str(exc)))
    for tool, purpose in {**NEEDED, **OPTIONAL}.items():
        path = core.which(tool)
        checks.append(finding(tool, bool(path), f"{path or 'not on PATH'}  ({purpose})", tool in NEEDED))
    core.say(f"ds {data['version']}  ({sys.executable})")
    for check in checks:
        core.outcome(check["name"], check["status"], check["detail"])
        if check["name"] == "defaults" and data["defaults"]:
            core.say(f"               projects are created in {data['defaults']['base_path']}")
    core.say("Installed is not the same as logged in: this checks the machine, not your Snowflake access.")
    broken = [check["name"] for check in checks if check["status"] == "BROKEN"]
    if broken:
        raise core.DsError(f"BROKEN: {', '.join(broken)}; see the checks for details", data=data)
    return data
