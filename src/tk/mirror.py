"""Show each ingested repository as it is: its README first, its documents beside it.

The project's own files are the content. Nothing here is drafted, reviewed or accepted.
"""

import hashlib
import posixpath
import re
import secrets
from pathlib import Path
from urllib.parse import quote, unquote

import consistency
import decisions
import ingest
import work
from safety import safe_text, screen

FOLDERS = {"adr": "Decision records", "adrs": "Decision records", "decisions": "Decision records"}
# A destination may hold one level of balanced parentheses, as in guide(v2).md.
LINK = re.compile(r"(!?)\[([^\]\n]*)\]\(((?:[^()\n]|\([^()\n]*\))*)\)")
UNDERLINE = re.compile(r" {0,3}(=+|-+)\s*")
DIVIDER = re.compile(r"\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)+\|?")
REFERENCE = re.compile(r"(?<!!)\[([^\]\n]+)\](?:\[([^\]\n]*)\])?(?![\[(:])")
DEFINITION = re.compile(r" {0,3}\[([^\]\n]+)\]:\s*(<[^>\n]*>|\S+)(?:\s+.*)?")


def stamp(root):
    """Changes when a repository is ingested or refreshed, so an open wiki rebuilds."""
    folder = root / work.INPUT
    if folder.is_symlink() or not folder.is_dir():
        return ""
    rows = sorted((p.parent.name, p.stat().st_mtime_ns) for p in folder.glob("*/" + work.RECEIPT))
    rows += sorted((p.name, p.stat().st_mtime_ns) for p in folder.glob(consistency.CHECKS + "/*.json"))
    return hashlib.sha256(repr(rows).encode()).hexdigest()[:16]


def page(rel):
    """Keep the repository's layout so its own relative links keep working."""
    if rel == "README.md":
        return "index.md"
    return re.sub(r"(?i)\.(markdown|rst|txt)$", ".md", rel)


def pages(rels):
    """One output path per document. Two that would share a path (spec.md, spec.rst) stay apart."""
    # The project's consistency report has a page of its own beside the documents.
    paths, used = {}, {consistency.PAGE[:-3]}

    def route(path):
        # The site serves guide.md and guide/index.md at the same address.
        name = path.lower()[:-3]
        return name[:-6] if name.endswith("/index") else "" if name == "index" else name

    for rel in sorted(rels, key=lambda r: (r != "README.md", not r.lower().endswith(".md"), r)):
        path, n = page(rel), 1
        while route(path) in used:
            path = f"{rel}.md" if n == 1 else f"{rel}.{n}.md"
            n += 1
        used.add(route(path))
        paths[rel] = path
    return paths


def code_lines(lines):
    """Each line's part in a fenced code block: "open", "body" or "close", or "" outside one.

    A block closes only on a fence of the same character at least as long as the one that opened
    it, so a four-backtick block can show a three-backtick example.
    """
    kinds, opened = [], None
    for line in lines:
        match = re.match(r" {0,3}(`{3,}|~{3,})(.*)", line)
        if opened:
            closing = match and match[1][0] == opened[0] and len(match[1]) >= len(opened) and not match[2].strip()
            kinds.append("close" if closing else "body")
            opened = None if closing else opened
        elif match and not (match[1][0] == "`" and "`" in match[2]):
            opened = match[1]
            kinds.append("open")
        else:
            kinds.append("")
    return kinds


def outside_code(lines):
    """For each line, whether it is outside a fenced code block (and is not a fence line itself)."""
    return [not kind for kind in code_lines(lines)]


