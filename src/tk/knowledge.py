"""The shared document contract. Read a named Git snapshot, never a source checkout's working files."""

import hashlib
import json
import os
import re
import subprocess
import tomllib
from pathlib import Path
from urllib.parse import quote

# A versioned workstation reader can use an existing wiki without upgrading
# its checkout, history, CI or drafts. Never infer a data path from the project.
CODE = Path(__file__).resolve().parent
ROOT = CODE
PREPARED = None
READER = None  # workstation only; never set by CI or administration commands
if os.environ.get("TK_READER_WORKSPACE"):
    workspace = Path(os.environ["TK_READER_WORKSPACE"])
    if not workspace.is_absolute() or not (workspace / ".git").exists() or not (workspace / "knowledge.toml").is_file():
        raise ValueError("TK_READER_WORKSPACE must be an absolute path to an initialized team wiki.")
    ROOT = workspace.resolve(strict=True)
TYPES = {
    "analysis": "Analysis",
    "ml-pipeline": "ML pipeline",
    "python-cli": "Python CLI",
    "python-package": "Python package",
    "streamlit-app": "Streamlit app",
}
POLICY = ("proposed", "accepted", "retired")


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def config(root=ROOT):
    cfg = tomllib.loads((root / "knowledge.toml").read_text())
    validate_config(cfg)
    if READER and root == ROOT:
        # A reader may select a host, never a new local project folder or write credentials.
        cfg.update(READER)
        cfg["creation"] = {"directory": cfg["creation"]["directory"]}
    return cfg


def validate_config(cfg):
    from providers import namespace
    from safety import safe_origin

    k = cfg["knowledge"]
    opts = cfg["collection"]
    branch = k["branch"]
    if (
        not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", branch)
        or ".." in branch
        or branch.endswith(("/", ".", ".lock"))
    ):
        raise ValueError("Invalid knowledge branch.")
    if not isinstance(k.get("title", "Team knowledge"), str) or not re.fullmatch(
        r"[\w .·&-]{1,80}", k.get("title", "Team knowledge")
    ):
        raise ValueError("Invalid team name.")
    if k.get("url"):
        safe_origin(k["url"], path=True)
    if opts["provider"] not in ("local", "github", "gitlab"):
        raise ValueError("Unsupported Git host.")
    if opts["provider"] != "local":
        host = opts["provider"]
        repo = namespace(k["repository"])
        if "/" not in repo or (host == "github" and repo.count("/") != 1):
            raise ValueError("Set the full knowledge repository path.")
        if host == "gitlab" and k.get("gitlab_url"):
            expected = safe_origin(k["gitlab_url"])
            if expected != safe_origin(os.getenv("GITLAB_URL", "https://gitlab.com")):
                raise ValueError("GITLAB_URL does not match the configured server. No credentials sent.")
        group = opts.get("namespace")
        if group:
            namespace(group)
            if host == "github" and "/" in group:
                raise ValueError("Use one GitHub organization or user.")
            for entry in opts.get("repositories", []):
                if (
                    not namespace(entry).startswith(group + "/")
                    or entry == repo
                    or (host == "github" and entry.count("/") != 1)
                ):
                    raise ValueError("Invalid, self-referential or out-of-scope source: " + entry)
        for label, origin in cfg.get("reference_sources", {}).items():
            slug(label)
            if (
                not group
                or not namespace(origin).startswith(group + "/")
                or origin == repo
                or origin in opts.get("repositories", [])
                or origin in opts.get("exclude", [])
                or (host == "github" and origin.count("/") != 1)
            ):
                raise ValueError("Reference source must be a separate, in-scope repository: " + origin)
        if opts.get("repositories") and opts.get("discover"):
            raise ValueError("Choose an allowlist or discovery, not both.")
    if cfg.get("review", {}).get("stale_days", 180) < 1:
        raise ValueError("stale_days must be positive.")


def published(root=ROOT):
    return git(root, "rev-parse", "--verify", "refs/heads/" + config(root)["knowledge"]["branch"] + "^{commit}")


def repository_url(cfg):
    """Hosted readers use their own Git credentials, never a CI or creation token."""
    from providers import GITHUB, GITLAB, namespace

    repo = namespace(cfg["knowledge"].get("repository", ""))
    home = {"github": GITHUB, "gitlab": GITLAB}[cfg["collection"]["provider"]]
    if not re.fullmatch(r"https://[a-zA-Z0-9.-]+(:[0-9]+)?", home):
        raise ValueError("Configure the team's HTTPS Git host.")
    return home + "/" + repo


def verified_revision(root=ROOT):
    """Fetch only the team's published branch into an isolated ref, not the checkout."""
    cfg = config(root)
    if PREPARED and root == ROOT:
        if published(root) != PREPARED:
            raise ValueError("The prepared starter changed. Verify the published wiki before continuing.")
        return PREPARED
    if cfg["collection"]["provider"] == "local":
        return published(root)
    return fetch_revision(root, cfg, verify=bool(READER and root == ROOT))


