"""Register an existing source through a scoped review, without modifying that source."""

import hashlib
import json
import re
import subprocess
import tempfile
import tomllib
from pathlib import Path
from urllib.parse import urlencode

import providers
from sources import include
from knowledge import ROOT, config, git, published, read, validate_config, verified_revision, view
from providers import destination, namespace


def registered(settings, name):
    opts = settings["collection"]
    return name not in opts.get("exclude", []) and (
        name in opts.get("repositories", []) or (not opts.get("repositories") and opts.get("discover", False))
    )


def register(name, *, submit=False, root=ROOT, from_ci=False):
    local = config(root)
    if local["collection"]["provider"] == "local":
        raise ValueError("Configure the private Git host before registration.")
    # A runner has a pinned checkout and scoped API tokens, not personal Git credentials.
    base = published(root) if from_ci else verified_revision(root)
    cfg = tomllib.loads(view(root, base, "knowledge.toml"))
    validate_config(cfg)
    if (local["collection"]["provider"], local["knowledge"]["repository"], local["knowledge"]["branch"]) != (
        cfg["collection"]["provider"],
        cfg["knowledge"]["repository"],
        cfg["knowledge"]["branch"],
    ):
        raise ValueError("The published host or repository changed. Refresh the checkout.")
    opts = cfg["collection"]
    owner = namespace(opts["namespace"])
    target = namespace(cfg["knowledge"]["repository"])
    name = namespace(name)
    if (
        name == target
        or not name.startswith(owner + "/")
        or name in opts.get("exclude", [])
        or name in cfg.get("reference_sources", {}).values()
        or (opts["provider"] == "github" and name.count("/") != 1)
    ):
        raise ValueError("Source is excluded, outside this audience or the wiki itself.")
    if registered(cfg, name):
        return "Already in collection scope; check publication separately."
    key = hashlib.sha256((base + ":" + name).encode()).hexdigest()[:12]
    head = "register/" + key
    branch = cfg["knowledge"]["branch"]
    if submit:
        host, _, current = destination(cfg)
        if current != base:
            raise ValueError("Default branch changed. Retry registration.")
        if from_ci:
            reader = providers.Host(opts["provider"], "source")
            row = next(reader.projects(owner, allowed={name}, private_only=True), None)
            if not row:
                raise ValueError("No eligible private source with a readable default branch. Check reader access.")
            reader.tree(row[3], row[2])  # Prove tree access without importing any file bodies.
        pending = host.pending(target, head, branch)
        if pending:
            return pending
    with tempfile.TemporaryDirectory() as td:
        scratch = Path(td) / "registration"
        scratch.mkdir()
        git(scratch, "init", "-q", "-b", head)
        git(scratch, "fetch", "-q", "--no-tags", "--no-recurse-submodules", str(root), base)
        git(scratch, "reset", "--hard", base)
        if git(scratch, "rev-parse", "HEAD") != base or (scratch / "knowledge.toml").is_symlink():
            raise ValueError("Unexpected registration snapshot.")
        file = scratch / "knowledge.toml"
        new = sorted(set(opts["repositories"]) | {name})
        text, n = re.subn(
            r"(?m)^repositories\s*=\s*\[[^\n]*\]\s*$", "repositories = " + json.dumps(new), file.read_text()
        )
        if n != 1 or tomllib.loads(text)["collection"]["repositories"] != new:
            raise ValueError("Use one repositories array on a single line in knowledge.toml.")
        file.write_text(text)
        title = "Register read-only source " + name
        git(scratch, "add", "--", "knowledge.toml")
        git(
            scratch,
            "-c",
            "user.name=Knowledge registrar",
            "-c",
            "user.email=registrar@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            title,
        )
        if submit:
            return host.submit(
                scratch,
                target,
                head,
                branch,
                title,
                message=f"Verify the knowledge audience can read {name}. Grant the source reader read-only access separately. No policy change.",
            )
        if git(root, "branch", "--list", head):
            if git(root, "rev-parse", head + "^") != base or git(root, "rev-parse", head + "^{tree}") != git(
                scratch, "rev-parse", "HEAD^{tree}"
            ):
                raise ValueError("Registration branch already exists with different contents.")
        else:
            git(root, "fetch", "-q", str(scratch), "HEAD:refs/heads/" + head)
    return head


def hosted_name(project, home):
    """Match the configured host, never receipt text, another remote or embedded credentials."""
    urls = subprocess.run(
        ["git", "-C", str(project), "config", "--local", "--get-all", "remote.origin.url"],
        capture_output=True, text=True, check=False,
    )
    if urls.returncode == 1:
        return ""
    if urls.returncode or len(urls.stdout.splitlines()) != 1:
        return None
    host = home.removeprefix("https://")
    prefixes = [home + "/"]
    if ":" not in host:
        prefixes.extend([f"git@{host}:", f"ssh://git@{host}/"])
    url = urls.stdout.rstrip("\n").rstrip("/")
    for prefix in prefixes:
        if url.startswith(prefix):
            try:
                return namespace(url[len(prefix):].removesuffix(".git"))
            except ValueError:
                break
    return None