def headings(raw, rel):
    """Where each heading of a Markdown document lands: its GitHub-style anchor name to a line anchor.

    Links use these line anchors, which this module writes itself, so a link never depends on how
    the site names headings.
    """
    found, seen = {}, {}
    if not rel.lower().endswith((".md", ".markdown")):
        return found
    lines = raw.replace("\r\n", "\n").split("\n")
    prose = outside_code(lines)
    defined = set()
    for flag, line in zip(prose, lines):
        match = flag and DEFINITION.fullmatch(line)
        if match:
            defined.add(" ".join(match[1].lower().split()))
    for n, line in enumerate(lines, 1):
        if not prose[n - 1] or line.startswith(("    ", "\t")):
            continue
        match = re.fullmatch(r" {0,3}#{1,6}\s+(.*?)\s*#*\s*", line)
        text = match[1] if match else None
        # A line underlined with === or --- is a heading too.
        if text is None and line.strip() and n < len(lines) and prose[n] and UNDERLINE.fullmatch(lines[n]):
            if not re.match(r" {0,3}([-*+>|]|\d+[.)])\s", line) and (n < 2 or not lines[n - 2].strip()):
                text = line.strip()
        if text is not None:
            text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
            # A reference link shows only its text: [Setup][guide] reads "Setup".
            text = re.sub(
                r"\[([^\]]+)\]\[([^\]]*)\]",
                lambda m: m[1] if " ".join((m[2] or m[1]).lower().split()) in defined else m[0],
                text,
            )
            # Underscores that mark emphasis are not part of the name. Those inside a word or
            # inside a code span are.
            parts = re.split(r"(`+[^`]*`+)", text)
            parts[::2] = [re.sub(r"(?<![A-Za-z0-9])_+|_+(?![A-Za-z0-9])", "", part) for part in parts[::2]]
            text = "".join(parts)
            name = re.sub(r"[^\w\- ]", "", text.lower()).replace(" ", "-")
            # As GitHub does: a repeated name takes the next number no earlier heading holds.
            unique = name
            while unique in found:
                seen[name] = seen.get(name, 0) + 1
                unique = f"{name}-{seen[name]}"
            found[unique] = f"#l{n}"
    return found


