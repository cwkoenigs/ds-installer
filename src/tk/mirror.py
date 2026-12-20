"""Show each ingested repository as it is: its README first, its documents beside it.

The project's own files are the content. Nothing here is drafted, reviewed or accepted.
"""

import hashlib
import posixpath
import re
from pathlib import Path
from urllib.parse import quote

import work
from safety import safe_text

FOLDERS = {"adr": "Decision records", "adrs": "Decision records", "decisions": "Decision records"}
LINK = re.compile(r"(!?)\[([^\]\n]*)\]\(([^)\n]*)\)")
FENCE = ("```", "~~~", "&#126;&#126;&#126;")


def stamp(root):
    """Changes when a repository is ingested or refreshed, so an open wiki rebuilds."""
    folder = root / work.INPUT
    if folder.is_symlink() or not folder.is_dir():
        return ""
    rows = sorted((p.parent.name, p.stat().st_mtime_ns) for p in folder.glob("*/" + work.RECEIPT))
    return hashlib.sha256(repr(rows).encode()).hexdigest()[:16]


def page(rel):
    """Keep the repository's layout so its own relative links keep working."""
    if rel == "README.md":
        return "index.md"
    return re.sub(r"(?i)\.(markdown|rst|txt)$", ".md", rel)


def render(raw, rel, files):
    """A document's Markdown, screened, with its links to the project's other documents kept.

    The title line is dropped (the page supplies it), other top headings move down one level,
    and each prose line gets an anchor named for its source line number.
    """
    if not rel.lower().endswith((".md", ".markdown")):
        return "```text\n" + raw.replace("```", "'''").strip("\n") + "\n```", []
    links, kept, fence = [], [], False

    def keep(match):
        image, label, target = match.groups()
        path = target.strip().partition("#")[0].partition(" ")[0]
        if image or not path or path.startswith("/") or re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", path):
            return match[0]
        dest = posixpath.normpath(posixpath.join(posixpath.dirname(rel), path))
        if dest not in files:
            return match[0]
        url = posixpath.relpath(page(dest), posixpath.dirname(page(rel)) or ".")
        links.append((label, quote(url)))
        return f"TKLINK{len(links) - 1}END"

    for line in raw.replace("\r\n", "\n").split("\n"):
        if line.strip().startswith(FENCE[:2]):
            fence = not fence
        kept.append(line if fence else LINK.sub(keep, line))
    out, marks, fence, titled = [], [], False, False
    for n, line in enumerate(safe_text("\n".join(kept), strip=False).split("\n"), 1):
        bare = line.strip()
        if bare.startswith(FENCE):
            fence = not fence
        elif not fence:
            if line.startswith("# "):
                if not titled and not any(x.strip() for x in out):
                    titled, line, bare = True, "", ""
                else:
                    line = "#" + line
            if (
                bare
                and not bare.startswith("|")
                and not line.startswith(("    ", "\t"))
                and not re.fullmatch(r"([-*_=])\1{2,}", bare.replace(" ", ""))
            ):
                line += f' <a id="l{n}"></a>'
                marks.append(n)
        out.append(line)
    text = "\n".join(out).strip("\n")
    text = re.sub(
        r"TKLINK(\d+)END", lambda m: f"[{safe_text(links[int(m[1])][0])}]({links[int(m[1])][1]})", text
    )
    return text, marks


def group(rel):
    """The menu heading for a document: its folder under docs/, named plainly."""
    parts = Path(rel).parent.parts
    parts = parts[1:] if parts[:1] == ("docs",) else parts
    if not parts:
        return ""
    return " / ".join(label(part) for part in parts)


def label(folder):
    return FOLDERS.get(folder.lower(), folder.replace("-", " ").replace("_", " ").capitalize())


def tree(titles, base):
    """The menu follows the repository's folders: a folder's documents, then its subfolders."""
    top = {"files": [], "dirs": {}}
    for rel in sorted(titles):
        parts = Path(rel).parent.parts
        node = top
        for part in parts[1:] if parts[:1] == ("docs",) else parts:
            node = node["dirs"].setdefault(part, {"files": [], "dirs": {}})
        node["files"].append(rel)

    def entries(node):
        rows = [{titles[rel]: f"{base}/{page(rel)}"} for rel in node["files"]]
        return rows + [{label(name): entries(child)} for name, child in sorted(node["dirs"].items())]

    return entries(top)


def write(root, docs):
    """Write every project's pages under docs/project/. Returns the menu, the home list and problems."""
    sources, _ = work.inventory(root)
    menu, listing, problems, used = [], [], [], set()
    found = work.projects(root, sources)
    for folder, project in sorted(found.items(), key=lambda item: item[1]["title"].lower()):
        name = project["name"] if project["name"] not in used else folder
        used.add(name)
        base = f"project/{name}"
        rels = {rel: ident for ident, rel, _, _ in project["docs"]}
        if project["readme"]:
            rels["README.md"] = project["readme"]
        origin = " at ".join(x for x in (project["branch"], project["revision"][:12]) if x)
        try:
            pages = {}
            for rel, ident in rels.items():
                raw = (root / work.INPUT / sources[ident]).read_text(encoding="utf-8-sig", errors="replace")
                pages[rel] = render(raw, rel, rels)[0]
        except (OSError, ValueError) as exc:
            problems.append(f"{project['name']}: {exc}")
            continue
        titles = {rel: title for _, rel, _, title in project["docs"]}
        groups = {}
        for rel in sorted(titles):
            groups.setdefault(group(rel), []).append(rel)
        index = []
        for heading, items in sorted(groups.items(), key=lambda pair: (pair[0] != "", pair[0].lower())):
            rows = "\n".join(f"- [{work.display(titles[rel])}]({quote(page(rel))})" for rel in items)
            index.append((f"### {heading}\n\n" if heading else "") + rows)
        provenance = f'<div class="revision">{work.display(project["name"])}{" · " + work.display(origin) if origin else ""}'
        home = [
            provenance + " · README.md</div>",
            f"# {work.display(project['title'])}",
            pages.get("README.md") or "This repository has no README.md.",
        ]
        if index:
            home += ["---", "## Documents in this repository", *index]
        work.k.dump(docs / base / "index.md", "\n\n".join(home) + "\n")
        for rel, title in titles.items():
            up = posixpath.relpath("index.md", posixpath.dirname(page(rel)) or ".")
            body = [
                f"{provenance} · {work.display(rel)}</div>",
                f"# {work.display(title)}",
                f"[{work.display(project['title'])}]({quote(up)})",
                pages[rel] or "This document is empty.",
            ]
            work.k.dump(docs / base / page(rel), "\n\n".join(body) + "\n")
        menu.append({project["title"]: [{"README": f"{base}/index.md"}, *tree(titles, base)]})
        count = len(titles)
        listing.append(
            f"- [{work.display(project['title'])}]({base}/index.md) · README"
            + (f" and {count} document{'s' if count != 1 else ''}" if count else "")
            + (f" · {work.display(origin)}" if origin else "")
        )
    return menu, listing, problems
