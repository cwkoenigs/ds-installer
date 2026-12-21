"""Check local evidence and render the private Zensical draft preview."""

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import health
import knowledge as k
import library
import portal
from safety import safe_text, screen

INPUT = "work-documents"
DRAFT = "work-draft"
TYPES = {
    ".md",
    ".txt",
    ".rst",
    ".pdf",
    ".docx",
    ".pptx",
    ".xlsx",
    ".csv",
    ".tsv",
    ".rtf",
    ".html",
    ".htm",
    ".odt",
    ".ods",
    ".odp",
    ".png",
    ".jpg",
    ".jpeg",
    ".tiff",
}
KINDS = {"project": "Projects", "practice": "Practices", "decision": "Decisions", "question": "Open questions"}
CITE = re.compile(r"\[(D[a-f0-9]{12}): ([^\[\]\n,]{1,110}), ([^\[\]\n]{1,110})\]")
START = """Read WORK-SEED.md in this folder and follow it.
Use only work-documents/ as evidence. Write cited drafts in
work-draft/, check them, and show me the local preview.
Stop for human review. Do not stage, commit, publish, or change source files."""


RECEIPT = ".tk-source.json"
DECISION_RECORD = re.compile(r"(?i)(?:^|/)(?:adrs?|decisions?)/|(?:^|/)(?:adr[-_]?)?\d{3,4}[-_](?!\d{2}[-_])[^/]+$")  # 0007-name, not 2026-10-21-name


