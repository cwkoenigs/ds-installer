"""What a deploy ships: the project image, the specification file and the wheel.

The image and the ML Job payload are built from an explicit list of project files. Files that
must stay on this machine (see core.excluded) never go in. Each function here is one entry of a
flow: it takes the Deploy, reads what it needs from it and leaves what it produced on it.
"""

from __future__ import annotations

import re
import shutil
import zipfile
from pathlib import Path

from ds import config, core, engine

_TAG = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}")
_MODULE = re.compile(r"[A-Za-z_]\w*(\.[A-Za-z_]\w*)*")


# --------------------------------------------------------------------------- the image


def dockerfile(deploy: engine.Deploy) -> str:
    """The project's Dockerfile: deploy.dockerfile, else .ds/Dockerfile."""
    return deploy.project.text("dockerfile") or ".ds/Dockerfile"


def image_name(deploy: engine.Deploy) -> None:
    """Settle the image tag (--tag, else deploy.tag) and the image's local and remote names."""
    tag = deploy.tag or deploy.project.text("tag")
    if not _TAG.fullmatch(tag):
        raise core.UsageError(f"invalid image tag {tag!r}" if tag else "no image tag: set deploy.tag in ds.yaml or pass --tag")
    deploy.tag = tag
    deploy.local_image = f"{deploy.project.name}:{tag}"
    deploy.remote_image = f"{deploy.target.image_prefix}/{deploy.project.name}:{tag}"
    engine.fact(deploy, "Image", deploy.remote_image)


def image_settings(deploy: engine.Deploy) -> None:
    """Require what building and pushing needs: a Dockerfile, an image repository and a registry host."""
    packages = deploy.project.listing("verify_packages")
    if any(not _MODULE.fullmatch(package) for package in packages):
        raise core.UsageError("deploy.verify_packages must be importable module names")
    engine.need(deploy.target.repository, "image repository")
    if not deploy.dry_run:
        engine.need(deploy.target.registry, "image registry host")
    deploy.files.append(dockerfile(deploy))
    deploy.must_exist.append(("IMAGE_REPOSITORY", deploy.target.fqn(deploy.target.repository)))
    engine.fact(deploy, "Verify", f"import {', '.join(packages)}" if packages else "nothing (deploy.verify_packages is empty)")


def build_image(deploy: engine.Deploy) -> None:
    """Build the project image with Docker, from an explicit list of project files."""
    project = deploy.project
    entries = ["pyproject.toml", "README.md", "uv.lock", "src", dockerfile(deploy), *project.listing("include")]
    context = engine.temp(deploy, "ds-image-")
    copied: list[tuple[str, Path]] = []
    for relative, path in core.collect_files(project.root, entries):
        out = context / relative
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, out)
        copied.append((relative, out))
    deploy.docker.build(context, copied, deploy.local_image, dockerfile(deploy), project.text("platform") or "linux/amd64",
                        project.text("from_image"))


def verify_image(deploy: engine.Deploy) -> None:
    """Import each of deploy.verify_packages inside the image; skipped when that list is empty."""
    packages = deploy.project.listing("verify_packages")
    if not packages:
        engine.note(deploy, "verify", "SKIPPED", "deploy.verify_packages is empty, so nothing was checked")
    for package in packages:
        if deploy.docker.run(deploy.local_image, ["python", "-c", f"import {package}"]) != 0:
            raise core.DsError(f"`import {package}` failed inside {deploy.local_image}")


def registry_login(deploy: engine.Deploy) -> None:
    """Log Docker in to the image registry through the named Snowflake connection."""
    deploy.docker.login(deploy.target.connection)


def push_image(deploy: engine.Deploy) -> None:
    """Push the image to the repository under its remote name."""
    deploy.docker.push(deploy.local_image, deploy.remote_image)


# --------------------------------------------------------------------------- the specification file


def spec_settings(deploy: engine.Deploy) -> None:
    """Require a stage, and settle where on it the specification file lands."""
    deploy.stage = engine.need(deploy.target.stage, "stage")
    deploy.staged = f"{deploy.project.name}/{Path(deploy.spec).name}"
    deploy.files.append(deploy.spec)
    deploy.must_exist.append(("STAGE", deploy.stage))
    engine.fact(deploy, "Spec", f"{deploy.spec} -> @{deploy.stage}/{deploy.staged}")


