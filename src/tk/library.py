"""Read signed-off snapshots and import selected Git documents as non-policy references."""

import datetime as dt
import hashlib
import json
import re
import subprocess
import tomllib
from collections import Counter
from pathlib import Path

from knowledge import dump, git, slug
from safety import safe_path, safe_text, screen

HISTORICAL = {"deprecated", "superseded", "rejected", "retired", "historical", "withdrawn", "expired"}
INACTIVE = {"Expired", "Historical", "Invalid review date"}
LEVELS = HISTORICAL | {"accepted", "proposed", "draft", "reference"}


def documents(repo, ref, directory):
    """Read ordinary files only, in one bounded Git process. Never follow symlinks."""
    raw = git(repo, "ls-tree", "-rz", ref, "--", directory)
    items = []
    for row in filter(None, raw.split("\0")):
        meta, name = row.split("\t", 1)
        mode, _, oid = meta.split()
        if mode in ("100644", "100755") and name.endswith(".md"):
            items.append((name, oid))
    if not items:
        return
    proc = subprocess.run(
        ["git", "-C", str(repo), "cat-file", "--batch"],
        input="".join(oid + "\n" for _, oid in items).encode(),
        capture_output=True,
        check=True,
        timeout=45,
    )
    pos = 0
    for name, oid in items:
        head, end = pos, proc.stdout.index(b"\n", pos)
        n = int(proc.stdout[head:end].split()[-1])
        yield name, proc.stdout[end + 1 : end + 1 + n].decode("utf-8")
        pos = end + n + 2


def parse(text):
    """Read only the known scalar fields of legacy Markdown headers; never evaluate YAML."""
    fields = {}
    if text.startswith(("---\n", "+++\n")) and f"\n{text[:3]}\n" in text[4:]:
        head, text = text[4:].split(f"\n{text[:3]}\n", 1)
        for line in head.splitlines():
            m = re.fullmatch(
                r"(title|id|status|version|date|owner|applies_to|reviewed|expires|knowledge_key|kind)\s*[:=]\s*(.*)",
                line,
            )
            if m:
                fields[m[1]] = m[2].strip().strip("'\x22")
    # Only a leading document header has authority. Embedded ADR examples are not metadata.
    head = text.strip().splitlines()
    if head and head[0].startswith("# "):
        intro = "\n".join(head[1:]).lstrip()
        status = re.match(r"(?i)^## status\s*\n\s*([a-z]+)\b", intro)
        if status:
            fields.setdefault("status", status[1].lower())
        if status:
            date = re.search(r"(?i)^## date\s*\n\s*(\d{4}-\d{2}-\d{2})\b", intro[:300], re.MULTILINE)
            if date:
                fields.setdefault("date", date[1])
        for line in intro.split("\n\n", 1)[0].splitlines():
            tag = re.fullmatch(r"\*\*(Date|Version):\*\*\s*([0-9.-]+)", line.strip())
            if tag:
                fields.setdefault(tag[1].lower(), tag[2])
    first = next((s[2:].strip() for s in text.splitlines() if s.startswith("# ")), "")
    return fields, first, text.strip()


def render_reference(label, name, revision, raw):
    meta, title, body = parse(screen(raw, name))
    if not body:
        raise ValueError("Empty document: " + name)
    status = meta.get("status", "reference").lower()
    if status not in LEVELS:
        status = "reference"
    title = meta.get("title") or title or Path(name).stem.replace("-", " ")
    title = re.sub(r"[^\w .,()/'&:+–—?-]", "", title).strip()[:140] or "Reference"
    kind = meta.get("kind", "decision" if "/adr/" in "/" + name else "reference")
    data = raw.encode("utf-8")
    fields = {
        "git_blob": hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest(),
        "title": title,
        "source": label,
        "document": name,
        "revision": revision,
        "blob": hashlib.sha256(raw.encode()).hexdigest(),
        "status": status,
        "version": re.sub(r"[^a-zA-Z0-9._-]", "", meta.get("version", ""))[:45],
        "kind": kind,
        "scope": meta.get("applies_to", ""),
        "date": re.sub(r"[^0-9-]", "", meta.get("reviewed", meta.get("date", "")))[:10],
        "expires": meta.get("expires", ""),
        "key": meta.get("knowledge_key", meta.get("id", "")),
    }
    # Do not export machine-local paths. Relative links are rendered as labels.
    body = re.sub(r"(?:/Users/|/home/)[^/\s]+/", "~/", body)
    if body.startswith("# "):
        body = body.partition("\n")[2].strip() or title
    header = "\n".join(f"{k} = {json.dumps(v, ensure_ascii=False)}" for k, v in fields.items())
    return f"+++\n{header}\n+++\n\n{safe_text(body)}\n"