def fetch_revision(root, cfg, *, verify=True):
    url = repository_url(cfg) + ".git"
    ref = "refs/heads/" + cfg["knowledge"]["branch"]
    if subprocess.run(["git", "check-ref-format", ref], check=False).returncode:
        raise ValueError("Invalid knowledge branch.")
    cache = "refs/team-knowledge/" + hashlib.sha256(f"{url} {ref}".encode()).hexdigest()
    try:
        subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "-c", "http.followRedirects=false",
                "fetch",
                "--quiet",
                "--no-tags",
                "--no-recurse-submodules",
                "--no-write-fetch-head",
                "--no-prune",
                url,
                f"{ref}:{cache}",
            ],
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
            capture_output=True,
            timeout=25,
            check=True,
        )
        revision = git(root, "rev-parse", "--verify", cache + "^{commit}")
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise ValueError(
            "Cannot fetch the latest approved knowledge. Check your network, Git access and configured repository/branch. No stale copy was substituted."
        ) from exc

    if verify:
        verify_target(root, revision, cfg)
    return revision


def verify_target(root, ref, cfg):
    """A different repository or renamed branch must never change the reader's authority."""
    try:
        files = git(root, "ls-tree", "--name-only", ref, "--", "knowledge.toml", "state/manifest.json", "wiki/index.md")
        if len(files.splitlines()) != 3:
            raise ValueError
        settings = tomllib.loads(view(root, ref, "knowledge.toml"))
        validate_config(settings)
        match = (settings["collection"]["provider"] == cfg["collection"]["provider"]
                 and settings["knowledge"]["branch"] == cfg["knowledge"]["branch"]
                 and settings["knowledge"]["repository"] == cfg["knowledge"]["repository"])
    except (KeyError, TypeError, ValueError, subprocess.SubprocessError):
        raise ValueError("Not a valid Team Knowledge wiki. Check the repository URL and its published configuration.") from None
    if not match:
        raise ValueError("The published Team Knowledge configuration does not match this repository and branch.")


def view(root, ref, path):
    return git(root, "show", ref + ":" + path)


def read(root, ref, path):
    return json.loads(view(root, ref, path))


def dump(path, val):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(val, ensure_ascii=False, indent=2, sort_keys=True) + "\n" if isinstance(val, dict) else val
    )


def slug(s):
    if not re.fullmatch("[a-z][a-z0-9-]{0,75}", s) or s in ("index", "log", "project-sources"):
        raise ValueError("Invalid page ID: " + str(s))
    return s


QUORUM = 3  # projects that must have decided a topic before most of them set a norm


def applied(source):
    """`applied:N-of-M`: N of M ingested projects decided a topic the same way. (N, M), or None.

    The records behind the count are private inputs, so no path or blob is cited and no check
    can re-read them. The count is what a reviewer sees; approving the wording is their decision.
    """
    match = re.fullmatch(r"applied:([1-9]\d{0,3})-of-([1-9]\d{0,3})", source)
    if not match:
        return None
    count, total = int(match[1]), int(match[2])
    return (count, total) if total >= QUORUM and count <= total and count * 2 > total else None


def plain(s):
    if (
        not isinstance(s, str)
        or not s.strip()
        or any(x in s for x in ("<", ">", "![", "](", "~~~", "\x00", "{%", "{{", "--8<--"))
    ):
        raise ValueError("Expected plain text or simple Markdown, not HTML or embedded content.")
    return s.strip()


def source_link(key, projects):
    repo, name = key.split(":", 1)
    info = projects[repo]
    label = "`" + key.replace("`", "") + "`"
    if info["source"].startswith("local:"):
        return label + " · `" + info["commit"][:8] + "`"
    sep = "/-/blob/" if info["provider"] == "gitlab" else "/blob/"
    return f"[{label}]({info['source']}{sep}{info['commit']}/{quote(name)})"


def source_trail(repo, project):
    """Use the same pinned links in the native reader, the wiki and the project creator."""
    trail = project.get("evidence", {})
    links = []
    for path in sorted(project["files"]):
        kind = {"docs/wiki.md": "Project guide", "README.md": "Overview"}.get(path)
        if not kind:
            kind = {
                "contracts": "Contract",
                "adr": "Decision",
                "notes": "Finding",
                "runbooks": "Runbook",
                "experiments": "Experiment",
            }.get(path.split("/")[1], "Documentation")
        links.append((kind, path))
    for path in sorted(trail.get("targets", {})):
        links.append(("Tests" if path.startswith("tests/") else "Implementation", path))
    return {
        "repo": repo,
        "revision": project["commit"],
        "passages": trail.get("passages", []),
        "overview": trail.get("overview", {}),
        "page": quote(repo, safe="").replace("%2F", "--") + "-" + project["commit"][:7],
        "links": [f"{role}: " + source_link(repo + ":" + path, {repo: project}) for role, path in links],
    }


