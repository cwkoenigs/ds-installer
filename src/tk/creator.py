"""Assemble a project from plain files at a single reviewed Git revision."""

import argparse
import hashlib
import json
import keyword
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
from urllib.parse import quote

import onboard
from guide import guidance
from knowledge import ROOT, TYPES, config, git, repository_url, verified_revision, view
from knowledge import dump as write
from providers import Host, destination, namespace


def starters(ref):
    """Read the portable DS templates at the same Git revision as the guidance."""
    raw = view(ROOT, ref, "templates/portable.json")
    package = json.loads(raw)
    if package["format"] != 1 or set(package["starters"]) != set(TYPES):
        raise ValueError("The published DS starter export is incomplete or incompatible.")
    return package["starters"]


def area():
    """Use the installed launcher's project parent, or the standalone wiki setting."""
    projects = os.getenv("DS_PROJECTS_DIR")
    if projects is not None:
        root = Path(projects)
        if not root.is_absolute():
            raise ValueError("DS_PROJECTS_DIR must be an absolute path.")
        return root.resolve()
    return (ROOT / config()["creation"]["directory"]).resolve()


def workspace_projects():
    root = area()
    return (
        sorted(
            p.name
            for p in root.iterdir()
            if p.is_dir() and not p.is_symlink() and (p / ".git/knowledge-start").is_file()
        )
        if root.exists()
        else []
    )


def catalog():
    available = starters(verified_revision(ROOT))
    choices = [
        {"id": k, "title": title, "description": available[k]["description"]} for k, title in TYPES.items()
    ]
    cfg = config()
    return {
        "choices": choices,
        "default_provider": "gitlab" if cfg["collection"]["provider"] == "gitlab" else "github",
        "projects": workspace_projects(),
        "folder": str(area()),
        "branch": cfg["knowledge"]["branch"],
        "owners": {
            k: cfg["creation"].get(k + "_owner" if k == "github" else "gitlab_namespace", "")
            for k in ("github", "gitlab")
        },
        "remote": enabled(cfg),
        "team": bool(enabled(cfg) and os.getenv("KNOWLEDGE_REVIEW_TOKEN")),
    }


def enabled(cfg):
    provider = os.getenv("KNOWLEDGE_CREATE_PROVIDER", "")
    if provider not in ("github", "gitlab") or not os.getenv("KNOWLEDGE_CREATE_TOKEN"):
        return ""
    target = cfg["creation"].get("github_owner" if provider == "github" else "gitlab_namespace")
    if cfg["collection"]["provider"] != provider or not target or not cfg["knowledge"].get("repository"):
        return ""
    return provider


def field(data, key, limit):
    text = data.get(key)
    if not isinstance(text, str) or not text.strip() or len(text) > limit or not text.isprintable():
        raise ValueError(f"Enter a {key} on one line, up to {limit} characters.")
    return text.strip()


def render(ref, layers, values, starter):
    """Read only Git blobs. Substitution is one pass, not code execution."""
    files = {}
    for name, body in starter["files"].items():
        dest = name.replace("__package__", values["package"])
        if (
            not re.fullmatch(r"(?:app|(?:src|scripts|tests)/(?:[a-zA-Z0-9_]+/)*[a-zA-Z0-9_]+)\.py", dest)
            or dest in files
        ):
            raise ValueError("Invalid DS starter path: " + dest)
        files[dest] = re.sub(r"\{\{(name|package)\}\}", lambda m: values[m[1]], body)
    if not files:
        raise ValueError("The DS starter contains no code.")
    paths = git(ROOT, "ls-tree", "-r", "--name-only", ref, "--", *layers).splitlines()
    for path in paths:
        if not path.endswith(".tmpl"):
            continue
        section, _, name = path.split("/", 2)
        dest = name.removesuffix(".tmpl").replace("__package__", values["package"])
        if (
            dest in files
            or dest == "standards.json"
            or (section == "recipes" and not dest.startswith(("src/", "tests/")))
        ):
            raise ValueError("Invalid or duplicate starter file: " + dest)
        files[dest] = re.sub(r"\{\{([a-z_]+)\}\}", lambda m: values[m[1]], view(ROOT, ref, path)) + "\n"
    if any(
        not any(path.startswith(layer + "/") and path.endswith(".tmpl") for path in paths)
        for layer in layers
        if layer.startswith("templates/")
    ):
        raise ValueError("A starter folder is missing from the published branch.")
    return files


