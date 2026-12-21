"""Everyday Team Knowledge commands. Administrative work stays in team.py."""

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import textwrap
import tomllib
import webbrowser
from pathlib import Path

import bootstrap
import connection
import creator
import guide
import ingest
import knowledge as k
import library
import onboard
import safety
import terminal_ui as ui
import work
from terminal_ui import labelled as show
from terminal_ui import printable

ROOT = k.ROOT


class Parser(argparse.ArgumentParser):
    def format_help(self):
        return ui.help_text(super().format_help())

    def error(self, message):
        raise ValueError(f"{message} (see {self.prog} --help)")


def parser():
    cli = Parser(
        prog="tk",
        description="Team Knowledge: look up evidence and work in a project.",
        epilog="Use --json on any command for agent output. Run tk COMMAND --help for details.",
    )
    cli.add_argument("--json", action="store_true", help="emit structured output")
    cli.add_argument(
        "--color", choices=["auto", "always", "never"], default="auto", help="terminal colors (default: auto)"
    )
    commands = cli.add_subparsers(dest="action", title="commands", metavar="command")

    def command(name, help_text):
        return commands.add_parser(name, help=help_text, description=help_text, allow_abbrev=False)

    p = command("ingest", "bring a repository into the wiki as it is (README and docs), or save loose documents")
    p.add_argument(
        "source", nargs="*", metavar="SOURCE", help="documents, a folder of documents, a project folder, or HTTPS clone URL"
    )
    p.add_argument("--dry-run", action="store_true", help="list eligible inputs without saving them")
    p.add_argument("--draft", action="store_true", help="earlier workflow: also have a model draft cited pages")
    p.add_argument("--no-draft", action="store_true", help=argparse.SUPPRESS)
    p = command("draft", "earlier workflow: send new source text to an installed CLI and save cited private drafts")
    p.add_argument(
        "--agent",
        choices=("cortex", "codex", "claude"),
        help="default: TK_DRAFT_AGENT if set, else Cortex Code (Sonnet 5.5), then Codex, then Claude Code",
    )
    p = command("curate", "check a project's documents against each other and add the report to its pages")
    p.add_argument("project", nargs="?", help="ingested project name (default: the only one)")
    p.add_argument(
        "--agent",
        choices=("cortex", "codex", "claude"),
        help="default: TK_DRAFT_AGENT if set, else Cortex Code (Sonnet 5.5), then Codex, then Claude Code",
    )
    p = command("decisions", "compare what the ingested projects decided, with each other and with accepted standards")
    p.add_argument(
        "--agent",
        choices=("cortex", "codex", "claude"),
        help="default: TK_DRAFT_AGENT if set, else Cortex Code (Sonnet 5.5), then Codex, then Claude Code",
    )
    p = command("propose", "draft a proposed standard from a candidate on the Applied decisions page, on a review branch")
    p.add_argument("topic", nargs="*", help="the candidate's topic (default: the only one)")
    p.add_argument("--id", help="the standard's ID (default: made from the topic)")
    p.add_argument(
        "--agent",
        choices=("cortex", "codex", "claude"),
        help="default: TK_DRAFT_AGENT if set, else Cortex Code (Sonnet 5.5), then Codex, then Claude Code",
    )
    p = command("notes", "write a project's open findings and draft decision records into its checkout")
    p.add_argument("repo", type=Path, help="the project's Git checkout, as given to tk ingest")
    p = command("find", "search published knowledge, with evidence and authority labels")
    p.add_argument("words", nargs="+", metavar="query")
    p.add_argument("--limit", type=int, default=5, help="number of results (1-50)")
    p.add_argument("--full", action="store_true", help="include full matching pages")
    scope = p.add_mutually_exclusive_group()
    scope.add_argument("--draft", action="store_true", help="search only local, unpublished work drafts")
    scope.add_argument("--inputs", action="store_true", help="search private source text locally, not published advice")
    p = command("check", "show standards and changes since a project was created")
    source = p.add_mutually_exclusive_group()
    source.add_argument(
        "project", nargs="?", type=Path, help="project or standards.json (default: nearest project)"
    )
    source.add_argument("--type", choices=k.TYPES, help="check a project type without a receipt")
    p.add_argument("--purpose", default="", help="look up related work for this purpose")
    p = command("new", "preview a starter; add --create to write a new repository")
    p.add_argument("type", choices=k.TYPES, nargs="?")
    p.add_argument("name", nargs="?")
    p.add_argument("--owner")
    p.add_argument("--purpose")
    p.add_argument("--provider", choices=["github", "gitlab"], help="CI format (default: configured host)")
    p.add_argument("--create", action="store_true", help="create the previewed project")
    p.add_argument("--team", action="store_true", help="include private hosting and registration in the plan")
    p.add_argument("--confirm", help="exact group/project for --team --create")
    p = command("record", "write one local project finding without committing or pushing")
    p.add_argument("title", nargs="?")
    p.add_argument("--finding", help="what you learned")
    p.add_argument("--evidence", help="how someone can verify the finding")
    p.add_argument("--limits", help="where the finding does and does not apply")
    p.add_argument(
        "--project", type=Path, default=Path.cwd(), help="source checkout (default: nearest project)"
    )
    p.add_argument("--dry-run", action="store_true", help="show the note without writing it")
    for name, desc in (
        ("open", "open the team wiki"),
        ("preview", "preview private work documents separately"),
    ):
        p = command(name, desc)
        p.add_argument("--port", type=int, help="local port, or 0 for any free port")
        p.add_argument("--no-browser", action="store_true", help="print the URL without opening a browser")
        if name == "preview":
            mode = p.add_mutually_exclusive_group()
            mode.add_argument("--stage", metavar="REVIEW_ID", help="prepare a local review branch of checked drafts only")
            mode.add_argument("--prompt", action="store_true", help="print the agent starter prompt and stop")
            mode.add_argument(
                "--check", action="store_true", help="check draft citations without starting a server"
            )
    command("status", "show the knowledge revision and identify the current project")
    p = command("adopt", "use an existing wiki or create one in a local folder; never push")
    p.add_argument("folder", nargs="?", help="wiki folder (. for here); omit to choose interactively")
    p = command("connect", "use a wiki folder or HTTPS clone URL; never push")
    p.add_argument("url", metavar="FOLDER_OR_URL", nargs="?", help=". for this repo, a folder, or an HTTPS clone URL")
    p = command("init", "owner: preview an empty team wiki; only publish after confirmation in Terminal")
    p.add_argument("--branch", help="first branch on the empty host (default: main)")
    command("disconnect", "return to the default wiki without deleting anything")
    command("install", "link this checkout's tk into ~/.local/bin")
    return cli, commands.choices


