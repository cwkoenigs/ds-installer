"""Configuration: one defaults file for the machine and one ds.yaml per deployable project.

Both use the same `deploy` keys (DEPLOY_KEYS); the project's value wins. A key ds does not know
is an error. The project's name is the one in pyproject.toml; it is not repeated anywhere else.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

import yaml

from ds import core

PACKAGED = Path(__file__).parent / "data"
DEPLOY_KEYS = ("connection", "database", "schema", "warehouse", "compute_pool", "repository", "registry", "stage", "eais",
               "tag", "dockerfile", "from_image", "platform", "verify_packages", "entrypoint", "pip_requirements", "include")
CREATE_KEYS = ("base_path", "python_version")


class StrictLoader(yaml.SafeLoader):
    """A safe YAML loader that refuses a key given twice instead of keeping the last one."""

    def construct_mapping(self, node: yaml.MappingNode, deep: bool = False) -> dict:
        """Build one mapping, after checking that none of its keys repeats."""
        keys = [self.construct_object(key, deep=deep) for key, _ in node.value]
        duplicate = next((key for key in keys if keys.count(key) > 1), None)
        if duplicate is not None:
            raise yaml.YAMLError(f"duplicate key {duplicate!r}")
        return super().construct_mapping(node, deep)


def load_yaml(path: Path, what: str) -> dict:
    """A YAML mapping, loaded safely; duplicate keys are an error rather than last-one-wins."""
    try:
        data = yaml.load(path.read_text(encoding="utf-8"), Loader=StrictLoader)
    except OSError as exc:
        raise core.UsageError(f"{what} cannot be read: {path} ({exc.strerror})") from exc
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        raise core.UsageError(f"{what} is not valid YAML: {path}: {' '.join(str(exc).split())[:200]}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise core.UsageError(f"{what} must be a mapping: {path}")
    return data


def dump_yaml(data: dict) -> str:
    """A mapping as YAML text, with its keys in the order they were given."""
    return yaml.safe_dump(data, sort_keys=False, default_flow_style=False, allow_unicode=True)


def section(data: dict, key: str, allowed: tuple[str, ...], where: str) -> dict:
    """One mapping section of a config file. A key ds does not know is an error, so typos are caught."""
    value = data.get(key) or {}
    if not isinstance(value, dict):
        raise core.UsageError(f"{where}: `{key}` must be a mapping")
    unknown = sorted(set(value) - set(allowed))
    if unknown:
        raise core.UsageError(f"{where}: unknown key {key}.{unknown[0]} (known: {', '.join(allowed)})")
    return value


@dataclass
class Defaults:
    """The one defaults file in use on this machine, and where it came from."""

    path: Path
    source: str   # DS_DEFAULTS | home | packaged placeholders
    create: dict  # CREATE_KEYS
    deploy: dict  # DEPLOY_KEYS


def installed_projects() -> Path | None:
    """The launcher's literal project parent, independent of the current directory."""
    parent = Path(os.environ.get("DS_PROJECTS_DIR", ""))
    return parent if parent.is_absolute() else None


def load_defaults() -> Defaults:
    """$DS_DEFAULTS, else ~/.ds/defaults.yaml, else the packaged placeholders. Exactly one file, never a merge."""
    explicit = os.environ.get("DS_DEFAULTS", "")
    if explicit and not core.expand(explicit).is_file():
        raise core.UsageError(f"DS_DEFAULTS points at a missing file: {explicit}")
    home = core.expand("~/.ds/defaults.yaml")
    if explicit:
        path, source = core.expand(explicit), "DS_DEFAULTS"
    elif home.is_file():
        path, source = home, "home"
    else:
        path, source = PACKAGED / "defaults.yaml", "packaged placeholders"
    data = load_yaml(path, "defaults file")
    unknown = sorted(set(data) - {"create", "deploy"})
    if unknown:
        raise core.UsageError(f"{path}: unknown section {unknown[0]} (known: create, deploy)")
    create = section(data, "create", CREATE_KEYS, str(path))
    parent = installed_projects()
    if parent and (source == "packaged placeholders" or not create.get("base_path")):
        create["base_path"] = str(parent)
    return Defaults(path, source, create, section(data, "deploy", DEPLOY_KEYS, str(path)))


