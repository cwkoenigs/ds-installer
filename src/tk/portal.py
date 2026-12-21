"""Read the published Git tree; produce a static Zensical site with no credentials."""

import html
import json
import os
import re
import shutil
import subprocess
import tempfile
import tomllib
from pathlib import Path

import health
import hub
import knowledge
import library
from knowledge import (
    ROOT,
    TYPES,
    applies,
    check,
    dump,
    git,
    published,
    rules,
    source_link,
    source_trail,
    view,
)


def toml(v):
    if isinstance(v, list):
        return "[" + ", ".join(map(toml, v)) + "]"
    if isinstance(v, dict):
        return "{" + ", ".join(toml(k) + " = " + toml(x) for k, x in v.items()) + "}"
    return json.dumps(v, ensure_ascii=False)


def waiting(base=None):
    if knowledge.READER:
        return []
    base = base or published()
    branches = git(
        ROOT,
        "branch",
        "--no-merged",
        base,
        "--format=%(refname:short)",
        "--list",
        "curate/*",
        "standard/*",
        "proposal/*",
        "import/*",
        "seed/*",
        "repair/*",
        "register/*",
    ).splitlines()
    return sorted(
        b
        for b in branches
        if re.fullmatch(r"(?:curate|standard|proposal|import|seed|repair|register)/[a-z0-9-]+", b)
    )


def card(path, label, note):
    return f'<a class="tile" href="{path}"><strong>{html.escape(label)}</strong><span>{html.escape(note)}</span></a>'