def project_root(folder):
    """Like DS, stop at the first project boundary, including a project inside a larger repository."""
    here = folder.resolve()
    if not here.is_dir():
        return None
    for candidate in (here, *here.parents):
        for name in ("pyproject.toml", "ds.yaml", ".git", "standards.json"):
            marker = candidate / name
            if marker.exists() or marker.is_symlink():
                return candidate
    return None


def check(args):
    if args.type:
        return guide.review({"scaffold": args.type, "purpose": args.purpose})
    path = args.project or Path.cwd()
    if path.is_dir():
        path = (project_root(path) or path) / "standards.json"
    if path.is_symlink() or not path.is_file():
        raise ValueError("no project receipt found; try tk check --type analysis")
    data = json.loads(path.read_text())
    if not isinstance(data, dict) or not isinstance(data.get("standards"), dict):
        raise TypeError("invalid project receipt; use tk check --type for an untracked project")
    if args.purpose:
        data["purpose"] = args.purpose
    result = guide.review(data)
    if path.name == "standards.json":
        result["collection"] = onboard.status(path.resolve().parent, ref=result["revision"])
    return result


def record(args, machine):
    repo = project_root(args.project)
    if (
        not repo
        or repo == ROOT
        or ((repo / "knowledge.toml").exists() and (repo / "state/manifest.json").exists())
    ):
        raise ValueError("run tk record inside a source project, not the wiki")
    for field in ("title", "finding", "evidence"):
        if not getattr(args, field):
            if machine or not sys.stdin.isatty():
                raise ValueError("supply tk record TITLE --finding TEXT --evidence TEXT")
            setattr(args, field, input(ui.prompt(field)).strip())
    title = k.plain(args.title)
    if not title.isprintable() or len(title) > 140:
        raise ValueError("use a single-line title up to 140 characters")
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:72].rstrip("-")
    if not slug:
        raise ValueError("use a title with letters or digits")
    note = f"# {title}\n\n{k.plain(args.finding)}\n\n## Evidence\n\n{k.plain(args.evidence)}\n"
    if args.limits:
        note += f"\n## Limits\n\n{k.plain(args.limits)}\n"
    safety.screen(note, "finding")
    target = repo / "docs" / "notes" / (slug + ".md")
    if any(x.is_symlink() for x in (target, target.parent, target.parent.parent)) or target.exists():
        raise ValueError("note already exists or has a linked path; inspect the project before editing")
    relative = target.relative_to(repo).as_posix()
    if (
        subprocess.run(
            ["git", "-C", str(repo), "check-ignore", "--quiet", "--no-index", "--", relative],
            check=False,
            capture_output=True,
        ).returncode
        != 1
    ):
        raise ValueError("note would be ignored by Git; check your project's documentation path")
    if k.git(repo, "ls-files", "--", relative) or k.git(
        repo, "diff", "--cached", "--name-only", "--", relative
    ):
        raise ValueError("the project already tracks this note; inspect its deletion before editing")
    if not args.dry_run:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("x", encoding="utf-8") as stream:
            stream.write(note)
    return {"path": str(target), "written": not args.dry_run, "markdown": note, "committed": False}


