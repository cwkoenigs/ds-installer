"""Read committed documentation only. The local adapter never checks out or runs a project."""

import os
import posixpath
import re
import subprocess
import textwrap

from knowledge import git
from library import parse
from providers import Host
from safety import safe_path, safe_text, screen


def local_projects(directory, branches, allowed=None):
    for p in sorted(directory.iterdir()):
        if allowed and p.name not in allowed:
            continue
        if not (p / ".git").exists() or p.is_symlink() or p.name.startswith("."):
            continue
        refs = git(p, "for-each-ref", "--format=%(refname:short)", "refs/heads", "refs/remotes").splitlines()
        sym = subprocess.run(
            ["git", "-C", str(p), "symbolic-ref", "--short", "-q", "refs/remotes/origin/HEAD"],
            check=False,
            capture_output=True,
            text=True,
        )
        branch = (
            branches.get(p.name)
            or sym.stdout.strip()
            or next((b for b in ["main", "trunk", "master"] if b in refs), None)
        )
        if not branch or branch not in refs:
            raise ValueError(f"Set collection.branches for {p.name}: no clear default branch")
        yield p.name, branch, git(p, "rev-parse", "--verify", branch + "^{commit}"), p


def local_tree(repo, sha):
    rows = git(
        repo, "ls-tree", "-rz", sha, "--", "README.md", "docs", "standards.json", "src", "tests", "app.py"
    ).split("\0")
    result = {}
    for entry in filter(None, rows):
        meta, path = entry.split("\t", 1)
        mode, _kind, oid = meta.split()
        if mode in ("100644", "100755"):
            result[path] = oid
    return result


def include(path):
    if not safe_path(path):
        return False
    parts = path.split("/")
    return (path == "README.md" or (path.startswith("docs/") and path.endswith((".md", ".rst")))) and not any(
        v.startswith(".") or v.lower() in {"communications", "drafts", "rendered", "private"} for v in parts
    )


def overview(readme):
    """Keep one introductory paragraph and an explicit owner; don't infer ownership from Git."""
    meta, _, body = parse(readme)
    result = {}
    owner = meta.get("owner", "")
    intro = re.sub(r"^# [^\n]*(?:\n|$)", "", body).strip()
    intro = re.split(r"(?m)^ {0,3}(?:#|```|~~~)", intro, maxsplit=1)[0]
    for paragraph in re.split(r"\n\s*\n", intro):
        prose = []
        for line in paragraph.splitlines():
            match = re.fullmatch(r"(?i)(?:\*\*)?owner:(?:\*\*)?\s*(.+)", line.strip())
            if match:
                owner = owner or match[1].strip()
            elif line and not line.startswith((" ", "-", "!", "[", "<", "|", "* ", ">")):
                prose.append(line)
        if prose and "summary" not in result:
            summary = textwrap.shorten(safe_text(" ".join(prose)), 180, placeholder="…")
            if summary and summary.isprintable():
                result["summary"] = summary
    if owner and owner.isprintable() and len(owner) <= 100:
        result["owner"] = safe_text(owner)
    return result


def project_evidence(docs, tree):
    """Index guide excerpts plus names and Git IDs, never implementation or test bodies."""
    targets = {}
    passages = []
    for path, text in sorted(docs.items()):
        # The generated footer refers back to this wiki; never cite it as independent evidence.
        text = text.partition("\n## Team knowledge")[0]
        for target in re.findall(r"(?<!!)\[[^\]\n]*\]\(([^)\n#?]+)(?:#[^)\n]*)?\)", text):
            dest = posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
            if (
                dest in tree
                and (dest.startswith(("src/", "tests/")) or dest == "app.py")
                and re.fullmatch(r"[a-zA-Z0-9_./-]+\.(py|sql|js|ts|tsx|r|R)", dest)
                and not any(
                    x.startswith(".") or x.lower() in {"private", "drafts", "rendered", "communications"}
                    for x in dest.split("/")
                )
            ):
                targets[dest] = tree[dest]
        if path != "docs/wiki.md":
            continue
        # Retain small, attributable passages, not an entire project guide or a generated task list.
        for section in re.split(r"(?m)^## ", text)[1:]:
            title, _, rest = section.partition("\n")
            if title.strip().lower() in {"next task", "team knowledge", "record a lesson"}:
                continue
            for block in re.split(r"\n\s*\n", rest.strip()):
                if block.startswith(("#", "- ", "* ", "```", "~~~", "|", "<", "[", "!")):
                    continue
                line = " ".join(re.sub(r"\[([^\]\n]*)\]\([^)]*\)", r"\1", block).split())
                if line and len(line) <= 600 and not re.search(r"[<>]|\{[{%]|--8<--", line):
                    passages.append(safe_text(line))
                    break
            if len(passages) == 3:
                break
    return {"passages": passages, "targets": targets, "overview": overview(docs.get("README.md", ""))}


