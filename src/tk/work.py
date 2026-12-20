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
    token = hashlib.sha256(json.dumps([sorted(sources), pages], sort_keys=True).encode()).hexdigest()[:16]
    return {
        "pages": pages,
        "sources": sources,
        "skipped": skipped,
        "issues": issues,
        "uncited": sorted(sources.keys() - used),
        "review": token if pages and not issues else None,
    }


def stage(root, token):
    snapshot = review(root)
    if not token or token != snapshot["review"]:
        raise ValueError("The draft or its evidence changed, is incomplete or has errors. Review it again.")
    selected = {}
    base = k.published(root)
    existing = library.catalog(root, base)
    for slug, row in snapshot["pages"].items():
        match = existing.get("work-" + slug)
        if match and (match["source"] != "work-documents" or match["document"] != slug + ".md"):
            raise ValueError("A different source already uses this ID: " + slug)
        text = f'+++\nstatus = "reference"\nkind = "{row["kind"]}"\n+++\n# {row["title"]}\n\n{row["body"]}'
        digest = hashlib.sha256("\n".join(row["ids"]).encode()).hexdigest()
        selected[k.slug("work-" + slug)] = library.render_reference(
            "work-documents", slug + ".md", digest, text
        )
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
        for kind, label in KINDS.items():
            group = []
            for key, row in pages.items():
                if row["kind"] != kind:
                    continue
                path = f"draft/{key}.md"
                group.append({row["title"]: path})
                text = safe_text(row["body"])
                for match in CITE.finditer(row["body"]):
                    ident, doc, loc = match.groups()
                    text = text.replace(
                        safe_text(match[0]), f"[{display(doc)}, {display(loc)}](../sources.md#{ident.lower()})"
                    )
                k.dump(
                    docs / path,
                    f"# {row['title']}\n\n**Draft · {kind}** · [Back to overview](../index.md)\n\n{text}\n",
                )
            if group:
                nav.append({label: group})
                intro += [
                    "## " + label,
                    "\n".join(f"- [{title}]({path})" for item in group for title, path in item.items()),
                ]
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