def gather(repo, label, paths, branch=None):
    """Paths are literal project-relative files or folders; import committed text only."""
    slug(label)
    repo = Path(repo).resolve()
    if not (repo / ".git").exists() or Path(git(repo, "rev-parse", "--show-toplevel")).resolve() != repo:
        raise ValueError("Select the root of a Git checkout for " + label)
    if (
        not isinstance(paths, list)
        or not paths
        or not all(safe_path(f) and not f.startswith("-") and "*" not in f for f in paths)
    ):
        raise ValueError("Specify relative document or directory names, not globs or private paths.")
    if not branch:
        remote = subprocess.run(
            ["git", "-C", str(repo), "symbolic-ref", "-q", "refs/remotes/origin/HEAD"],
            capture_output=True,
            text=True,
            check=False,
        )
        refs = git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads").splitlines()
        branch = remote.stdout.strip() or next((b for b in ("main", "trunk", "master") if b in refs), None)
    if not branch or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9/._-]*", branch) or ".." in branch:
        raise ValueError("No source default; specify --branch")
    rev = git(repo, "rev-parse", "--verify", branch + "^{commit}")
    tree = {}
    for row in filter(None, git(repo, "ls-tree", "-rz", rev, "--", *paths).split("\0")):
        meta, name = row.split("\t", 1)
        mode, _, oid = meta.split()
        if mode in ("100644", "100755"):
            tree[name] = oid

    def read_blob(oid):
        if int(git(repo, "cat-file", "-s", oid)) > 524288:
            raise ValueError("Split oversized reference into smaller documents.")
        return subprocess.check_output(["git", "-C", str(repo), "cat-file", "blob", oid]).decode("utf-8")

    return select(label, paths, rev, tree, read_blob)


def select(label, paths, rev, tree, read_blob):
    """Use the same literal path selection for hosted and local Git trees."""
    slug(label)
    selected = {}
    if not isinstance(paths, list) or not paths:
        raise ValueError("Select at least one document or folder.")
    for path in paths:
        if not safe_path(path) or path.startswith("-") or "*" in path:
            raise ValueError("Use literal relative paths outside private folders.")
        names = [
            name
            for name in tree
            if (name == path or name.startswith(path + "/"))
            and safe_path(name)
            and name.lower().endswith((".md", ".rst", ".txt"))
            and Path(name).name.upper() not in ("AGENTS.MD", "CLAUDE.MD", "SKILL.MD")
        ]
        if not names:
            raise ValueError(f"No eligible committed documents under {path}")
        for name in sorted(names):
            key = re.sub("[^a-z0-9]+", "-", f"{label}-{Path(name).stem}".lower())[:58].strip("-")
            key = slug(key + "-" + hashlib.sha256((label + ":" + name).encode()).hexdigest()[:12])
            if key not in selected:
                selected[key] = render_reference(label, name, rev, read_blob(tree[name]))
    return selected


def catalog(root, ref):
    result = {}
    for name, text in documents(root, ref, "library"):
        key = slug(Path(name).stem)
        if name != f"library/{key}.md" or not text.startswith("+++\n"):
            raise ValueError("Malformed reference path or header: " + name)
        header, sep, body = text[4:].partition("\n+++\n")
        meta = tomllib.loads(header)
        if (
            not sep
            or not body.strip()
            or meta.get("status") not in LEVELS
            or not safe_path(meta["document"])
            or not re.fullmatch("[a-f0-9]{40,64}", meta["revision"])
            or not re.fullmatch("[a-f0-9]{64}", meta["blob"])
        ):
            raise ValueError(f"Invalid provenance: {name}")
        slug(meta["source"])
        if not re.fullmatch(r"[\w .,()/'&:+–—?-]+", meta["title"]):
            raise ValueError("Invalid title: " + name)
        screen(body, name, 2000000)
        result[key] = {**meta, "body": body.strip(), "id": key}
    return result