def handoff(root, ref, cfg, home, name):
    """Offer a manual review in the verified wiki, not a write from the developer's machine."""
    target = cfg["knowledge"]["repository"]
    branch = cfg["knowledge"]["branch"]
    github = cfg["collection"]["provider"] == "github"
    workflow = ".github/workflows/knowledge.yml" if github else ".gitlab-ci.yml"
    result = {"state": "Not registered", "next": f"Ask the maintainer to review registration for {name}."}
    # An older wiki may not understand registration inputs: don't trigger normal maintenance instead.
    if not git(root, "ls-tree", "--name-only", ref, "--", workflow) or "--register-source" not in view(root, ref, workflow):
        return result
    if github:
        url = f"{home}/{target}/actions/workflows/knowledge.yml"
        action = f"Run workflow on {branch} with register_source = {name}."
    else:
        query = urlencode({"ref": branch, "var[KNOWLEDGE_REGISTER_SOURCE]": name})
        url = f"{home}/{target}/-/pipelines/new?{query}"
        action = f"Run the wiki pipeline on {branch} with KNOWLEDGE_REGISTER_SOURCE = {name}."
    result["next"] = "After granting the collector read access: " + action
    result["registration"] = {"url": url, "source": name, "wiki": target, "branch": branch}
    return result


def status(project, *, ref=None, root=ROOT):
    """Describe the last published source snapshot, not proof of access or adoption."""
    project = project.resolve()
    if not (project / ".git").exists() or (project / ".git").is_symlink():
        return {"state": "Local only", "next": "Create a Git repository before sharing findings."}
    result = collection(project, ref or verified_revision(root), root)
    notes = note_versions(project, result.pop("_files", {}))
    if any(notes.values()):
        result["notes"] = notes
        if notes["local"]:
            result["next"] = "Review and commit the local note changes in the source project. " + result["next"]
        elif notes["committed"] and "revision" in result:
            result["next"] = "Check the source default branch and the next wiki review. These note versions are not indexed."
    return result


def note_versions(project, published_files):
    """Classify eligible project notes by Git blob, without exposing any note contents."""
    def rows(*args):
        output = subprocess.check_output(
            ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(project),
             *args, "-z", "--", "docs/notes/"], stderr=subprocess.PIPE,
        )
        return [r.decode("utf-8", errors="replace") for r in output.split(b"\0") if r]

    changed = {row[3:] for row in rows("status", "--porcelain=v1", "--no-renames", "-uall")}
    notes = {"local": sorted(path for path in changed if include(path)), "committed": [], "collected": []}
    for row in rows("ls-files", "--stage"):
        meta, path = row.split("\t", 1)
        mode, oid, stage = meta.split()
        if path in changed or stage != "0" or mode not in ("100644", "100755") or not include(path):
            continue
        state = "collected" if published_files.get(path) == oid else "committed"
        notes[state].append(path)
    return notes


def collection(project, ref, root):
    """Compare the current origin to the source identities at one published revision."""
    cfg = tomllib.loads(view(root, ref, "knowledge.toml"))
    validate_config(cfg)
    opts = cfg["collection"]
    outside = {"state": "Outside collection", "next": "Check the approved source scope with the wiki maintainer."}
    if opts["provider"] == "local":
        name = project.name
        if (project.parent != (root / opts["directory"]).resolve() or name.startswith(".")
                or (opts.get("repositories") and name not in opts["repositories"])):
            return outside
        source = "local:" + name
    else:
        home = providers.GITHUB if opts["provider"] == "github" else providers.GITLAB
        name = hosted_name(project, home)
        if name == "":
            return {"state": "Local only", "next": "No origin configured. Review private hosting before registration."}
        if (not name or not name.startswith(opts.get("namespace", "") + "/")
                or (opts["provider"] == "github" and name.count("/") != 1)):
            return {"state": "Unverified origin", "next": "Check the source host and namespace with the maintainer."}
        source = home + "/" + name
    if (name in opts.get("exclude", []) or name == cfg["knowledge"].get("repository")
            or name in cfg.get("reference_sources", {}).values() or project == root.resolve()):
        return outside
    if opts["provider"] != "local" and not registered(cfg, name):
        return handoff(root, ref, cfg, home, name)
    data = read(root, ref, "state/manifest.json")
    row = data["projects"].get(name)
    if not row or row.get("source") != source:
        return {"state": "Awaiting collection", "next": "In scope, not published. Verify reader access and review the collection."}
    head = subprocess.run(["git", "-C", str(project), "rev-parse", "--verify", "-q", "HEAD"],
                          capture_output=True, text=True, check=False)
    same = head.returncode == 0 and head.stdout.strip() == row["commit"]
    return {
        "state": "Published" if same else "Published; local revision differs",
        "next": "Only committed, reviewed documents are visible." if same else "Compare the published commit with the project default branch.",
        "revision": row["commit"],
        "branch": row["branch"],
        "_files": row["files"],
        "documents": list(row["files"]),
        "topics": [k for k, t in data["topics"].items() if any(s.startswith(name + ":") for s in t["sources"])],
    }