def plan(data):
    name = field(data, "name", 41)
    package = name.replace("-", "_")
    if len(name) < 2 or not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", name) or keyword.iskeyword(package):
        raise ValueError(
            "Use 2–41 lowercase letters, digits and single hyphens. Start with a letter and avoid Python keywords."
        )
    target = area() / name
    if target.exists() or target.is_symlink():
        raise ValueError(f"{name} already exists in this workspace. Open it below or choose a different name.")
    key = field(data, "type", 40)
    if key not in TYPES:
        raise ValueError("Select an available project type.")
    purpose = field(data, "purpose", 280)
    owner = field(data, "owner", 80)
    cfg = config()
    ref = verified_revision(ROOT)
    provider = data.get("provider", "github")
    if provider not in ("github", "gitlab"):
        raise ValueError("Choose GitHub or GitLab.")
    remote = data.get("remote") is True
    team = data.get("team") is True
    owner_path = cfg["creation"].get("github_owner" if provider == "github" else "gitlab_namespace", "")
    group = data.get("namespace", "").strip()
    if team:
        if (
            remote
            or enabled(cfg) != provider
            or not os.getenv("KNOWLEDGE_REVIEW_TOKEN")
            or (group and group != owner_path)
        ):
            raise ValueError(
                "Team creation requires the configured host, namespace, creator and registration credentials."
            )
        group = owner_path
        remote = True
    if group:
        namespace(group)
    if provider == "github" and "/" in group:
        raise ValueError("GitHub requires a single organization or username.")
    visibility = data.get("visibility", "private")
    if visibility != "private":
        raise ValueError("Hosted team projects must be private.")
    if remote and (enabled(cfg) != provider or not group or group != owner_path):
        raise ValueError(
            "Hosted creation is not enabled for this destination. Use local creation or configure the host."
        )

    site = cfg["knowledge"]["url"].rstrip("/")
    relative = quote(Path(os.path.relpath(ROOT, target)).as_posix())
    base = site or "../" + relative
    if not site and cfg["collection"]["provider"] != "local":
        # Projects may be cloned elsewhere. Don't embed this computer's folder layout.
        blob = "/-/blob/" if cfg["collection"]["provider"] == "gitlab" else "/blob/"
        base = repository_url(cfg) + blob + quote(cfg["knowledge"]["branch"], safe="")
    links = [f"- [Full team topic index]({site + '/wiki/' if site else base + '/wiki/index.md'})"]
    advice = guidance(ROOT, ref, key, name + " " + purpose)
    accepted = advice["accepted"]
    for rule in accepted:
        sid = rule["id"]
        url = f"{site}/standards/{sid}/" if site else f"{base}/standards/accepted/{sid}.md"
        links.append(f"- [{rule['title']} v{rule['version']}]({url})")
    for topic in advice["topics"]:
        url = f"{base}/wiki/{topic['id']}" + ("/" if site else ".md")
        links.append(f"- [{topic['title']}]({url})")

    for trail in advice["sources"]:
        # Link to original files at the source commit so the guide survives subsequent updates.
        for pointer in trail["links"]:
            if pointer.startswith(("Project guide:", "Implementation:", "Tests:")):
                links.append("- " + pointer)

    for entry in advice["references"]:
        url = f"{site}/library/{entry['id']}/" if site else f"{base}/library/{entry['id']}.md"
        links.append(f"- Reference, not team policy: [{entry['title']}]({url})")
    applied = {r["id"]: r["version"] for r in accepted}
    starter = starters(ref)[key]
    dependencies = starter["dependencies"]
    run = starter["run"].format(name=name, package=package)
    entrypoint = starter["entrypoint"].format(package=package)
    values = {
        "name": name,
        "package": package,
        "purpose": purpose,
        "owner": owner,
        "description": json.dumps(purpose, ensure_ascii=False),
        "dependencies": json.dumps(dependencies),
        "scripts": f"\n[project.scripts]\n{name} = {json.dumps(entrypoint)}\n" if entrypoint else "",
        "run": run,
        "links": "\n".join(links),
        "record": f"{site}/record/" if site else f"{base}/record.md",
        "guide": f"{site}/guide/" if site else f"{base}/README.md#use-with-an-agent",
    }
    layers = ["templates/base", f"templates/{provider}"]
    files = render(ref, layers + [f"recipes/{sid}" for sid in applied], values, starter)
    manifest = {
        "project": name,
        "purpose": purpose,
        "owner": owner,
        "scaffold": key,
        "ds_template": starter["source"],
        "run": run,
        "provider": provider,
        "namespace": group,
        "visibility": visibility,
        "remote": remote,
        "team": team,
        "knowledge_revision": ref,
        "standards": applied,
        "topics": [t["id"] for t in advice["topics"]],
        "references": [t["id"] for t in advice["references"]],
    }
    files["standards.json"] = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    fingerprint = hashlib.sha256(json.dumps([str(target), files], sort_keys=True).encode()).hexdigest()
    return {
        "meta": manifest,
        "destination": group + "/" + name if remote else None,
        "dependencies": dependencies,
        "files": files,
        "digest": fingerprint,
        "folder": str(target),
        "related": [t["title"] for t in advice["topics"] + advice["references"]],
        "revision": ref,
        "accepted": accepted,
        "skipped": advice["skipped"],
    }