def trail_markdown(trail):
    lines = [f"## {trail['repo']} · `{trail['revision'][:8]}`"]
    overview = trail.get("overview", {})
    if overview.get("summary"):
        lines.append(overview["summary"])
    if overview.get("owner"):
        lines.append("Owner: " + overview["owner"])
    lines.extend("> " + text for text in trail["passages"])
    lines.append("\n".join("- " + link for link in trail["links"]))
    return "\n\n".join(lines)


def applies(rule, kind):
    return bool({"*", "python", kind}.intersection(rule["applies_to"]))


def rules(root, ref):
    """One Markdown page per rule. The folder is the only status field."""
    paths = git(root, "ls-tree", "-r", "--name-only", ref, "--", "standards").splitlines()
    results = {}
    for path in paths:
        if path == "standards/README.md":
            continue
        file = Path(path)
        status, key = file.parent.name, slug(file.stem)
        if status not in POLICY or path != f"standards/{status}/{key}.md" or key in results:
            raise ValueError("Ambiguous policy: " + path)
        text = view(root, ref, path)
        header, _, page = text.removeprefix("+++\n").partition("\n+++\n")
        title, _, body = page.strip().partition("\n")
        if not text.startswith("+++\n") or not title.startswith("# ") or not body.strip():
            raise ValueError("Expected metadata, heading and rule in " + path)
        meta = tomllib.loads(header)
        tags, version, refs = meta["applies_to"], meta["version"], meta.get("sources", [])
        if (
            type(version) is not int
            or version < 1
            or not isinstance(tags, list)
            or not tags
            or not all(t in TYPES or t in {"*", "python"} for t in tags)
            or not isinstance(refs, list)
            or not all(isinstance(s, str) and ":" in s for s in refs)
        ):
            raise ValueError("Invalid version, scope or evidence: " + path)
        pins = meta.get("source_blobs")
        if pins is not None and (
            not isinstance(pins, list) or len(pins) != len(refs)
            or not all(isinstance(oid, str) and re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", oid) for oid in pins)
        ):
            raise ValueError("Invalid source blob pins: " + path)
        results[key] = {
            **({"source_blobs": pins} if pins is not None else {}),
            "id": key,
            "status": status,
            "title": plain(title[2:]),
            "rule": plain(body),
            "version": version,
            "applies_to": tags,
            "sources": refs,
        }
    return results


def check(root, ref):
    from library import catalog
    from safety import safe_origin, safe_path, screen

    if git(root, "ls-tree", "--name-only", ref, "--", "work-documents", "work-draft"):
        raise ValueError("Raw work documents and unpublished drafts must not be committed.")
    data = read(root, ref, "state/manifest.json")
    settings = tomllib.loads(view(root, ref, "knowledge.toml"))
    validate_config(settings)
    references = catalog(root, ref)
    if set(settings.get("reference_sources", {})) - {item["source"] for item in references.values()}:
        raise ValueError("Import and review the referenced documents before enabling tracking.")
    for rule in rules(root, ref).values():
        screen(rule["title"] + "\n" + rule["rule"], rule["id"])
    for repo, info in data["projects"].items():
        if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_./-]*", repo) or ".." in repo.split("/"):
            raise ValueError("Invalid project identifier")
        if not re.fullmatch(r"[a-zA-Z0-9_./+-]+", info["branch"]):
            raise ValueError("Unsupported branch name")
        if not info["source"].startswith("local:"):
            safe_origin(info["source"], path=True)
        if not re.fullmatch(r"[a-f0-9]{40,64}", info["commit"]):
            raise ValueError("Invalid source commit")
        overview = info.get("evidence", {}).get("overview", {})
        if not isinstance(overview, dict) or set(overview) - {"owner", "summary"}:
            raise ValueError("Invalid project overview")
        for value in overview.values():
            if "README.md" not in info["files"] or not plain(value).isprintable() or len(value) > 180:
                raise ValueError("Expected a short, single-line README excerpt")
            screen(value, repo)
        for path, oid in {**info["files"], **info.get("evidence", {}).get("targets", {})}.items():
            if not safe_path(path) or not re.fullmatch(r"[a-f0-9]{40,64}", oid):
                raise ValueError("Unsafe path or invalid source object")

    pages = set(git(root, "ls-tree", "-r", "--name-only", ref, "--", "wiki").splitlines())
    for key, t in data["topics"].items():
        if "wiki/" + slug(key) + ".md" not in pages:
            raise ValueError("Missing authoritative topic: " + key)
        plain(t["title"])
        plain(t["summary"])
        if not t["sources"]:
            raise ValueError("Missing topic evidence: " + key)
        for src in t["sources"]:
            repo, path = src.split(":", 1)
            if path not in data["projects"][repo]["files"]:
                raise ValueError("Unknown source: " + src)
    return data