@dataclass
class Project:
    """A deployable project: the directory that holds ds.yaml. Every relative path starts there."""

    root: Path
    name: str
    own: dict        # the deploy keys ds.yaml sets itself
    settings: dict   # the defaults with ds.yaml's values on top
    tasks: dict

    def text(self, key: str) -> str:
        """One deploy setting as text; empty when it is not set."""
        value = self.settings.get(key)
        if isinstance(value, (bool, list, dict)):
            raise core.UsageError(f"deploy.{key} must be text, not {type(value).__name__}")
        return "" if value is None else str(value).strip()

    def listing(self, key: str) -> list[str]:
        """One deploy setting as a list of texts; empty when it is not set."""
        value = self.settings.get(key) or []
        if not isinstance(value, list) or any(isinstance(item, (list, dict)) for item in value):
            raise core.UsageError(f"deploy.{key} must be a list")
        return [str(item).strip() for item in value]


def project_name(root: Path) -> str:
    """The project's name: the one in its pyproject.toml."""
    try:
        name = str(tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8")).get("project", {}).get("name") or "")
    except OSError:
        name = ""
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise core.UsageError(f"pyproject.toml is not valid TOML: {exc}") from exc
    if not name:
        raise core.UsageError(f"{root} needs a pyproject.toml with a project name; that name is the project's name")
    core.ident(core.object_base(name), "project name")
    return name


def load_project(defaults: Defaults, start: Path | None = None) -> Project:
    """Load deployment settings only from the current project, never an enclosing project."""
    root = core.project_root(start or Path.cwd())
    if root is None or not (root / "ds.yaml").is_file():
        raise core.DsError("no ds.yaml in this project; open a deployable project or create one with the ml template")
    found = root / "ds.yaml"
    core.project_file(root, "ds.yaml", "deployment file")
    data = load_yaml(found, "ds.yaml")
    unknown = sorted(set(data) - {"deploy", "tasks"})
    if unknown:
        raise core.UsageError(f"{found}: unknown key {unknown[0]} (known: deploy, tasks)")
    tasks = data.get("tasks") or {}
    if not isinstance(tasks, dict):
        raise core.UsageError(f"{found}: `tasks` must be a mapping of task name to trigger")
    name = project_name(found.parent)
    own = section(data, "deploy", DEPLOY_KEYS, str(found))
    return Project(found.parent, name, own, {**defaults.deploy, **{k: v for k, v in own.items() if v not in (None, "")}}, tasks)


@dataclass(frozen=True)
class Target:
    """Where a deploy goes. Resolved once and used for every step and for the record."""

    connection: str
    database: str
    schema: str
    schema_source: str
    warehouse: str
    compute_pool: str
    repository: str
    registry: str
    stage: str
    eais: tuple[str, ...]

    def fqn(self, name: str) -> str:
        """A bare object name placed in the target's database and schema."""
        return f"{self.database}.{self.schema}.{name}"

    @property
    def image_prefix(self) -> str:
        """Where the target's images live: <registry>/<database>/<schema>/<repository>, the path in lower case."""
        path = f"{self.database}/{self.schema}/{self.repository}".lower()
        return f"{self.registry}/{path}" if self.registry else path


def optional_ident(project: Project, key: str, what: str) -> str:
    """One deploy setting as a Snowflake identifier; empty when it is not set."""
    return core.ident(project.text(key), what) if project.text(key) else ""


def resolve_target(defaults: Defaults, project: Project, schema: str | None = None, eais: list[str] | None = None) -> Target:
    """Schema: --schema, then $DS_DEPLOY_SCHEMA, then ds.yaml, then the defaults file. Everything else: ds.yaml, then defaults."""
    candidates = [(schema, "--schema"), (os.environ.get("DS_DEPLOY_SCHEMA"), "$DS_DEPLOY_SCHEMA"),
                  (project.own.get("schema"), "ds.yaml"), (defaults.deploy.get("schema"), "the defaults file")]
    chosen, source = next(((str(value).strip(), where) for value, where in candidates if value and str(value).strip()), ("", ""))
    database = project.text("database")
    if not database or not chosen:
        raise core.UsageError("no deploy target: set `database` and `schema` under `deploy` in the defaults file or in ds.yaml")
    stage = project.text("stage")
    return Target(
        connection=project.text("connection") or "default",
        database=core.ident(database, "database"), schema=core.ident(chosen, "schema"), schema_source=source,
        warehouse=optional_ident(project, "warehouse", "warehouse"),
        compute_pool=optional_ident(project, "compute_pool", "compute pool"),
        repository=optional_ident(project, "repository", "image repository"), registry=project.text("registry").lower(),
        stage=core.fqn(stage, database, chosen, "stage") if stage else "",
        eais=tuple(core.ident(e, "external access integration") for e in (eais or project.listing("eais")) if e),
    )