def flags(entries, days=180, today=None):
    """Only explicit keys or identical titles suggest overlap. Never resolve by majority."""
    today = today or dt.date.today()
    active = {k: r for k, r in entries.items() if r.get("status") not in HISTORICAL}
    grouped = Counter((r.get("key") or r["title"]).casefold() for r in active.values())
    issues = {}
    for k, r in entries.items():
        problems = []
        if r.get("status") in HISTORICAL:
            problems.append("Historical")
        if k in active and grouped[(r.get("key") or r["title"]).casefold()] > 1:
            problems.append("Compare sources")
        try:
            if r.get("expires") and dt.date.fromisoformat(r["expires"]) <= today:
                problems.append("Expired")
            if not r.get("date"):
                problems.append("Undated")
            elif (today - dt.date.fromisoformat(r["date"])).days > days:
                problems.append("Review age")
        except ValueError:
            problems.append("Invalid review date")
        # A synthesized page cannot turn one of its retired originals back into current advice.
        if r.get("primary"):
            for warnings in flags(r["primary"], days, today).values():
                problems.extend(w for w in warnings if w in INACTIVE and w not in problems)
        issues[k] = problems
    return issues


def refresh(cfg, refs):
    """Refresh explicitly imported paths only. New siblings never expand the audience."""
    from providers import Host

    opts = cfg["collection"]
    mapping = cfg.get("reference_sources", {})
    if not mapping:
        return {}
    host = Host(opts["provider"], "source")
    selected = {}
    for label, repo in sorted(mapping.items()):
        tracked = {key: r for key, r in refs.items() if r["source"] == label}
        if not tracked:
            raise ValueError("No imported paths for reference source: " + label)
        row = next(host.projects(opts["namespace"], allowed={repo}), None)
        if not row or row[0] != repo:
            raise ValueError("Reference repository no longer visible: " + repo)
        _, _, rev, endpoint = row
        tree = host.tree(endpoint, rev)
        for key, r in tracked.items():
            path = r["document"]
            oid = tree.get(path)
            if not oid:
                raise ValueError(
                    "Tracked reference moved or disappeared; review explicitly: " + repo + ":" + path
                )
            if oid == r.get("git_blob"):
                continue
            body = host.blob(endpoint, oid, opts.get("max_file_bytes", 524288))
            if hashlib.sha256(body.encode()).hexdigest() != r["blob"]:
                selected[key] = render_reference(label, path, rev, body)
    return selected


def stage(root, base, selected, submit=False):
    import hub

    base = git(root, "rev-parse", "--verify", base + "^{commit}")
    existing = catalog(root, base)
    changes = {
        k: v
        for k, v in selected.items()
        if k not in existing or tomllib.loads(v[4:].split("\n+++\n", 1)[0])["blob"] != existing[k]["blob"]
    }
    if not changes:
        return "No reference changes."
    fingerprint = hashlib.sha256(json.dumps([base, changes], sort_keys=True).encode()).hexdigest()[:12]

    def write(scratch):
        for k, body in changes.items():
            dump(scratch / "library" / (slug(k) + ".md"), body)

    return hub.branch(
        root,
        base,
        "import/" + fingerprint,
        f"Import {len(changes)} source references for review",
        write,
        submit,
    )


def mark_lines(text, first=1):
    """Anchor each line of already screened text; first is the source line number of its first line."""
    out, marks, fence = [], [], False
    for n, line in enumerate(text.split("\n"), first):
        bare = line.strip()
        if bare.startswith(("```", "&#126;&#126;&#126;")):
            fence = not fence
        elif (
            bare
            and not fence
            and not bare.startswith("|")
            and not line.startswith(("    ", "\t"))
            and not re.fullmatch(r"([-*_=])\1{2,}", bare.replace(" ", ""))
        ):
            line += f' <a id="l{n}"></a>'
            marks.append(n)
        out.append(line)
    return "\n".join(out).strip("\n"), marks


def landing(marks, location):
    """The anchor for a citation locator such as "line 12": that line or the nearest one above."""
    found = re.fullmatch(r"line (\d+)", location.strip())
    if not found:
        return ""
    before = [m for m in marks if m <= int(found[1])]
    return f"#l{before[-1]}" if before else ""