def new(args, machine):
    data = vars(args).copy()
    guided = (
        not machine
        and sys.stdin.isatty()
        and not all(data[field] for field in ("type", "name", "owner", "purpose"))
    )
    if guided:
        if not data["type"]:
            print(ui.paint("  Choose a template", "strong"))
            for code, title in k.TYPES.items():
                print("    " + ui.paint(code.ljust(18), "ok") + title)
            print()
        for field in ("type", "name", "owner", "purpose"):
            if not data[field]:
                data[field] = input(ui.prompt(field)).strip()
    if not all(data[field] for field in ("type", "name", "owner", "purpose")):
        raise ValueError('supply tk new TYPE NAME --owner TEAM --purpose "what it does"')
    data["provider"] = args.provider or (
        "gitlab" if k.config()["collection"]["provider"] == "gitlab" else "github"
    )
    plan = creator.plan(data)
    if not args.create:
        if not guided or args.team:
            return dict(plan, created=False)
        render("new", dict(plan, created=False), guided=True)
        if input(ui.prompt("create this local project? [y/N]")).strip().lower() not in ("y", "yes"):
            return {"created": False, "cancelled": True}
    result = creator.create_project(dict(data, digest=plan["digest"]))
    return dict(result, created=True, revision=plan["revision"], standards=plan["meta"]["standards"])


def published_pages(ref):
    """Only committed pages at the same verified revision. Never scan the working tree."""
    manifest = k.read(ROOT, ref, "state/manifest.json")
    for key, row in k.rules(ROOT, ref).items():
        if row["status"] == "accepted":
            yield (
                f"standards/accepted/{key}.md",
                {
                    "title": row["title"],
                    "body": row["rule"],
                    "authority": "accepted standard",
                    "scope": row["applies_to"],
                    "sources": row["sources"],
                    "version": row["version"],
                },
            )
    for path, text in library.documents(ROOT, ref, "wiki"):
        item = manifest["topics"].get(Path(path).stem)
        if item:
            yield path, {**item, "body": text, "authority": "project evidence"}
    for key, item in library.catalog(ROOT, ref).items():
        yield f"library/{key}.md", {**item, "authority": "reference", "source_status": item["status"]}
    for name, project in manifest["projects"].items():
        trail = k.source_trail(name, project)
        yield (
            "project:" + name,
            {
                "title": name,
                "body": k.trail_markdown(trail),
                "authority": "project evidence",
                "sources": trail["links"],
                "revision": trail["revision"],
            },
        )