def build(local=False, output=None, *, ref=None):
    ref = ref or published()
    data = check(ROOT, ref)
    # A reader may still have an older branch checked out. Render the reviewed selection.
    cfg = tomllib.loads(view(ROOT, ref, "knowledge.toml"))
    projects, topics = data["projects"], data["topics"]
    refs = library.catalog(ROOT, ref)
    issues = library.flags(refs, cfg.get("review", {}).get("stale_days", 180))
    attention = {k: v for k, v in issues.items() if v}
    topic_flags = library.flags(topics, cfg.get("review", {}).get("stale_days", 180))
    current = {key: t for key, t in topics.items() if not library.INACTIVE.intersection(topic_flags[key])}
    policy = rules(ROOT, ref)
    accepted = [r for r in policy.values() if r["status"] == "accepted"]
    pending = [r for r in policy.values() if r["status"] == "proposed"]
    branch = cfg["knowledge"]["branch"]
    info = cfg["collection"]["provider"]
    label = {"local": "Local Git", "github": "GitHub", "gitlab": "GitLab"}[info]
    dashboard = f"{label} · {branch} · {ref[:8]}"
    label_pending = "proposed standard" if len(pending) == 1 else "proposed standards"
    nav = [
        {"Home": "index.md"},
        {
            "Knowledge": [{"All topics": "wiki/index.md"}]
            + [{v["title"]: f"wiki/{k}.md"} for k, v in current.items()]
        },
        {
            "Project tools": [
                {"Create a project": "create.md"},
                {"Check guidance": "guide.md"},
                {"Record a lesson": "record.md"},
                {"Connected repositories": "projects.md"},
            ]
        },
        {
            "Standards": [{"Standards directory": "standards/index.md"}]
            + [{r["title"]: f"standards/{k}.md"} for k, r in policy.items()]
        },
        {
            "Administration": [
                {"Pending reviews": "reviews.md"},
                {"Curation history": "wiki/log.md"},
                {"Source health": "health.md"},
                {"How it works": "about.md"},
            ]
        },
    ]
    if local and not knowledge.READER:
        nav[-1]["Administration"].extend([{"Deploy to your team": "deploy.md"}, {"Recovery": "operations.md"}])
    # A project's own README and documents record their source ID; citations open them at the line.
    homes = {r["project"]: key for key, r in refs.items() if r.get("home") and isinstance(r.get("project"), str)}
    anchored, by_ident = {}, {}
    for key, r in refs.items():
        if isinstance(r.get("ident"), str) and isinstance(r.get("line"), int):
            anchored[key] = library.mark_lines(r["body"], r["line"])
            by_ident[r["ident"]] = key

    def cited(body):
        def link(match):
            ident, label = match[1], match[2]
            if ident not in by_ident:
                return f"&#91;{label}&#93;"
            location = label.rpartition(", ")[2]
            return f"[{label}]({by_ident[ident]}.md{library.landing(anchored[by_ident[ident]][1], location)})"

        return re.sub(r"&#91;(D[a-f0-9]{12}): ([^\n]*?)&#93;", link, body)

    categories = {}
    for key, r in sorted(refs.items(), key=lambda pair: pair[1]["title"].lower()):
        category = {
            "decision": "Project decisions",
            "gotcha": "Field notes",
            "project": "Project overviews",
            "question": "Open questions",
        }.get(r["kind"], "Practices and guides")
        if r["document"].startswith("adr/"):
            category = "Project decisions"
        if key in anchored and not r.get("home"):
            home = homes.get(r.get("project"))
            category = "Documents · " + (refs[home]["title"] if home else "projects")
        categories.setdefault(category, []).append({r["title"]: f"library/{key}.md"})
    nav.insert(
        2,
        {
            "Library": [{"Practices and decisions": "library/index.md"}]
            + [{label: items} for label, items in sorted(categories.items())]
        },
    )
    directory_path = "wiki/project-sources.md"
    has_sources = bool(git(ROOT, "ls-tree", "--name-only", ref, "--", directory_path))
    if has_sources:
        nav[1]["Knowledge"].append({"Project sources": directory_path})
    output = output or ROOT / "public"
    output.parent.mkdir(parents=True, exist_ok=True)
    if local and output.parent.name == ".sites" and not output.parent.is_symlink():
        # Local sites and the kept recovery build can hold private project pages.
        os.chmod(output.parent, 0o700)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        work = Path(tmp)
        docs = work / "docs"
        static = docs / "static"
        static.mkdir(parents=True)
        for f in ["style.css", "site.js", "create.js", "guide.js"] if local else ["style.css"]:
            shutil.copyfile(knowledge.CODE / "web" / f, static / f)
        # Ingested repositories are shown as they are: README first, documents in the menu.
        mirrored, mirror_list, mirror_problems = [], [], []
        if local:
            import mirror

            mirrored, mirror_list, mirror_problems = mirror.write(ROOT, docs)
            if mirrored:
                nav.insert(1, {"Projects": mirrored})
        text = (
            (knowledge.CODE / "web/zensical.toml")
            .read_text()
            .replace("# RUN_NAVIGATION", "nav = " + toml(nav))
            .replace('site_name = "Team knowledge"', "site_name = " + toml(cfg["knowledge"]["title"]))
        )
        if not local:
            text = text.replace('extra_javascript = ["static/site.js"]', "")
        dump(work / "zensical.toml", text)
        if local:
            actions = [
                card("create/", "Create a project", "Preview a starter and its standards"),
                card("guide/", "Check guidance", "See what applies or has changed"),
                card("record/", "Record a lesson", "Write once in your own project"),
            ]
        else:
            actions = [
                card("wiki/", "Browse topics", "Read the reviewed findings"),
                card(
                    "wiki/project-sources/" if has_sources else "projects/",
                    "Check the evidence",
                    "Find the original guide, code and tests",
                ),
                card("record/", "Record a lesson", "Write once in your own project"),
            ]
        catalog = "# Practices and decisions\n\nThese records preserve their source status. They are not team policy. See [accepted standards](../standards/index.md) for requirements.\n"
        for key, r in sorted(refs.items(), key=lambda pair: pair[1]["title"].lower()):
            note = ", ".join([r["status"], *issues[key]])
            catalog += f"\n- [{r['title']}]({key}.md) · {r['source']} · {note}"
            raw = f"# {r['title']}\n\n**Reference only** · Source status: {note} · Version: {r.get('version') or 'not specified'}\n\n"
            project = r.get("project")
            home = homes.get(project)
            if r["source"] == "work-documents" and r.get("home"):
                raw += f"Project home · the {r['document'].split('/')[0]} repository's README"
                raw += f" at `{r['revision'][:12]}`\n\n"
            elif r["source"] == "work-documents" and key in anchored:
                users = sorted(
                    (h["title"], x) for x, h in refs.items()
                    if x not in anchored and f"&#91;{r['ident']}: " in h["body"]
                )
                raw += f"{str(r.get('role') or 'document').capitalize()} · `{r['document']}` at `{r['revision'][:12]}`"
                raw += f" · [{refs[home]['title']}]({home}.md)" if home else ""
                raw += (" · Drafted as " + " · ".join(f"[{t}]({x}.md)" for t, x in users)) if users else ""
                raw += "\n\n"
            elif r["source"] == "work-documents":
                raw += f"Reviewed document summary · {r['kind']}"
                raw += f" · from [{refs[home]['title']}]({home}.md)\n\n" if project and home else "\n\n"
            else:
                raw += f"Source: `{r['source']}:{r['document']}` at `{r['revision']}` · Document date: {r.get('date') or 'unknown'}\n\n"
            if r["status"] == "accepted":
                raw += f"Library ID: `{key}`. [How to propose a team standard](../about.md#propose-a-team-standard).\n\n"
            if library.INACTIVE.intersection(issues[key]):
                raw += "Archived reference. Consult the original history, not this entry, for past behavior.\n"
            else:
                body = anchored[key][0] if key in anchored else r["body"]
                if r["source"] == "work-documents":
                    body = cited(body)
                raw += body + "\n"
                if r.get("home"):
                    # The README is the project's own words; then its documents, then what the team drafted.
                    mine = sorted(
                        ((x, h) for x, h in refs.items() if h.get("project") == project and not h.get("home")),
                        key=lambda pair: pair[1]["title"].lower(),
                    )
                    for heading, rows in (
                        ("Decision records", [(x, h) for x, h in mine if h.get("role") == "decision record"]),
                        ("Documents", [(x, h) for x, h in mine if x in anchored and h.get("role") != "decision record"]),
                        ("Drafted pages", [(x, h) for x, h in mine if x not in anchored]),
                    ):
                        if rows:
                            raw += f"\n## {heading}\n\n" + "\n".join(
                                f"- [{h['title']}]({x}.md)" + ("" if x in anchored else f" · {h['kind']}")
                                for x, h in rows
                            ) + "\n"
            dump(docs / "library" / (key + ".md"), raw)
        if not refs:
            catalog += (
                "\nNo references yet. Import selected documents with `python3.12 team.py ingest --help`.\n"
            )
        dump(docs / "library/index.md", catalog + "\n")
        if local and not knowledge.READER:
            for src, dest in (("DEPLOY.md", "deploy.md"), ("OPERATIONS.md", "operations.md")):
                dump(docs / dest, view(ROOT, ref, src) + "\n")
        action_links = "\n".join(actions)
        top = f"""---
hide:
  - toc
---

<div class="revision">{html.escape(dashboard)}</div>

# {html.escape(cfg["knowledge"]["title"])}

Find previous work, follow the evidence, and check what the team has approved.

[**{len(refs)} references**](library/index.md) · [**{len(current)} shared topics**](wiki/index.md) · [**{len(accepted)} approved standards**](standards/index.md)

<div class="tiles">
{action_links}
</div>

## Shared topics

"""
        if mirror_list or mirror_problems:
            block = "## Projects\n\n" + "\n".join(mirror_list)
            if mirror_problems:
                block += "\n\nCould not show: " + "; ".join(html.escape(x) for x in mirror_problems)
            top = top.replace("## Shared topics", block + "\n\n## Shared topics", 1)
        if refs:

            def priority(pair):
                r = pair[1]
                name = r["document"].split("/")[-1]
                return (
                    0
                    if "guidebook" in name or "handbook" in name
                    else 1
                    if r["status"] == "accepted" and r["kind"] == "reference"
                    else 2
                    if r["kind"] == "reference" and "/" not in r["document"]
                    else 3,
                    r["title"],
                )

            cards = "\n".join(
                f"- [{r['title']}](library/{k}.md) · source: {r['status']}"
                for k, r in sorted(refs.items(), key=priority)[:5]
            )
            top = top.replace(
                "## Shared topics",
                "## Practices and decisions\n\n"
                + cards
                + "\n\n[Browse the library](library/index.md) · [Review source health](health.md)\n\n## Shared topics",
            )
        awaiting = sorted(set(cfg["collection"].get("repositories", [])) - projects.keys())
        if not refs and not projects and not awaiting and not mirror_list:
            top = top.replace(
                "## Shared topics",
                "## Start with one source\n\nThis is an empty knowledge base. [Learn how to import guidance](about.md) or [preview a starter](create.md). Nothing is sent to a remote service.\n\n## Shared topics",
            )
        if local and info == "local":
            top = top.replace(
                "## Shared topics",
                "Local Git only. [Deploy to your team](deploy.md) · [Check for changes](health.md) · [Recovery](operations.md)\n\n## Shared topics",
            )
        if local and pending:
            top = top.replace(
                "## Shared topics",
                '<div class="callout"><strong>Waiting for review · '
                + html.escape(pending[0]["title"])
                + "</strong> This practice is visible in the wiki but is not applied to new projects. Compare the proposal with the published branch under Review changes.</div>\n\n## Shared topics",
            )
        top += "\n".join(
            f"- [{t['title']}](wiki/{k}.md) — {t['summary']}" for k, t in list(current.items())[:8]
        ) or (
            "No project findings published yet. The library above holds imported guidance."
            if refs
            else "No project findings published yet."
        )

        top += f"""

## Collection

[**{len(projects)} connected repositories**](projects.md) · [**{len(pending)} {label_pending}**](reviews.md)

[How it works](about.md){{ .md-button }} [Review changes](reviews.md){{ .md-button }}
"""
        if awaiting:
            top += f"\n[{len(awaiting)} awaiting first collection](projects.md)\n"
        dump(docs / "index.md", top)
        if has_sources:
            dump(docs / directory_path, view(ROOT, ref, directory_path) + "\n")
        for k in ["index", "log", *topics]:
            body = view(ROOT, ref, "wiki/" + k + ".md")
            if k == "index" and len(current) != len(topics):
                body = hub.topic_index(current)
            if k in topics and k not in current:
                body = (f"# {topics[k]['title']}\n\n**Archived evidence** · {', '.join(topic_flags[k])}. "
                        "Do not use this page as current guidance. Consult the source history.\n")
            elif k in topics:
                if topic_flags[k]:
                    heading, _, rest = body.partition("\n")
                    body = (
                        heading
                        + "\n\n**Source review:** "
                        + ", ".join(topic_flags[k])
                        + ". Verify before use.\n"
                        + rest
                    )
                related = [
                    other
                    for other in current
                    if other != k
                    and {s.split(":")[0] for s in topics[other]["sources"]}
                    & {s.split(":")[0] for s in topics[k]["sources"]}
                ]
                if related:
                    body += "\n\n## From the same projects\n\n" + "\n".join(
                        f"- [{topics[x]['title']}]({x}.md)" for x in related[:6]
                    )
            dump(docs / "wiki" / f"{k}.md", body + "\n")
        inventory = ("# Connected repositories\n\n"
                     "Open a project to see the evidence at its last reviewed revision. "
                     "Descriptions and owners come from the project README, not team policy.\n\n")
        if awaiting:
            inventory += "## Awaiting first collection\n\nRegistration alone does not verify read access.\n\n"
            inventory += "".join(f"- `{name}`\n" for name in awaiting) + "\n"
        inventory += "## Published projects\n\n"
        if not projects:
            inventory += "No projects have been collected yet.\n"
        for name, p in sorted(projects.items()):
            trail = source_trail(name, p)
            slug = trail["page"]
            overview = trail["overview"]
            detail = overview.get("summary", "No README summary available.")
            owner = overview.get("owner", "Not specified")
            inventory += (f"### [{name}](sources/{slug}.md)\n\n{detail}\n\n"
                          f"Owner: {owner} · `{p['branch']}` at `{p['commit'][:10]}` · {len(p['files'])} documents\n\n")
            source = (f"# {name}\n\n{detail}\n\nOwner: {owner}\n\n"
                      f"Default branch: `{p['branch']}` · Last curated commit: `{p['commit']}`\n\n## Topics\n\n")
            source += (
                "\n".join(
                    f"- [{t['title']}](../wiki/{key}.md)"
                    for key, t in current.items()
                    if any(x.startswith(name + ":") for x in t["sources"])
                )
                or "No topics yet."
            )
            source += "\n\n## Evidence\n\n"
            for path, oid in p["files"].items():
                key = name + ":" + path
                link = source_link(key, projects)
                if local and not knowledge.READER and p["source"].startswith("local:"):
                    repo = (ROOT / cfg["collection"]["directory"]) / name
                    if repo.is_dir() and not repo.is_symlink() and not any(x in name for x in ("/", "..")):
                        result = subprocess.run(
                            ["git", "-C", str(repo), "cat-file", "blob", oid], check=False, capture_output=True
                        )
                        if result.returncode == 0:
                            content = result.stdout.decode("utf-8")
                            dest = "evidence/" + oid + ".md"
                            fence = "~" * max(
                                4, max((len(x) + 1 for x in re.findall(r"~+", content)), default=4)
                            )
                            dump(
                                docs / dest,
                                f"---\nsearch:\n  exclude: true\n---\n\n# Source document\n\n{fence}markdown\n{content}\n{fence}\n",
                            )
                            link = f"[{html.escape(path)}](../{dest}) · `{p['commit'][:8]}`"
                source += "- " + link + "\n"
            if trail["passages"]:
                source += "\n## From the project guide\n\n" + "\n\n".join(
                    "> " + line for line in trail["passages"]
                )
            pointers = [line for line in trail["links"] if line.startswith(("Implementation:", "Tests:"))]
            if pointers:
                source += "\n\n## Implementation and tests\n\n" + "\n".join("- " + line for line in pointers)
            dump(docs / "sources" / f"{slug}.md", source)
            if local or has_sources:
                for k, t in topics.items():
                    if any(key.startswith(name + ":") for key in t["sources"]):
                        content = docs / "wiki" / f"{k}.md"
                        dump(
                            content,
                            content.read_text() + f"\n[Inspect {name} evidence](../sources/{slug}.md)\n",
                        )
        dump(docs / "projects.md", inventory + "\n[Check for changes](health.md)\n")
        directory = "# Standards directory\n\nOnly accepted rules from the default branch apply to new projects. Each rule is one Markdown page. Its folder determines whether a new project receives it.\n"
        for phase in ("accepted", "proposed", "retired"):
            group = [(k, r) for k, r in policy.items() if r["status"] == phase]
            directory += f"\n## {phase.capitalize()}\n\n"
            if not group:
                directory += "None.\n"
            for k, r in sorted(group):
                directory += f"- [{r['title']}]({k}.md) · v{r['version']} · {', '.join(r['applies_to'])}\n"
                source = f"# {r['title']}\n\n**{phase.capitalize()}** · v{r['version']} · {', '.join(r['applies_to'])}\n\n{r['rule']}"
                if r["sources"]:
                    source += "\n\n## Evidence\n\n"
                for i, pointer in enumerate(r["sources"]):
                    parts = pointer.split(":")
                    if len(parts) == 3 and parts[0] == "reference" and parts[1] in refs:
                        entry = refs[parts[1]]
                        state = (
                            "matches reviewed content"
                            if entry["blob"] == parts[2]
                            else "source changed; review again"
                        )
                        source += (
                            f"- [{entry['title']}](../library/{parts[1]}.md) · {state} · `{parts[2][:12]}`\n"
                        )
                    elif knowledge.applied(pointer):
                        count, total = knowledge.applied(pointer)
                        source += f"- {count} of {total} ingested projects decided this the same way. Their records are private inputs, so none is cited. See Applied decisions.\n"
                    elif len(parts) == 2 and parts[1] in projects.get(parts[0], {}).get("files", {}):
                        current_blob = projects[parts[0]]["files"][parts[1]]
                        changed = "source_blobs" in r and r["source_blobs"][i] != current_blob
                        warning = " · source changed; review again" if changed else ""
                        source += "- " + source_link(pointer, projects) + warning + "\n"
                    else:
                        source += "- Original no longer present: `" + pointer + "`\n"
                if phase == "proposed":
                    source += "\n\nNot inherited. [Review the proposed adoption](../reviews.md)."
                dump(docs / "standards" / f"{k}.md", source)
        dump(docs / "standards/index.md", directory)
        in_review = set()
        review = "# Pending reviews\n\nA wiki change shares evidence. Approving a standard is a separate decision. Nothing here merges a branch.\n\n"
        if local and not knowledge.READER:
            review += "## Local branches awaiting review\n\n"
            for b in waiting(ref):
                changes = git(ROOT, "diff", "--stat", ref + "..." + b)
                if b.startswith("standard/"):
                    for sid, r in rules(ROOT, b).items():
                        if policy.get(sid, {}).get("status") == "proposed" and r["status"] == "accepted":
                            in_review.add(sid)
                            review += f"### [{r['title']}](standards/{sid}.md)\n\n{r['rule']}\n\n| {branch} now | If merged | Applies to |\n|---|---|---|\n| Proposed · excluded | Accepted · v{r['version']} | {', '.join(r['applies_to'])} |\n\n"
                            if git(ROOT, "ls-tree", "-r", "--name-only", ref, "--", f"recipes/{sid}"):
                                review += "The proposed starter also has code and tests. They stay out of the project until the standard is accepted.\n\n"
                            review += "[Preview a new project](create.md) to see what is included today. Look for **Left out** under **Standards included**.\n\n"
                            review += f"Branch: `{b}` · Review with `git diff {branch}...{b}`. This is a local branch, not a hosted review.\n\n"
                    continue
                review += f"### {b}\n\n{git(ROOT, 'log', '-1', '--format=%s', b)}\n\n```text\n{changes}\n```\n\nInspect: `git diff {branch}...{b}`\n\n"
            if not waiting(ref):
                review += "No pending local branches.\n"
        if info != "local":
            home = (
                "https://github.com" if info == "github" else os.getenv("GITLAB_URL", "https://gitlab.com")
            ).rstrip("/")
            remote = (not knowledge.READER and os.getenv("KNOWLEDGE_REPO")) or cfg["knowledge"].get("repository")
            if remote:
                review += (
                    f"\n[Open reviews on {label}]({home}/{remote}/"
                    + ("pulls" if info == "github" else "-/merge_requests")
                    + ")\n"
                )
        for r in pending:
            if r["id"] in in_review:
                continue
            review += f"\n## [{r['title']}](standards/{r['id']}.md)\n\n{r['rule']}\n\n**Proposed only.** Prepare a separate review with `python hub.py propose {r['id']}`."
            if info != "local":
                review += " Add `--submit` to open the host review."
            review += "\n"
        dump(docs / "reviews.md", review)
        dump(
            docs / "health.md",
            f"""# Source health

**{dashboard}** · {sum(len(p["files"]) for p in projects.values())} documented files at the last published collection.

A source that cannot be read stops a collection instead of being treated as deleted. A pending change does not replace the published wiki. Git host job history is authoritative for scan failures.

## Topic review

{chr(10).join(f"- [{topics[k]['title']}](wiki/{k}.md) · {', '.join(v)}" for k, v in topic_flags.items() if v) or "No flagged topics."}

## Reference review

{len(attention)} records need a date, comparison or provenance review. This is a metadata check, not a semantic judgment.

{chr(10).join(f"- [{refs[k]['title']}](library/{k}.md) · {', '.join(v)}" for k, v in sorted(attention.items()))}

## Collection checks

"""
            + (
                '<div id="scan"></div>\n\nA scan reads only. To draft updates, run `python3.12 team.py maintain` in this checkout. It checks source changes and prepares a Git review branch. No model service is required.\n'
                if local and not knowledge.READER
                else "See the scheduled job on the Git host for the latest scan result.\n"
            )
            + "\n[Connected repositories](projects.md) · [Review changes](reviews.md)\n",
        )
        dump(
            docs / "create.md",
            "---\nhide:\n  - toc\n---\n\n# Create a project\n\n"
            + (
                '<div id="creator">Reading project templates…</div>'
                if local
                else "This publication is read-only. In your trusted team checkout, run `python3.12 creator.py --help` or launch `Start.command` on macOS to preview a starter. Nothing is created until you confirm."
            ),
        )
        record = ((knowledge.CODE / "record.md").read_text() if knowledge.READER
                  else view(ROOT, ref, "record.md"))
        dump(docs / "record.md", record + "\n")
        guide = "# Check guidance\n\nSee what applies to an existing project. This does not scan code, update files or certify compliance.\n\n"
        if has_sources:
            guide += "For compatibility questions, check [the project guides, implementation and tests](wiki/project-sources.md). A project's behavior is not a team standard.\n\n"
        if local:
            options = "".join(f'<option value="{key}">{label}</option>' for key, label in TYPES.items())
            guide += f"""<form id="guidance">
<label>Project type<select name="scaffold">{options}</select></label>
<label>What are you working on?<input name="purpose" maxlength="280" placeholder="Optional, e.g. warehouse forecasts"></label>
<button class="md-button md-button--primary">Check guidance</button>
<button class="md-button" type="button" id="try-guide">Try an example</button>
<details><summary>Compare with a project’s starting versions</summary>
<label>Choose its standards.json<input type="file" accept=".json" id="receipt"></label>
<p>Only the type, project description, name and versions go to this local reader. Nothing is saved.</p></details>
</form>
<div id="advice" aria-live="polite"></div>
"""
        else:
            guide += "For source practices, [browse the reference library](library/index.md). To compare starting versions, run `python guide.py /path/to/project` from the knowledge checkout. You can also browse approved rules by type below.\n"
            for kind, label in TYPES.items():
                guide += f"\n## {label}\n\n"
                guide += (
                    "\n".join(
                        f"- [{r['title']} v{r['version']}](standards/{r['id']}.md)"
                        for r in accepted
                        if applies(r, kind)
                    )
                    or "No approved rules for this type."
                )
                guide += "\n"
        dump(
            docs / "guide.md",
            guide + "\n[Record a lesson](record.md) · [Browse standards](standards/index.md)\n",
        )
        dump(docs / "about.md", (knowledge.CODE / "web/about.md").read_text())
        compile_site(work)
        return health.install(work / "site", output, ref, local)


def compile_site(work):
    """Run the same local Zensical renderer for the wiki and the isolated work preview."""
    result = subprocess.run(
        [
            str(knowledge.CODE / ".venv/bin/zensical") if (knowledge.CODE / ".venv/bin/zensical").exists() else "zensical",
            "build",
        ],
        cwd=work,
        check=False,
        capture_output=True,
        text=True,
        timeout=90,
    )
    if result.returncode:
        raise RuntimeError(result.stderr[-1200:] + result.stdout[-900:])
    for asset in [
        *(work / "site/assets/stylesheets/modern").glob("main.*.css"),
        *(work / "site/assets/javascripts").glob("bundle.*.js"),
    ]:
        asset.write_text(asset.read_text().replace("76.25em", "60em").replace("76.234375em", "59.984375em"))


if __name__ == "__main__":
    # CI and Vercel check out a commit, not necessarily a local main branch.
    revision = git(ROOT, "rev-parse", "HEAD") if os.getenv("CI") or os.getenv("VERCEL") else None
    if os.getenv("VERCEL") and revision != os.environ["VERCEL_GIT_COMMIT_SHA"]:
        raise SystemExit("Deployment revision does not match the checkout.")
    print(build(ref=revision))