def create_project(data):
    preview = plan(data)
    if preview["digest"] != data.get("digest"):
        raise ValueError("The project or its standards changed. Preview again before creating.")
    if preview["destination"] and data.get("confirm") != preview["destination"]:
        raise ValueError("Type the full destination before creating a remote.")
    if preview["meta"]["team"]:
        _, _, current = destination(config())
        if current != preview["revision"]:
            raise ValueError("Knowledge changed. Preview again before creating.")
    target = Path(preview["folder"])
    root = target.parent
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root, prefix=".building-") as scratch:
        repo = Path(scratch)
        for name, body in preview["files"].items():
            dst = repo / name
            if repo not in dst.resolve().parents or ".git" in dst.parts:
                raise ValueError("Unexpected scaffold path.")
            write(dst, body)
        git(repo, "init", "-q", "-b", "main")
        git(repo, "add", "-A")
        git(
            repo,
            "-c",
            "commit.gpgsign=false",
            "-c",
            "user.name=" + preview["meta"]["owner"],
            "-c",
            "user.email=creator@example.invalid",
            "commit",
            "-qm",
            "Start " + target.name + " from the " + data["type"] + " scaffold",
        )
        sha = git(repo, "rev-parse", "HEAD")
        committed = git(repo, "ls-tree", "-r", "--name-only", sha).splitlines()
        if set(committed) != set(preview["files"]) or any(
            subprocess.check_output(["git", "-C", str(repo), "cat-file", "blob", sha + ":" + path])
            != body.encode()
            for path, body in preview["files"].items()
        ):
            raise ValueError("Git did not include every previewed file. Nothing was installed.")
        write(repo / ".git/knowledge-start", sha + "\n")
        # copytree creates the final directory exclusively; never merge into an existing project.
        shutil.copytree(repo, target)
    result = {"name": target.name, "commit": sha, "folder": str(target)}
    meta = preview["meta"]
    if meta["remote"]:
        try:
            expected = meta["namespace"] + "/" + target.name
            if data.get("confirm") != expected:
                raise ValueError("Destination confirmation missing.")
            host = Host(meta["provider"], "create")
            remote = host.provision(
                meta["namespace"],
                target.name,
                meta["visibility"],
                meta["purpose"],
                config()["creation"].get("github_kind", "org"),
            )
            if remote != expected:
                raise ValueError("Unexpected remote. Stopped before pushing.")
            git(target, "remote", "add", "origin", host.home + "/" + remote + ".git")
            host.push(target, remote, "main")
            result["url"] = host.home + "/" + remote
            if meta["team"]:
                result["registration"] = onboard.register(remote, submit=True, root=ROOT)
                result["state"] = "Private project created. Registration: " + result["registration"]
        except Exception as exc:  # noqa: BLE001 — preserve a local receipt even on provider failure
            if result.get("url") and meta["team"]:
                result["warning"] = (
                    f"Private project pushed. Resume registration only: python3.12 team.py register {expected} --submit. "
                    + str(exc)[:250]
                )
            else:
                result["warning"] = (
                    "Local repository created. Check the remote before retrying: " + str(exc)[:250]
                )
    write(target / ".git/knowledge-result.json", result)
    return result