def find(args, machine):
    terms = guide.tokenize(" ".join(args.words))
    if not terms or not 1 <= args.limit <= 50:
        raise ValueError("use a specific search term and a limit from 1 to 50")
    if args.inputs:
        pages, issues, notices = ingest.inputs(ROOT)
        result = {"scope": "inputs", "issues": issues, "notices": notices}
    elif args.draft:
        review = work.review(ROOT)
        pages = {
            f"work-draft/{slug}.md": dict(page, authority="unpublished draft")
            for slug, page in review["pages"].items()
        }
        result = {"scope": "draft", "issues": review["issues"], "review": review["review"]}
    else:
        rev = k.verified_revision(ROOT)
        pages = dict(published_pages(rev))
        result = {"scope": "published", "revision": rev}
    warnings = library.flags(pages, k.config().get("review", {}).get("stale_days", 180))
    for key, page in pages.items():
        page.setdefault("document", key)
        page.setdefault("status", "reference")
        if page["authority"] in ("accepted standard", "unpublished draft") or key.startswith("project:"):
            warnings[key] = []
        elif args.inputs:
            warnings[key] = [issue for issue in warnings[key] if issue != "Undated"]
    hits = []
    for _, key in sorted(guide.rank_references(pages, warnings, terms))[: args.limit]:
        page = pages[key]
        body = page["body"]
        lines = [line.strip() for line in body.splitlines() if line.strip() and not line.startswith("#")]
        excerpt = max(lines, key=lambda line: len(guide.tokenize(line) & terms), default=page["title"])
        row = {
            f: page[f]
            for f in (
                "title",
                "authority",
                "source_status",
                "revision",
                "kind",
                "version",
                "sources",
                "scope",
                "ids",
                "source",
                "document",
            )
            if f in page
        }
        row.update(
            path=key,
            excerpt=textwrap.shorten(excerpt, width=220) if machine else excerpt,
            warnings=warnings[key],
        )
        if args.full:
            row["body"] = body
        hits.append(row)
    return dict(result, results=hits)


def install():
    link = Path.home() / ".local/bin/tk"
    link.parent.mkdir(parents=True, exist_ok=True)
    if not (link.is_symlink() and link.resolve() == ROOT / "tk"):
        if link.exists() or link.is_symlink() or shutil.which("tk"):
            raise ValueError("another tk exists; keep using ./tk in this checkout")
        link.symlink_to(ROOT / "tk")
    return {"command": str(link), "checkout": str(ROOT)}


def status(selection=None):
    rev = k.verified_revision(ROOT)
    data = k.read(ROOT, rev, "state/manifest.json")
    repo = project_root(Path.cwd())
    cfg = k.config()
    result = {
        "wiki": str(ROOT),
        "provider": cfg["collection"]["provider"],
        "branch": cfg["knowledge"]["branch"],
        "revision": rev,
        "projects": len(data["projects"]),
        "topics": len(data["topics"]),
        "references": len(library.catalog(ROOT, rev)),
        "accepted": sum(r["status"] == "accepted" for r in k.rules(ROOT, rev).values()),
        "project": str(repo) if repo and repo != ROOT else None,
    }
    if os.environ.get("TK_SELECTED_FROM"):
        result["connection"] = "connected"
    if selection:
        result["repository"] = selection["url"]
        result["connection"] = "connected" if selection["branch"] else "pending"
    if result["project"]:
        result["collection"] = onboard.status(repo, ref=rev)
    return result


def short_folder(path):
    path = Path(path)
    return Path("~") / path.relative_to(Path.home()) if path.is_relative_to(Path.home()) else path