def scan(config, root, old):
    opts = config["collection"]
    provider = opts["provider"]
    host = None if provider == "local" else Host(provider, "source")
    projects, changed = {}, {}
    skip = set(opts.get("exclude", [])) | {
        os.getenv("KNOWLEDGE_REPO", ""),
        config.get("knowledge", {}).get("repository", ""),
    }
    mapped = set(config.get("reference_sources", {}).values())
    skip.update(mapped)
    allowed = set(opts.get("repositories", []))
    if host:
        if not allowed and not opts.get("discover"):
            if mapped and not old:
                return {}, {}
            raise ValueError("No sources selected. Set collection.repositories or explicitly enable discover.")
        if allowed.intersection(skip):
            raise ValueError("A registered source is excluded or is the knowledge repository itself.")
        rows = host.projects(opts["namespace"], opts.get("kind", "org"), allowed, skip)
    else:
        folder = (root / opts["directory"]).resolve()
        if not folder.exists() and opts["directory"] == ".sources" and not old and not allowed:
            return {}, {}
        rows = local_projects(folder, opts.get("branches", {}), allowed)
    for name, branch, head, ref in rows:
        if not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_./-]*", name) or ".." in name.split("/"):
            raise ValueError("Unsupported repository name.")
        if name in skip or (allowed and name not in allowed):
            continue
        if not host and ref.resolve() == root.resolve():
            continue
        if not re.fullmatch(r"[a-zA-Z0-9_./+-]+", branch):
            raise ValueError("Unsupported default branch in " + name)
        source = host.home + "/" + name if host else "local:" + name
        prev = old.get(name, {})
        if prev and prev.get("source") != source:
            raise ValueError("Separate knowledge repositories are required for different source scopes.")
        if prev.get("commit") == head and "overview" in prev.get("evidence", {}):
            projects[name] = dict(prev, branch=branch)
            continue
        tree = host.tree(ref, head) if host else local_tree(ref, head)
        files = {k: v for k, v in tree.items() if include(k)}
        projects[name] = {"branch": branch, "commit": head, "files": files, "source": source}
        # The receipt is a filename signal only. Never read or send its contents.
        if "standards.json" in tree:
            projects[name]["starter"] = True
        last = prev.get("files", {})
        docs = {}
        for path in sorted(last.keys() | files.keys()):
            modified = files.get(path) != last.get(path)
            if not modified and path not in ("docs/wiki.md", "README.md"):
                continue
            text = None
            if path in files:
                limit = opts.get("max_file_bytes", 524288)
                if host:
                    text = host.blob(ref, files[path], limit)
                else:
                    if int(git(ref, "cat-file", "-s", files[path])) > limit:
                        raise ValueError("Over the document size limit: " + name + ":" + path)
                    text = git(ref, "cat-file", "blob", files[path])
                screen(text, name + ":" + path, limit)
                if path in ("docs/wiki.md", "README.md"):
                    docs[path] = text
            if modified:
                changed[name + ":" + path] = text
        projects[name]["evidence"] = project_evidence(docs, tree)
    absent = (old.keys() | allowed) - projects.keys()
    if absent:
        raise ValueError(
            "Repositories no longer visible; review access or retire explicitly: " + ", ".join(sorted(absent))
        )
    return projects, changed