def resume_registration(name):
    """Only resume an explicitly requested team registration after a confirmed push."""
    data = inspect_project(name)
    meta, result = data["meta"], data["result"]
    cfg = config()
    if not meta.get("team") or not result.get("url") or meta["provider"] != enabled(cfg):
        raise ValueError("No confirmed team project to register.")
    remote = namespace(meta["namespace"] + "/" + name)
    expected = Host(meta["provider"], "review").home + "/" + remote
    project = area() / name
    if result["url"] != expected or git(project, "config", "--get", "remote.origin.url") != expected + ".git":
        raise ValueError("Origin changed. Inspect the hosted project before registering.")
    result["registration"] = onboard.register(remote, submit=True, root=ROOT)
    result.pop("warning", None)
    result["state"] = "Private project created. Registration: " + result["registration"]
    write(project / ".git/knowledge-result.json", result)
    return result


def inspect_project(name):
    if name not in workspace_projects():
        raise ValueError("This project was not created in this workspace.")
    repo = area() / name
    sha = (repo / ".git/knowledge-start").read_text().strip()
    if not re.fullmatch("[0-9a-f]{40,64}", sha):
        raise ValueError("Invalid starting commit.")
    paths = git(repo, "ls-tree", "-r", "--name-only", sha).splitlines()
    files = {
        path: subprocess.check_output(["git", "-C", str(repo), "cat-file", "blob", sha + ":" + path], text=True)
        for path in paths
    }
    receipt = repo / ".git/knowledge-result.json"
    meta = json.loads(files["standards.json"])
    return {
        "meta": meta,
        "run": meta.get("run")
        or next(
            (
                line
                for line in files["README.md"].splitlines()
                if line.startswith("uv run ") and not line.startswith(("uv run pytest", "uv run ruff"))
            ),
            "uv run pytest -q",
        ),
        "dependencies": tomllib.loads(files["pyproject.toml"])["project"]["dependencies"],
        "commit": sha,
        "folder": str(repo),
        "files": files,
        "result": json.loads(receipt.read_text()) if receipt.is_file() else {},
    }


def reveal(name):
    if name not in workspace_projects():
        raise ValueError("Choose an existing project.")
    if sys.platform != "darwin":
        raise ValueError("Copy the displayed path into your file browser.")
    subprocess.run(["/usr/bin/open", str(area() / name)], check=True)
    return {"opened": True}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(
        description="Preview a project. --create writes locally; --create --team publishes privately and requests registration."
    )
    cli.add_argument("type", choices=TYPES)
    cli.add_argument("name")
    cli.add_argument("--owner", required=True)
    cli.add_argument("--purpose", required=True)
    cli.add_argument(
        "--provider", choices=["github", "gitlab"], help="CI format; defaults to the configured host"
    )
    cli.add_argument("--create", action="store_true", help="Write a new local Git repository")
    cli.add_argument(
        "--team",
        action="store_true",
        help="With --create, publish a private project on your configured host and propose read-only collection",
    )
    args = vars(cli.parse_args())
    args["provider"] = args.get("provider") or (
        "gitlab" if config()["collection"]["provider"] == "gitlab" else "github"
    )
    try:
        preview = plan(args)
        if args["create"]:
            result = create_project(dict(args, digest=preview["digest"], confirm=preview["destination"]))
            print(Path(result["folder"]) / "README.md")
            if result.get("warning"):
                cli.error(result["warning"])
            if result.get("registration"):
                print(result["state"])
        else:
            print("Preview only:", preview["folder"])
            if preview["destination"]:
                print("Private repository and registration request:", preview["destination"])
            print(preview["files"]["docs/wiki.md"])
            print(*sorted(preview["files"]), sep="\n")
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        cli.error(str(error))