def intake(args, machine):
    import drafting

    sources = args.source
    if not sources and not machine and sys.stdin.isatty():
        show("wiki", short_folder(ROOT))
        show("private", "Drag in documents or a folder, or paste a Git checkout or HTTPS clone URL. No uploads.")
        typed = input(ui.prompt("Source")).strip()
        try:
            sources = shlex.split(typed) if typed.startswith(("'", '"')) or "\\ " in typed else [typed]
        except ValueError:
            sources = [typed]
        sources = [source for source in sources if source]
    if not sources:
        raise ValueError("Use tk ingest FILE_OR_FOLDER, or tk ingest . in a project.")
    items, skipped = ingest.gather(ROOT, sources, args.dry_run)
    if len(items) == 1 and not skipped:
        data = dict(items[0])
    else:
        data = {
            "wiki": str(ROOT),
            "dry_run": args.dry_run,
            "items": items,
            "count": sum(item["count"] for item in items),
            "skipped": skipped,
            "published": False,
            "registered": False,
        }
    data["draft"] = None
    # A repository is shown as it is in tk open. Drafting is the earlier workflow, only on request.
    drafting_asked = args.draft and not args.no_draft
    agent = next(iter(drafting.agents()), None) if drafting_asked else None
    if args.dry_run or not drafting_asked or not agent or not work.review(ROOT)["uncited"]:
        data["agent"] = agent
        data["no_draft"] = not drafting_asked
        return data
    if not machine:
        render("ingest", data, drafting=True)
        show("drafting", f"{drafting.label(agent)} is writing cited pages. Nothing will be published.")
        sys.stdout.flush()
    try:
        data["draft"] = drafting.draft_all(ROOT, agent)
    except ValueError as exc:
        data["warning"] = f"Inputs saved, but drafting stopped: {exc}"
    data["agent"] = agent
    return data


def write_draft(args, machine):
    import drafting

    name = args.agent or next(iter(drafting.agents()), None)
    if name and not machine:
        show("drafting", f"Using {drafting.label(name)} for uncited source text. Nothing will be published.")
        sys.stdout.flush()
    return drafting.draft_all(ROOT, name)


def launch(args, machine):
    if args.action == "preview":
        if args.stage is not None:
            local = tomllib.loads((ROOT / "knowledge.toml").read_text())
            if k.PREPARED or (connection.saved() and local["collection"]["provider"] == "local"):
                raise ValueError("Use tk connect . in the published wiki clone to stage. Owners of pending wikis: run tk init first.")
            base = k.published(ROOT)
            if k.verified_revision(ROOT) != base or tomllib.loads(k.view(ROOT, base, "knowledge.toml")) != local:
                raise ValueError("Update your wiki checkout and recheck the draft before staging.")
            branch = work.stage(ROOT, args.stage)
            return {"branch": branch if branch.startswith("import/") else None, "wiki": str(ROOT),
                    "base": k.config()["knowledge"]["branch"], "published": False}
        if args.prompt:
            prompt = f"Use the Team Knowledge wiki at {printable(ROOT)} as your working folder.\n" + work.START
            return {"prompt": prompt, "folder": str(ROOT)}
        if args.check:
            snapshot = work.review(ROOT)
            return dict(snapshot, pages=list(snapshot["pages"]))
    elif args.port is None and (url := k.config()["knowledge"].get("url")):
        if not machine and not args.no_browser:
            webbrowser.open(url)
        return {"url": url}
    if args.port is not None and not 0 <= args.port <= 65535:
        raise ValueError("use a port between 0 and 65535")
    cmd = ["sh", str(k.CODE / "start.sh")]
    if args.action == "preview":
        cmd.append("--work")
    if args.port is not None:
        cmd.extend(["--port", str(args.port)])
    if machine:
        cmd.append("--json")
    elif not args.no_browser:
        cmd.append("--open")
    os.execvp("sh", cmd)


def show_collection(collection):
    show("collection", collection["state"])
    for key, label in (("local", "local edits"), ("committed", "not indexed"), ("collected", "indexed")):
        if paths := collection.get("notes", {}).get(key):
            show(label, ", ".join(paths[:3]) + (f" (+{len(paths) - 3})" if len(paths) > 3 else ""))
    show("next", collection["next"])
    if registration := collection.get("registration"):
        print(printable(registration["url"]))