def upload_spec(deploy: engine.Deploy) -> None:
    """Point the project's container at the pushed image in the specification, and upload it to the stage."""
    project, target = deploy.project, deploy.target
    data = config.load_yaml(core.project_file(project.root, deploy.spec, "specification"), "specification")
    containers = (data.get("spec") or {}).get("containers") if isinstance(data.get("spec"), dict) else None
    if not isinstance(containers, list) or any(not isinstance(c, dict) or not c.get("image") for c in containers):
        raise core.UsageError(f"{deploy.spec}: spec.containers must be a list of containers, each with an image")
    prefix = target.image_prefix if target.registry else "/" + target.image_prefix
    for container in containers:  # only the project's own image is rebound; other containers stay as written
        if str(container["image"]).rsplit("/", 1)[-1].split(":")[0] == project.name:
            container["image"] = f"{prefix}/{project.name}:{deploy.tag}"
    staged = Path(deploy.spec).name
    out = engine.temp(deploy, "ds-spec-") / staged
    out.write_text(config.dump_yaml(data), encoding="utf-8")
    deploy.snow.upload(deploy.stage, project.name, [(staged, out)])


# --------------------------------------------------------------------------- the wheel and the ML Job payload


def wheel_settings(deploy: engine.Deploy) -> None:
    """Settle the ML Job entrypoint (--entrypoint, else deploy.entrypoint) and require a stage for the payload."""
    entry = deploy.entrypoint or deploy.project.text("entrypoint")
    if not entry or not (_MODULE.fullmatch(entry) or entry.endswith(".py")):
        raise core.UsageError("no ML Job entrypoint: set deploy.entrypoint (a module such as pkg.job, or a .py file) "
                              "or pass --entrypoint")
    deploy.entrypoint = entry
    deploy.stage = engine.need(deploy.target.stage, "stage")
    deploy.files.append("pyproject.toml")
    deploy.must_exist.append(("STAGE", deploy.stage))
    engine.fact(deploy, "Starts", f"{entry} (payload staged on @{deploy.stage})")


def pure_wheel(directory: Path) -> Path:
    """The one wheel this build produced: pure Python, and free of files that must stay on the machine."""
    wheels = sorted(directory.glob("*.whl"))
    if len(wheels) != 1:
        raise core.DsError(f"expected exactly one wheel from the build, found {len(wheels)}")
    if not wheels[0].name.endswith("-py3-none-any.whl"):
        raise core.DsError(f"{wheels[0].name} is not a pure-Python wheel; only py3-none-any wheels can be submitted")
    with zipfile.ZipFile(wheels[0]) as archive:
        leaked = [name for name in archive.namelist() if core.excluded(name)]
    if leaked:
        raise core.DsError(f"the wheel contains files that must not leave this machine ({', '.join(leaked[:5])}); "
                           "fix the packaging rules")
    return wheels[0]


def launcher(entry: str, payload: Path) -> str:
    """The file the ML Job starts: the .py entrypoint itself, or a tiny launcher written for a module."""
    if entry.endswith(".py"):
        if not (payload / entry).is_file():
            raise core.DsError(f"entrypoint {entry} is not in the payload (paths are relative to src/)")
        return entry
    # a module is started through a launcher so that its package imports work
    (payload / "ds_entrypoint.py").write_text(f'import runpy\n\nrunpy.run_module("{entry}", run_name="__main__", alter_sys=True)\n')
    return "ds_entrypoint.py"


def build_wheel(deploy: engine.Deploy) -> None:
    """Build the project wheel with uv in a temporary directory, and put it in a payload beside a copy of src/."""
    project = deploy.project
    out = engine.temp(deploy, "ds-wheel-")  # never the project's own dist/: nothing of the user's is touched
    core.checked(["uv", "build", "--wheel", "--out-dir", str(out), str(project.root)], "wheel build (uv build)", cwd=project.root)
    wheel = pure_wheel(out)
    payload = engine.temp(deploy, "ds-mljob-")
    for relative, path in core.collect_files(project.root, ["src", *project.listing("include")]):
        copy = payload / relative.removeprefix("src/")
        copy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, copy)
    shutil.copyfile(wheel, payload / wheel.name)
    deploy.launcher = launcher(deploy.entrypoint, payload)
    deploy.payload = str(payload)
    deploy.requirements = [f"/mnt/job_stage/app/{wheel.name}", *project.listing("pip_requirements")]