def render(raw, rel, paths, anchors=None):
    """A document's Markdown, screened, with its links to the project's other documents kept.

    paths maps each of the project's documents to its page, anchors each document to its
    headings (see headings). The title line is dropped (the page
    supplies it), other top headings move down one level, and each prose line gets an anchor
    named for its source line number.
    """
    if not rel.lower().endswith((".md", ".markdown")):
        return "```text\n" + raw.replace("```", "'''").replace("--8<--", "--8< --").strip("\n") + "\n```", []
    # A marker no document contains, so source text can never be mistaken for a kept link.
    mark = "TK" + secrets.token_hex(8)
    while mark in raw:
        mark = "TK" + secrets.token_hex(8)
    links = []

    def target(label, destination):
        """The page link for a destination inside this project, or None to leave the text alone."""
        destination = destination.strip()
        if destination.startswith("<") and ">" in destination:
            destination = destination[1 : destination.index(">")]
        else:
            destination = destination.partition(" ")[0]
        path, _, fragment = destination.partition("#")
        if path.startswith("/") or re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", path):
            return None
        dest = posixpath.normpath(posixpath.join(posixpath.dirname(rel), unquote(path))) if path else rel
        if dest not in paths:
            return None
        # A section link opens that heading's line. One that names no heading opens the document.
        section = (anchors or {}).get(dest, {}).get(unquote(fragment).lower(), "") if fragment else ""
        if not path and not section:
            return None
        url = quote(posixpath.relpath(paths[dest], posixpath.dirname(paths[rel]) or ".")) if path else ""
        url += section
        links.append((label, url))
        return f"{mark}L{len(links) - 1}E"

    def inline(match):
        image, label, destination = match.groups()
        return (not image and target(label, destination)) or match[0]

    lines = raw.replace("\r\n", "\n").split("\n")
    kinds = code_lines(lines)
    text_line = [not kind for kind in kinds]
    prose = [flag and not line.startswith(("    ", "\t")) for flag, line in zip(text_line, lines)]
    # Reference-style links: [text][label] with "[label]: destination" on a line of its own.
    defined = {}
    for n, line in enumerate(lines):
        match = prose[n] and DEFINITION.fullmatch(line)
        if match:
            defined.setdefault(" ".join(match[1].lower().split()), (n, match[2]))

    def reference(match):
        label = match[1]
        found = defined.get(" ".join((match[2] or label).lower().split()))
        return (found and target(label, found[1])) or match[0]

    kept = []
    for n, line in enumerate(lines):
        if prose[n] and not DEFINITION.fullmatch(line):
            line = REFERENCE.sub(reference, LINK.sub(inline, line))
            # Text that starts with backticks is not a fence; keep screening from making it one.
            ticks = re.match(r"( {0,3})(`{3,})", line)
            if ticks:
                line = f"{ticks[1]}{mark}T{len(ticks[2])}E{line[ticks.end():]}"
        kept.append(line)
    for n, destination in defined.values():
        if target("", destination):
            links.pop()
            kept[n] = ""
    out, marks, titled = [], [], False
    # Screening keeps the line count, so the same lines are code before and after it.
    screened = safe_text("\n".join(kept), strip=False).split("\n")
    # Screening rewrites fence lines, so each block gets a plain backtick fence longer than
    # anything inside it. Its edges then stay where code_lines found them.
    fence = {}
    for n, kind in enumerate(kinds):
        if kind == "open":
            end = next((m for m in range(n + 1, len(kinds)) if kinds[m] != "body"), len(kinds))
            runs = [len(run) for line in screened[n + 1 : end] for run in re.findall(r"`+", line)]
            fence[n] = re.match(r" {0,3}", lines[n])[0] + "`" * (max([2, *runs]) + 1)
            if end < len(kinds):
                fence[end] = fence[n]
    for n, line in enumerate(screened, 1):
        bare = line.strip()
        if n - 1 in fence:
            line = fence[n - 1]
        elif text_line[n - 1]:
            if line.startswith("# "):
                if not titled and not any(x.strip() for x in out):
                    # The page supplies the title. Its line anchor stays, for links to it.
                    titled, bare = True, ""
                    line = f'<a id="l{n}"></a>'
                    marks.append(n)
                else:
                    line = "#" + line
            if (
                bare
                and not bare.startswith("|")
                and not DIVIDER.fullmatch(bare)
                and not line.startswith(("    ", "\t"))
                and not re.fullmatch(r"([-*_=])\1{2,}", bare.replace(" ", ""))
            ):
                # Two trailing spaces or a backslash break the line; the anchor goes before them.
                end = re.search(r"( {2,}|\\)$", line)
                cut = end.start() if end else len(line)
                line = f'{line[:cut]} <a id="l{n}"></a>{line[cut:]}'
                marks.append(n)
        out.append(line)
    if kinds and kinds[-1] in ("open", "body"):
        # A block left open at the end of the file is closed, so what follows the document is not code.
        out.append(fence[max(fence)])
    text = "\n".join(out).strip("\n")
    text = re.sub(mark + r"T(\d+)E", lambda m: "&#96;" * int(m[1]), text)
    text = re.sub(
        mark + r"L(\d+)E", lambda m: f"[{safe_text(links[int(m[1])][0])}]({links[int(m[1])][1]})", text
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


def tree(titles, base, paths):
    """The menu follows the repository's folders: a folder's documents, then its subfolders."""
    top = {"files": [], "dirs": {}}
    for rel in sorted(titles):
        parts = Path(rel).parent.parts
        node = top
        for part in parts[1:] if parts[:1] == ("docs",) else parts:
            node = node["dirs"].setdefault(part, {"files": [], "dirs": {}})
        node["files"].append(rel)

    def entries(node):
        rows = [{titles[rel]: f"{base}/{paths[rel]}"} for rel in node["files"]]
        return rows + [{label(name): entries(child)} for name, child in sorted(node["dirs"].items())]

    return entries(top)


def write(root, docs):
    """Write every project's pages under docs/project/. Returns the menu, the home list and problems."""
    try:
        # Snapshots saved for another wiki's audience are never shown here.
        ingest.audience(root)
    except ValueError as exc:
        return [], [], [str(exc)]
    sources, _ = work.inventory(root)
    menu, listing, problems, used = [], [], [], set()
    found = work.projects(root, sources)
    applied = decisions.load(root)
    live = {ident for project in found.values() for ident, _, record, _ in project["docs"] if record}
    places = {}
    for folder, project in sorted(found.items(), key=lambda item: item[1]["title"].lower()):
        name = project["name"] if project["name"] not in used else folder
        used.add(name)
        base = f"project/{name}"
        rels = {rel: ident for ident, rel, _, _ in project["docs"]}
        if project["readme"]:
            rels["README.md"] = project["readme"]
        origin = " at ".join(x for x in (project["branch"], project["revision"][:12]) if x)
        paths = pages(rels)
        try:
            # A saved copy can be edited after ingest, so it is screened again before it is shown.
            texts = {
                rel: screen(
                    (root / work.INPUT / sources[ident]).read_text(encoding="utf-8-sig", errors="replace"), rel
                )
                for rel, ident in rels.items()
            }
            anchors = {rel: headings(raw, rel) for rel, raw in texts.items()}
            rendered = {rel: render(raw, rel, paths, anchors) for rel, raw in texts.items()}
            bodies = {rel: body for rel, (body, _) in rendered.items()}
        except (OSError, ValueError) as exc:
            problems.append(f"{project['name']}: {exc}")
            continue
        titles = {rel: title for _, rel, _, title in project["docs"]}
        groups = {}
        for rel in sorted(titles):
            groups.setdefault(group(rel), []).append(rel)
        index = []
        for heading, items in sorted(groups.items(), key=lambda pair: (pair[0] != "", pair[0].lower())):
            rows = "\n".join(f"- [{work.display(titles[rel])}]({quote(paths[rel])})" for rel in items)
            index.append((f"### {heading}\n\n" if heading else "") + rows)
        provenance = f'<div class="revision">{work.display(project["name"])}{" · " + work.display(origin) if origin else ""}'
        home = [
            provenance + " · README.md</div>",
            f"# {work.display(project['title'])}",
            bodies.get("README.md") or "This repository has no README.md.",
        ]
        if index:
            home += ["---", "## Documents in this repository", *index]
        checks, lines = [], []
        marks = {rel: lines_ for rel, (_, lines_) in rendered.items()}
        places[folder] = {"title": project["title"], "base": base, "paths": paths, "marks": marks, "rels": rels}
        report = consistency.load(root, folder)
        if report:
            work.k.dump(
                docs / base / consistency.PAGE,
                consistency.page(report, project, provenance, paths, marks, rels),
            )
            lines.append(f"- [Consistency report]({consistency.PAGE}): {consistency.summary(report, rels)}")
            checks = [{"Consistency report": f"{base}/{consistency.PAGE}"}]
        if applied and folder in applied["projects"]:
            lines.append(f"- [Applied decisions](../../{decisions.PAGE}): {decisions.summary(applied, live, folder)}")
        if lines:
            home += ["## Checks on this project", "\n".join(lines)]
        work.k.dump(docs / base / "index.md", "\n\n".join(home) + "\n")
        for rel, title in titles.items():
            up = posixpath.relpath("index.md", posixpath.dirname(paths[rel]) or ".")
            body = [
                f"{provenance} · {work.display(rel)}</div>",
                f"# {work.display(title)}",
                f"[{work.display(project['title'])}]({quote(up)})",
                bodies[rel] or "This document is empty.",
            ]
            work.k.dump(docs / base / paths[rel], "\n\n".join(body) + "\n")
        menu.append({project["title"]: [{"README": f"{base}/index.md"}, *checks, *tree(titles, base, paths)]})
        count = len(titles)
        listing.append(
            f"- [{work.display(project['title'])}]({base}/index.md) · README"
            + (f" and {count} document{'s' if count != 1 else ''}" if count else "")
            + (f" · {work.display(origin)}" if origin else "")
        )
    if applied and places:
        # One section for the whole wiki: what every project decided, side by side.
        work.k.dump(docs / decisions.PAGE, decisions.page(applied, places, live))
        menu.insert(0, {"Applied decisions": decisions.PAGE})
        listing.append(f"- [Applied decisions]({decisions.PAGE}) · what the projects decided, compared")
    return menu, listing, problems