def render(action, data, guided=False, drafting=False):
    if action == "curate":
        found = data["findings"]
        show("checked", f"{data['project']}: {len(data['documents'])} documents, {data['statements']} statements compared")
        for item in found:
            show("differs", f"{item['topic']}: {item['a']['rel']} and {item['b']['rel']}")
        for note in data["notes"]:
            show("note", note)
        show("found", f"{len(found)} place{'s' if len(found) != 1 else ''} where the documents disagree")
        show("next", "Run tk open to read the report on the project's pages. Answer each one in the project's repository.")
        show("then", "Run tk decisions to compare this project's decisions with the other projects'.")
    elif action == "decisions":
        names = data["projects"]
        show("compared", f"{len(names)} project{'s' if len(names) != 1 else ''}, {data['decisions']} current decisions, {len(data['topics'])} shared topic{'s' if len(data['topics']) != 1 else ''}")
        drift = [(topic, row) for topic in data["topics"] for row in topic["rows"] if row["drift"]]
        for topic, row in drift:
            against = " and ".join("standard " + topic["clause"] if d == "clause" else "most projects" for d in row["drift"])
            show("drift", f"{names[row['folder']]} on {topic['topic']}: differs from {against}")
        for note in data["notes"]:
            show("note", note)
        for row in data["exceptions"]:
            show("exception", f"{names[row['folder']]} to {row['clause']}: {row['reason'] or 'no reason given'}")
        show("found", f"{len(drift)} decision{'s' if len(drift) != 1 else ''} that differ{'s' if len(drift) == 1 else ''} from the team's")
        show("next", "Run tk open and choose Applied decisions. Answer each one in the project's repository.")
        show("then", "Run tk notes REPO to write a project's open findings into its checkout.")
    elif action == "propose":
        show("drafted", f"{data['title']}: {data['rule']}")
        show("from", f"{data['agreeing']} of {data['projects']} projects on {data['topic']}. No project or record is named.")
        show("branch", f"{data['branch']} in the wiki holds {data['file']}. Nothing was merged or accepted.")
        show("next", "Edit the wording on that branch, then merge it. Accepting it is a second review: see standards/README.md.")
    elif action == "notes":
        for name in data["written"]:
            show("wrote", name)
        for name in data["removed"]:
            show("removed", name)
        if data["written"]:
            show("next", f"Read {data['folder']}/README.md in the project. Nothing was committed.")
        else:
            show("clear", f"{data['project']} has no open findings.")
    elif action == "draft":
        for title in data["pages"]:
            show("draft", title)
        for note in data["notices"]:
            show("review", note)
        show("next", "Open or refresh tk preview and check the citations.")
    elif action == "ingest" and not drafting and (data.get("draft") or data.get("warning")):
        # The intake lines were printed before drafting started.
        if draft := data.get("draft"):
            for title in draft["pages"]:
                show("draft", title)
            for note in draft["notices"]:
                show("note", note)
            pages, total = len(draft["pages"]), draft["cited"] + draft["remaining"]
            show(
                "drafted",
                f"{pages} page{'s' if pages != 1 else ''} citing {draft['cited']} of {total} "
                f"source{'s' if total != 1 else ''} · nothing published",
            )
            show("next", "Run tk preview to read the draft.")
        else:
            show("stopped", data["warning"])
            show("next", "Fix the problem above, then run tk draft.")
    elif action == "ingest":
        show("wiki", short_folder(data["wiki"]))
        items = data.get("items", [data])
        for item in items:
            show("source", item["name"])
            if item["kind"] == "repository":
                show("snapshot", f"{item['branch']} · one-time copy of committed docs · not registered")
            if item.get("ignored"):
                show("skipped", f"{item['ignored']} outside the documentation rules")
            if item["note"]:
                show("note", f"{item['name']}: {item['note']}" if len(items) > 1 else item["note"])
        for reason in data.get("skipped", []):
            show("skipped", reason)
        count = data["count"]
        if data["dry_run"]:
            state = "preview"
        elif len(items) == 1:
            state = items[0]["state"]
        else:
            state = "saved"
        show(state, f"{count} private input{'s' if count != 1 else ''} · nothing published")
        if data["dry_run"]:
            for item in items:
                for path in item["paths"]:
                    ui.paragraph(path)
            show("next", "Remove --dry-run to save them.")
        elif drafting:
            pass
        elif data.get("no_draft") and any(item["kind"] == "repository" for item in items):
            show("next", "Run tk open to read the project: README first, documents in the menu.")
            show("then", "Run tk curate to check the project's documents against each other.")
        elif data.get("no_draft"):
            show("next", "Saved. Loose documents are not shown as a project; ingest their repository to read them in tk open.")
        elif data.get("agent"):
            show("next", "Nothing new to draft. Run tk preview to read the draft.")
        elif not data.get("agent"):
            show("next", "Install and sign in to Cortex Code, Codex or Claude Code, then run tk draft.")
        else:
            show("next", "Run tk draft to write cited pages.")
    elif action == "check":
        show("published", data["revision"])
        show("template", data["type"])
        if collection := data.get("collection"):
            show_collection(collection)
        if data["changes"] is not None:
            show("comparison", "versions only, not a code audit")
            if not data["changes"]:
                show("changes", "no version or scope changes")
            for change in data["changes"]:
                show(
                    change["change"].lower(),
                    f"{change['title']} ({change['before'] or '-'} to {change['after'] or '-'})",
                )
        if not data["accepted"]:
            show("standards", "none apply")
        for rule in data["accepted"]:
            show("accepted", f"{rule['title']} v{rule['version']}")
            show("", rule["rule"])
        for item in data["topics"] + data["references"]:
            show("evidence" if "sources" in item else "reference", item["title"])
            if item["warnings"]:
                show("review", ", ".join(item["warnings"]))
        for source in data["sources"]:
            show("project", source["repo"] + " @ " + source["revision"][:10])
    elif action == "find":
        ui.search(data)
    elif action == "new":
        if data.get("cancelled"):
            show("cancelled", "no project created")
            return
        show("created" if data["created"] else "preview", data["folder"])
        if not data["created"]:
            show("template", data["meta"]["scaffold"] + " / " + data["meta"]["provider"])
            show("files", len(data["files"]))
            for path in sorted(data["files"]):
                ui.paragraph(path, "muted" if path.startswith(".") else "text", indent=6)
            if data["related"]:
                show("references", ", ".join(data["related"]))
            if data["destination"]:
                show("remote", data["destination"])
            if not guided:
                show(
                    "next",
                    "repeat with --create"
                    + (" --confirm " + data["destination"] if data["destination"] else ""),
                )
        show("standards", ", ".join((data if data["created"] else data["meta"])["standards"]) or "none apply")
        for key in ("url", "registration", "warning"):
            if data.get(key):
                show(key, data[key])
    elif action == "record":
        show("saved" if data["written"] else "preview", data["path"])
        if not data["written"]:
            for line in data["markdown"].splitlines():
                show("", line)
        else:
            show("next", "review and commit in the project; nothing pushed")
    elif "prompt" in data:
        print(data["prompt"])
    elif action == "preview" and "branch" in data:
        if data["branch"]:
            show("branch", data["branch"] + " · local review only")
            print("  git -C " + shlex.quote(data["wiki"]) + " diff " + shlex.quote(data["base"] + "..." + data["branch"]))
        else:
            show("review", "No reference changes. Nothing pushed.")
    elif action == "preview":
        show(
            "coverage",
            f"{len(data['pages'])} pages, {len(data['uncited'])} uncited, {len(data['skipped'])} skipped",
        )
        for issue in data["issues"]:
            show("warning", issue)
        if data["review"]:
            show("next", "Review each claim in tk preview. Agents stop here.")
            if k.PREPARED:
                show("owner", "After review, tk init publishes only the empty starter.")
            elif connection.saved() and tomllib.loads((ROOT / "knowledge.toml").read_text())["collection"]["provider"] == "local":
                show("maintainer", "Stage from a current wiki clone, not a URL-only reader.")
            else:
                show("maintainer", "After review: tk preview --stage " + data["review"])
        elif not data["sources"]:
            show("next", "Run tk ingest and choose a document or project.")
        else:
            show("next", "Open tk preview to draft or check the sources.")
    elif action == "status" and data.get("connection"):
        show("wiki", data["wiki"])
        if data.get("repository"):
            show("repository", data["repository"])
        show("connection", data["connection"])
        if data["connection"] == "pending":
            for label, value in connection.pending_steps().items():
                show(label, value)
        else:
            show("published", f"{data['projects']} projects · {data['accepted']} accepted standards")
            if data.get("collection"):
                show_collection(data["collection"])
            else:
                show("next", "tk open to read the team wiki")
    else:
        for name, value in data.items():
            if name == "collection":
                show_collection(value)
            else:
                show(name, value if value is not None else "none")
        if action == "install":
            show("next", "use tk from a project with ~/.local/bin on PATH")
        if action == "status":
            if data["provider"] == "local":
                show("next", "tk connect . inside an existing wiki · tk preview for private drafts")
            elif not data.get("collection"):
                show("next", "tk open to read the team wiki")