def projects(root, sources):
    """Each ingested repository is a project: its README is the home page, its docs are the evidence."""
    found = {}
    for ident, name in sources.items():
        folder, _, rel = name.partition("/")
        if not rel:
            continue
        if folder not in found:
            try:
                receipt = json.loads((root / INPUT / folder / RECEIPT).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                receipt = {}
            found[folder] = (
                {
                    "name": re.sub(r"-[0-9a-f]{12}$", "", folder),
                    "revision": str(receipt.get("revision", "")),
                    "branch": str(receipt.get("branch", "")),
                    "readme": None,
                    "folder": folder,
                    "title": re.sub(r"-[0-9a-f]{12}$", "", folder),
                    "docs": [],
                }
                if isinstance(receipt, dict) and receipt.get("kind") == "repository"
                else None
            )
        row = found[folder]
        if row is None:
            continue
        path = root / INPUT / name
        if rel == "README.md":
            row["readme"] = ident
            row["title"] = heading(path) or row["name"]
        else:
            record = bool(DECISION_RECORD.search(rel)) and "template" not in Path(rel).name.lower()
            row["docs"].append((ident, rel, record, heading(path) or rel))
    return {folder: row for folder, row in found.items() if row}


def heading(path):
    """A document's own title: its first Markdown heading, if it has one near the top."""
    try:
        with path.open(encoding="utf-8-sig", errors="replace") as f:
            for _, line in zip(range(20), f):
                if line.startswith("# ") and line[2:].strip():
                    return re.sub(r"^(?:ADR[\s-]*)?\d+[.:]?\s+", "", line[2:].strip())[:120]
    except OSError:
        pass
    return None


def owners(pages, sources, projects):
    """A drafted page belongs to a project when every claim cites that project's documents."""
    found = {}
    for key, row in pages.items():
        folders = {sources[i].partition("/")[0] for i in row["ids"]}
        if len(folders) == 1 and next(iter(folders)) in projects:
            found[key] = next(iter(folders))
    return found


def tag(rendered, project, home=False, ident=None, start=None, role=None):
    """Name the page's project in its library header so the published site can link them.

    A project's own README or document also records its source ID, the source line its body
    starts on, and its role, so citations on the published site can open the cited line.
    """
    extra = f"project = {json.dumps(project)}\n" + ("home = true\n" if home else "")
    if ident:
        extra += f"ident = {json.dumps(ident)}\nline = {int(start)}\n"
    if role:
        extra += f"role = {json.dumps(role)}\n"
    return rendered.replace("+++\n", "+++\n" + extra, 1)


def homes(projects):
    """READMEs are shown whole as project homes, so they need no drafted page to count as covered."""
    return {row["readme"] for row in projects.values() if row["readme"]}


def prepare(root):
    for name in (INPUT, DRAFT, ".sites"):
        folder = root / name
        if folder.is_symlink():
            raise ValueError("Use a real local folder for " + name)
        folder.mkdir(mode=0o700, exist_ok=True)


def files(root):
    for name in (INPUT, DRAFT):
        folder = root / name
        if folder.is_symlink():
            raise ValueError("Linked folders are not supported.")
        for f in sorted(folder.rglob("*")):
            parts = f.relative_to(folder).parts
            if any(p.startswith((".", "~$")) for p in parts):
                continue
            if f.is_symlink() or not f.is_dir():
                yield name, f


def stamp(root):
    # Rehash documents only when an input, draft or instruction changes.
    entries = []
    for f in [
        k.CODE / "web/draft.js",
        k.CODE / "web/style.css",
        k.CODE / "web/zensical.toml",
        *(f for _, f in files(root)),
    ]:
        st = f.lstat()
        entries.append((str(f), st.st_size, st.st_mtime_ns, st.st_ctime_ns))
    return hashlib.sha256(json.dumps(entries).encode()).hexdigest()


def inventory(root):
    sources, skipped = {}, []
    for folder, f in files(root):
        if folder != INPUT:
            continue
        name = f.relative_to(root / INPUT).as_posix()
        if f.is_symlink() or not f.is_file() or f.suffix.lower() not in TYPES or not f.stat().st_size:
            skipped.append(name)
            continue
        with f.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        key = "D" + hashlib.sha256((name + "\0" + digest).encode()).hexdigest()[:12]
        if key in sources:
            raise ValueError("Ambiguous document ID; rename a source.")
        sources[key] = name
    return sources, skipped


def page(f, sources):
    k.slug(f.stem)
    k.slug("work-" + f.stem)
    if f.stat().st_size > 524288:
        raise ValueError("Split this oversized draft.")
    raw = screen(f.read_text(encoding="utf-8"), "draft").strip()
    title, _, rest = raw.partition("\n")
    kind, _, body = rest.lstrip().partition("\n")
    kind = kind.removeprefix("Kind: ").strip().lower() if kind.startswith("Kind: ") else ""
    if not re.fullmatch(r"# [\w .,()/'&:+–—?-]{1,140}", title) or kind not in KINDS:
        raise ValueError("Start with # Title and Kind: project, practice, decision or question.")
    if re.search(r"(?i)(?:https?://|/Users/|/home/|[a-z]:[\\/]|work-documents/|<|>|\]\(|```|~~~)", raw):
        raise ValueError("Remove links, file paths, markup and code blocks.")
    used = set()
    for n, line in enumerate(body.splitlines(), 3):
        if not line.strip() or (line.startswith("## ") and "[" not in line and "]" not in line):
            continue
        citations = CITE.findall(line)
        if not citations or "[" in CITE.sub("", line) or "]" in CITE.sub("", line):
            raise ValueError(f"Line {n} needs [ID: document title, specific locator].")
        for key, label, location in citations:
            if key not in sources:
                raise ValueError(f"Line {n}: source changed or missing. Check the new document before revising this page.")
            if not label.strip() or not location.strip():
                raise ValueError(f"Line {n}: missing source title or locator.")
            used.add(key)
    if not used:
        raise ValueError("No cited content.")
    return {"title": title[2:], "kind": kind, "body": body.strip(), "ids": sorted(used)}


def review(root):
    sources, skipped = inventory(root)
    pages, issues = {}, []
    for folder, f in files(root):
        if folder != DRAFT:
            continue
        if f.is_symlink() or not f.is_file() or f.suffix != ".md" or f.parent != root / DRAFT:
            issues.append("Only top-level Markdown drafts are allowed. Check work-draft/.")
            continue
        try:
            pages[f.stem] = page(f, sources)
        except (UnicodeError, ValueError) as e:
            issues.append(f"{f.name}: {e}")
    used = {key for row in pages.values() for key in row["ids"]}
    found = projects(root, sources)
    token = hashlib.sha256(json.dumps([sorted(sources), pages], sort_keys=True).encode()).hexdigest()[:16]
    return {
        "pages": pages,
        "sources": sources,
        "skipped": skipped,
        "issues": issues,
        "uncited": sorted(sources.keys() - used - homes(found)),
        "projects": found,
        "review": token if pages and not issues else None,
    }


def stage(root, token):
    snapshot = review(root)
    if not token or token != snapshot["review"]:
        raise ValueError("The draft or its evidence changed, is incomplete or has errors. Review it again.")
    selected = {}
    base = k.published(root)
    existing = library.catalog(root, base)
    found, sources = snapshot["projects"], snapshot["sources"]
    owner = owners(snapshot["pages"], sources, found)

    def claim(key, document):
        match = existing.get(key)
        if match and (match["source"] != "work-documents" or match["document"] != document):
            raise ValueError("A different source already uses this ID: " + key)

    for slug, row in snapshot["pages"].items():
        claim("work-" + slug, slug + ".md")
        text = f'+++\nstatus = "reference"\nkind = "{row["kind"]}"\n+++\n# {row["title"]}\n\n{row["body"]}'
        digest = hashlib.sha256("\n".join(row["ids"]).encode()).hexdigest()
        page = library.render_reference("work-documents", slug + ".md", digest, text)
        if slug in owner:
            page = tag(page, found[owner[slug]]["name"])
        selected[k.slug("work-" + slug)] = page
    # Each project's own README is published whole as its home page, beside the pages drafted from it,
    # and its documents (ADRs, runbooks, notes) are published whole too, so citations can open them.
    for folder, project in found.items():
        def revision(raw):
            if re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", project["revision"]):
                return project["revision"]
            return hashlib.sha256(raw.encode()).hexdigest()

        if project["readme"]:
            document = project["name"] + "/README.md"
            key = k.slug("work-project-" + project["name"])
            claim(key, document)
            raw = (root / INPUT / sources[project["readme"]]).read_text(encoding="utf-8-sig", errors="replace")
            readme, start = publishable(raw)
            if not readme.strip():
                readme, start = "The README is empty.", 1
            text = f'+++\nstatus = "reference"\nkind = "project"\n+++\n# {project["title"]}\n\n{readme}'
            page = library.render_reference("work-documents", document, revision(raw), text)
            selected[key] = tag(page, project["name"], True, project["readme"], start)
        for ident, rel, record, title in project["docs"]:
            key = library_key(project, rel)
            document = f"{project['name']}/{rel}"
            claim(key, document)
            raw = (root / INPUT / sources[ident]).read_text(encoding="utf-8-sig", errors="replace")
            body, start = publishable(raw)
            if not body.strip():
                continue
            text = f'+++\nstatus = "reference"\nkind = "document"\n+++\n# {title}\n\n{body}'
            page = library.render_reference("work-documents", document, revision(raw), text)
            role = "decision record" if record else "document"
            selected[key] = tag(page, project["name"], False, ident, start, role)
    return library.stage(root, base, selected)


def display(text):
    # Simple text even for filenames containing Markdown delimiters.
    return safe_text(" ".join(text.split())).replace("`", "&#96;").replace("|", "&#124;")


def source_name(name):
    """Drop managed directory fingerprints, but retain repository and document context."""
    first, sep, rest = name.partition("/")
    if sep and re.fullmatch(r".+-[0-9a-f]{12}", first):
        return first[:-13] + "/" + rest if "/" in rest or rest == "README.md" else rest
    return name


def anchored(raw, drop_title=False):
    """Screened text with an anchor on each line a citation can name, so links land on the line.

    Returns the text and the anchored line numbers. Line numbers match the source file.
    """
    lines = raw.replace("\r\n", "\n").split("\n")
    if drop_title:
        first = next((n for n, line in enumerate(lines) if line.strip()), None)
        if first is not None and lines[first].startswith("# "):
            lines[first] = ""
    lines = ["#" + line if line.startswith("# ") else line for line in lines]
    return library.mark_lines(safe_text("\n".join(lines), strip=False))


def publishable(raw):
    """Document text for a library page: title line blanked, top headings demoted, line count kept.

    Returns the text and the source line number its stripped body starts on.
    """
    lines = raw.replace("\r\n", "\n").split("\n")
    first = next((n for n, line in enumerate(lines) if line.strip()), None)
    if first is not None and lines[first].startswith("# "):
        lines[first] = ""
    lines = ["#" + line if line.startswith("# ") else line for line in lines]
    start = next((n for n, line in enumerate(lines) if line.strip()), 0)
    return "\n".join(lines), start + 1


def library_key(project, rel):
    stem = re.sub(r"[^a-z0-9]+", "-", Path(rel).stem.lower()).strip("-")[:34]
    name = re.sub(r"[^a-z0-9]+", "-", project["name"].lower()).strip("-")[:20]
    return k.slug(f"work-doc-{name}-{stem}-{hashlib.sha256(rel.encode()).hexdigest()[:6]}".replace("--", "-"))


def document_path(folder, rel):
    return f"project/{folder}/" + re.sub(r"(?i)\.(md|markdown|rst|txt)$", "", rel) + ".md"


def project_home(root, project, sources, pages, mine):
    """The project's own README is the home page; its documents and drafted pages follow."""
    origin = " at ".join(display(x) for x in (project["branch"], project["revision"][:12]) if x)
    lines = [
        f"# {display(project['title'])}",
        f"**Project home** · repository {display(project['name'])}"
        f"{' · ' + origin if origin else ''} · [Back to overview](../index.md)",
    ]
    marks = []
    if project["readme"]:
        readme = (root / INPUT / sources[project["readme"]]).read_text(encoding="utf-8-sig", errors="replace")
        text, marks = anchored(readme, drop_title=True)
        lines.append(text or "The README is empty.")
    else:
        lines.append("This repository has no README.md. Its documents are listed below.")
    linked = set()
    for section, records in (("Decision records", True), ("Documents", False)):
        rows = []
        for ident, rel, record, title in project["docs"]:
            if record != records:
                continue
            drafted = [x for x in mine if ident in pages[x]["ids"]]
            linked.update(drafted)
            rows.append(
                f"- [{display(title)}](../{document_path(project['folder'], rel)}) · {display(rel)} → "
                + (" · ".join(f"[{pages[x]['title']}](../draft/{x}.md)" for x in drafted) or "not yet drafted")
            )
        if rows:
            lines += ["## " + section, "\n".join(rows)]
    rest = [f"- [{pages[x]['title']}](../draft/{x}.md)" for x in mine if x not in linked]
    if rest:
        lines += ["## Other drafted pages", "\n".join(rest)]
    return "\n\n".join(lines) + "\n", marks


def document_page(root, project, ident, rel, record, title, sources, pages, mine):
    """One of the project's own documents, whole, with line anchors for the citations."""
    path = document_path(project["folder"], rel)
    up = "../" * path.count("/")
    raw = (root / INPUT / sources[ident]).read_text(encoding="utf-8-sig", errors="replace")
    text, marks = anchored(raw, drop_title=raw.lstrip().startswith("# "))
    drafted = [x for x in mine if ident in pages[x]["ids"]]
    lines = [
        f"# {display(title)}",
        f"**{'Decision record' if record else 'Document'}** · {display(rel)} · "
        f"[{display(project['title'])} home]({up}project/{project['folder']}.md)"
        + (" · Drafted as " + " · ".join(f"[{pages[x]['title']}]({up}draft/{x}.md)" for x in drafted) if drafted else ""),
        text or "This document is empty.",
    ]
    return path, "\n\n".join(lines) + "\n", marks


def build(root, output, revision):
    data = review(root)
    pages, sources = data["pages"], data["sources"]
    count = len(sources)
    pending = len(data["uncited"])
    action = (
        f'<div id="draft-action" data-stamp="{revision}" data-count="{pending}">'
        'Checking for Cortex Code, Codex and Claude Code…</div>'
    )
    intro = [
        "# Draft wiki",
        "Review what your team has learned before sharing it. Nothing here is published.",
    ]
    if data["skipped"]:
        intro.append(f"{len(data['skipped'])} skipped inputs. [Check exclusions](sources.md#skipped).")
    if data["issues"]:
        intro += ["## Needs correction", "\n".join("- " + display(x) for x in data["issues"])]
    if not count:
        intro += [
            "## Add your first source",
            "In a second Terminal tab, run `tk ingest`. Drag in documents or a folder; the draft appears here when it finishes. Refresh this page.",
        ]
    else:
        summary = f"{count} source{'s' if count != 1 else ''}"
        if pages:
            summary = f"{len(pages)} draft page{'s' if len(pages) != 1 else ''} · {count-pending} of {summary} cited"
        intro.append(f"[Review {summary}](sources.md)" if not pages else f"[{summary}](sources.md)")
        if not pages and count <= 6:
            intro.append("\n".join(
                f"- [{display(source_name(name))}](sources.md#{ident.lower()})"
                for ident, name in sources.items()
            ))
        if pending:
            intro += ["## Draft from new sources" if pages else "## Create your first draft", action]
        elif pages:
            intro.append("Open a page below and follow its citations to check each claim.")
    nav = [{"Draft wiki": "index.md"}]
    with tempfile.TemporaryDirectory(dir=output.parent) as td:
        tmp = Path(td)
        docs = tmp / "docs"
        (docs / "static").mkdir(parents=True)
        for asset in ("style.css", "draft.js"):
            shutil.copyfile(k.CODE / "web" / asset, docs / "static" / asset)
        found = data["projects"]
        owner = owners(pages, sources, found)
        # The project's own README and documents are pages too; citations land on the cited line.
        target, group, listing = {}, [], []
        for folder, project in sorted(found.items(), key=lambda item: item[1]["title"].lower()):
            home = f"project/{folder}.md"
            mine = [key for key in pages if owner.get(key) == folder]
            text, marks = project_home(root, project, sources, pages, mine)
            k.dump(docs / home, text)
            if project["readme"]:
                target[project["readme"]] = (home, marks)
            entries = {True: [], False: []}
            for ident, rel, record, title in project["docs"]:
                path, text, marks = document_page(root, project, ident, rel, record, title, sources, pages, mine)
                k.dump(docs / path, text)
                target[ident] = (path, marks)
                entries[record].append({title: path})
            section = [{"Home": home}]
            section += [{"Decision records": entries[True]}] if entries[True] else []
            section += [{"Documents": entries[False]}] if entries[False] else []
            section += [{"Drafted pages": [{pages[x]["title"]: f"draft/{x}.md"} for x in mine]}] if mine else []
            group.append({project["title"]: section})
            records = sum(1 for doc in project["docs"] if doc[2])
            others = len(project["docs"]) - records
            parts = ["README"] if project["readme"] else []
            parts += [f"{n} {word}{'s' if n != 1 else ''}" for n, word in
                      ((records, "decision record"), (others, "other document"), (len(mine), "drafted page")) if n]
            listing.append(f"- [{display(project['title'])}]({home}) · " + " · ".join(parts))
        for key, row in pages.items():
            text = safe_text(row["body"])
            for match in CITE.finditer(row["body"]):
                ident, doc, loc = match.groups()
                link = f"../{target[ident][0]}{library.landing(target[ident][1], loc)}" if ident in target else (
                    f"../sources.md#{ident.lower()}"
                )
                text = text.replace(safe_text(match[0]), f"[{display(doc)}, {display(loc)}]({link})")
            back = (
                f"[{display(found[owner[key]]['title'])} home](../project/{owner[key]}.md)"
                if key in owner
                else "[Back to overview](../index.md)"
            )
            k.dump(docs / f"draft/{key}.md", f"# {row['title']}\n\n**Draft · {row['kind']}** · {back}\n\n{text}\n")
        for kind, label in KINDS.items():
            loose = [{row["title"]: f"draft/{key}.md"} for key, row in pages.items() if row["kind"] == kind and key not in owner]
            if kind == "project":
                group += loose
                listing += [f"- [{title}]({path})" for item in loose for title, path in item.items()]
                loose = group
                lines = listing
            else:
                lines = [f"- [{title}]({path})" for item in loose for title, path in item.items()]
            if loose:
                nav.append({label: loose})
                intro += ["## " + label, "\n".join(lines)]
        nav.append({"Check sources": "sources.md"})
        if data["review"]:
            intro += [
                "## Before sharing",
                "Check that each cited passage supports the summary. Only a person can approve it for sharing.",
                "After human review, maintainers can run `tk preview --check` for the next step. Nothing is pushed.",
            ]
        register = [
            "# Check sources",
            "Select a draft below to review its citations. The source files stay out of the published wiki."
            if pages else "These are the files available for drafting. The originals stay out of the published wiki.",
        ]
        if pending:
            register.append(action)
        for ident, name in sources.items():
            path = Path(source_name(name))
            # Keep the existing deep link for citations, not the ID as a visible title.
            register.append(f"## {display(path.name)} {{ #{ident.lower()} }}")
            if path.parent != Path("."):
                register.append("From " + display(path.parent.as_posix()))
            uses = [f"[{p['title']}](draft/{slug}.md)" for slug, p in pages.items() if ident in p["ids"]]
            register.append("Cited in: " + " · ".join(uses) if uses else "Not yet cited")
        if not sources:
            register += ["No eligible documents yet. Add work documents and refresh."]
        if data["skipped"]:
            register += [
                "## Skipped",
                "Empty, unsupported or linked files were not used.",
                "\n".join("- File: " + display(x) for x in data["skipped"]),
            ]
        k.dump(docs / "index.md", "\n\n".join(intro) + "\n")
        k.dump(docs / "sources.md", "\n\n".join(register) + "\n")
        cfg = (k.CODE / "web/zensical.toml").read_text().replace("# RUN_NAVIGATION", "nav = " + portal.toml(nav))
        cfg = (
            cfg.replace("static/site.js", "static/draft.js")
            .replace("Team knowledge", "Work draft")
            .replace("Published from Git", "Local preview only")
        )
        k.dump(tmp / "zensical.toml", cfg)
        portal.compile_site(tmp)
        health.install(tmp / "site", output, revision, True, preview=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["inventory", "check", "stage"])
    parser.add_argument("review_id", nargs="?")
    args = parser.parse_args()
    try:
        prepare(k.ROOT)
        if args.action == "inventory":
            sources, skipped = inventory(k.ROOT)
            print(json.dumps({"documents": sources, "skipped": skipped}, ensure_ascii=False, indent=2))
        elif args.action == "check":
            result = review(k.ROOT)
            result["pages"] = list(result["pages"])
            print(json.dumps(result, ensure_ascii=False, indent=2))
            if not result["review"]:
                sys.exit(1)
        else:
            print(stage(k.ROOT, args.review_id))
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        parser.error(str(e))