def curate(args, machine):
    import consistency

    def progress(text):
        if not machine:
            show("checking", text)
            sys.stdout.flush()

    if not machine:
        show("private", "Sends this project's document text to the chosen CLI. Nothing will be published.")
    return consistency.run(ROOT, args.project, args.agent, progress)


def compare(args, machine):
    import decisions

    def progress(text):
        if not machine:
            show("comparing", text)
            sys.stdout.flush()

    if not machine:
        show("private", "Sends the text of every ingested project's decision records to the chosen CLI. Nothing will be published.")
    return decisions.run(ROOT, args.agent, progress)


def propose(args, machine):
    import decisions

    if not machine:
        show("private", "Sends what most projects decided on one topic, one sentence each, to the chosen CLI. Nothing will be published.")
    return decisions.propose(ROOT, " ".join(args.topic) or None, args.agent, args.id)


def main():
    args = sys.argv[1:]
    machine = "--json" in args
    cli, commands = parser()
    try:
        # Resolve presentation switches before argparse renders help.
        color = argparse.ArgumentParser(add_help=False, allow_abbrev=False, exit_on_error=False)
        color.add_argument("--color", choices=("auto", "always", "never"), default="auto")
        style, rest = color.parse_known_args([a for a in args if a != "--json"])
        ui.MODE = "never" if machine else style.color
        opts = cli.parse_args(rest)
        action = opts.action
        if not action:
            if machine:
                print(json.dumps({"commands": list(commands)}))
            else:
                ui.home()
            return 0
        if not (ROOT / ".git").exists() and (ROOT / "PACKAGE.json").is_file():
            if action == "install":
                import team

                team.init()
            elif action not in ("preview", "open", "record"):
                raise ValueError("initialize this download with ./tk install or ./tk open first")
        if (ROOT / ".git").exists():
            connection.route(action)
        selection = None
        if (ROOT / ".git").exists() and action in ("check", "new", "status", "open", "preview", "find", "ingest", "draft", "curate", "decisions", "notes", "propose"):
            selection = connection.activate()
            if action == "preview" or (action == "find" and (opts.draft or opts.inputs)):
                ingest.audience(ROOT)
        fn = {
            "init": lambda a: bootstrap.initialize(a.branch, machine),
            "adopt": lambda a: connection.adopt_folder(a.folder, machine),
            "connect": lambda a: connection.connect(a.url, machine),
            "disconnect": lambda _: connection.disconnect(),
            "ingest": lambda a: intake(a, machine),
            "draft": lambda a: write_draft(a, machine),
            "curate": lambda a: curate(a, machine),
            "decisions": lambda a: compare(a, machine),
            "propose": lambda a: propose(a, machine),
            "notes": lambda a: __import__("notes").write(ROOT, a.repo),
            "find": lambda a: find(a, machine),
            "check": check,
            "record": lambda a: record(a, machine),
            "new": lambda a: new(a, machine),
            "open": lambda a: launch(a, machine),
            "preview": lambda a: launch(a, machine),
            "install": lambda _: install(),
            "status": lambda _: status(selection),
        }
        data = fn[action](opts)
        if machine:
            print(json.dumps(data, ensure_ascii=False))
        else:
            render(action, data)
        return int(
            bool(
                data.get("warning")
                or data.get("issues")
                or (action == "preview" and opts.check and not data.get("review"))
            )
        )
    except KeyboardInterrupt:
        return 130
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        RuntimeError,
        subprocess.SubprocessError,
        EOFError,
        argparse.ArgumentError,
    ) as exc:
        message = str(exc) or "missing input; see tk --help"
        if machine:
            print(json.dumps({"error": message}))
        else:
            print(
                ui.paint(
                    textwrap.fill("tk: " + printable(message), width=ui.width()),
                    "err",
                    bold=True,
                    stream=sys.stderr,
                ),
                file=sys.stderr,
            )
        return 2


if __name__ == "__main__":
    sys.exit(main())
