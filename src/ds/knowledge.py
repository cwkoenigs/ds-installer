"""Project-facing commands. Team Knowledge owns publication, policy, search and note formatting."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Annotated

import typer
from canon_lib import ui_style as ui
from rich.console import Console

from ds import core, options

TYPES = {
    "ml": "ml-pipeline", "analysis": "analysis", "base": "python-package",
    "python-cli": "python-cli", "python-package": "python-package", "streamlit-app": "streamlit-app",
}
INVALID = "Invalid Team Knowledge response. Check the configured tk version."


def clean(value: object) -> str:
    """Render evidence as plain text, not terminal controls or rich markup."""
    return core.redact(" ".join("".join(c if c.isprintable() else " " for c in str(value)).split()))


def request(*args: str) -> dict:
    """Call only the operator's explicit launcher, never an executable suggested by a project."""
    launcher = os.getenv("DS_TK")
    if not launcher or not Path(launcher).is_absolute():
        raise core.UsageError("Set DS_TK to the absolute path of your trusted tk launcher or use the installed ck command.")
    try:
        done = subprocess.run([launcher, *args, "--json"], capture_output=True,
                              stdin=subprocess.DEVNULL, timeout=40, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise core.DsError("Team Knowledge unavailable. Check DS_TK and Git access before retrying.") from exc
    try:
        data = json.loads(done.stdout)
    except (ValueError, RecursionError) as exc:
        raise core.DsError(INVALID) from exc
    if not isinstance(data, dict):
        raise core.DsError(INVALID)
    if done.returncode or "error" in data:
        raise core.DsError(clean(data.get("error") or "Team Knowledge unavailable. Check Git access."))
    if args[0] != "record":
        revision = data.get("revision")
        if not isinstance(revision, str) or not re.fullmatch("[0-9a-f]{40}|[0-9a-f]{64}", revision):
            raise core.DsError(INVALID)
    return data


def item_id(row: dict) -> str:
    """Allow only stable tk identifiers in project metadata."""
    key = row["id"]
    if not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9-]{0,75}", key):
        raise ValueError("invalid knowledge id")
    return key


def summary(data: dict, kind: str) -> tuple[dict, list[tuple[str, str]]]:
    """Keep reviewed policy distinct from leads. Only the first result belongs in a project."""
    try:
        if data["type"] != kind or kind not in TYPES.values():
            raise ValueError("mismatched knowledge snapshot")
        if not all(isinstance(data[field], list) for field in ("accepted", "topics", "references")):
            raise ValueError("invalid knowledge lists")
        standards = {}
        lines = []
        for rule in data["accepted"]:
            key, version, scope = item_id(rule), rule["version"], rule["applies_to"]
            if (key in standards or rule["status"] != "accepted" or type(version) is not int or version < 1
                    or not isinstance(scope, list) or not {kind, "*", "python"}.intersection(scope)):
                raise ValueError("invalid or out-of-scope standard")
            if not isinstance(rule["rule"], str) or not rule["rule"].strip():
                raise ValueError("missing rule")
            standards[key] = version
            lines.append(("accepted", f"{key} v{version}: {clean(rule['rule'])}"))
        if not standards:
            lines.append(("standards", "No team standards apply to this project"))
        receipt = {"knowledge_revision": data["revision"], "standards": standards}
        for group, label in (("topics", "evidence"), ("references", "reference")):
            receipt[group] = [item_id(row) for row in data[group]]
            for row in data[group]:
                detail = row.get("title") or row["id"]
                if row.get("warnings"):
                    detail += " · " + ", ".join(row["warnings"])
                lines.append((label, clean(detail)))
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise core.DsError(INVALID) from exc
    return receipt, lines


def preview(name: str, layers: list[str], purpose: str, expected: str | None) -> tuple[dict | None, list]:
    """Read once. Validate a pinned preview before writing even a single file."""
    if not os.getenv("DS_TK") and not (expected or purpose):
        return None, []
    kind = next((TYPES[layer] for layer in reversed(layers) if layer in TYPES), None)
    if not kind:
        raise core.UsageError("this template has no Team Knowledge type; extend base, analysis or ml")
    if len(purpose) > 280 or (purpose and not purpose.isprintable()) or core.redact(purpose) != purpose:
        raise core.UsageError("use a short, non-sensitive, single-line project purpose")
    data = request("check", "--type", kind, "--purpose", (name + " " + purpose).strip())
    receipt, lines = summary(data, kind)
    if expected is not None and expected != data["revision"]:
        raise core.DsError("Team Knowledge changed since preview; preview the project again")
    return {"project": name, "scaffold": kind, "purpose": purpose, **receipt}, lines


def show(lines: list, out: Console | None = None) -> None:
    """Use the same Canon presentation in previews, one-shot commands and the slash menu."""
    if out is None and core.json_output.get():
        return
    console = out or ui.console(color="NO_COLOR" not in os.environ)
    for label, value in lines:
        # Leave long handoff URLs intact; the terminal can wrap them without inserting newlines.
        console.print(ui.labelled(clean(label), clean(value)), soft_wrap=label == "review" and str(value).startswith("https://"))


def find(
    words: Annotated[list[str], typer.Argument(help="Search the published wiki by keyword.")],
    full: Annotated[bool, typer.Option("--full", help="Read matching pages including exceptions and sources.")] = False,
) -> dict:
    """Find published standards and evidence, never unpublished drafts."""
    data = request("find", *(["--full"] if full else []), "--", " ".join(words))
    content = "body" if full else "excerpt"
    if data.get("scope") != "published" or not isinstance(data.get("results"), list):
        raise core.DsError(INVALID)
    lines = [("published", data["revision"][:12])]
    for hit in data["results"]:
        if not isinstance(hit, dict) or hit.get("authority") not in ("accepted standard", "project evidence", "reference"):
            raise core.DsError(INVALID)
        if not all(isinstance(hit.get(key), str) for key in ("title", content, "path")):
            raise core.DsError(INVALID)
        label = {"accepted standard": "accepted", "project evidence": "evidence", "reference": "reference"}[hit["authority"]]
        lines.append((label, hit["title"]))
        lines.extend(("", line) for line in hit[content].splitlines() if line.strip())
        lines.append(("source", hit["path"]))
        for field in ("sources", "warnings"):
            entries = hit.get(field, [])
            if not isinstance(entries, list):
                raise core.DsError(INVALID)
            for entry in entries[:3]:
                lines.append(("review" if field == "warnings" else "", entry))
    if not data["results"]:
        lines.append(("search", "no matches in published knowledge"))
    show(lines)
    return data


def collection_lines(collection: dict) -> list[tuple[str, str]]:
    """A published project can still have draft notes. Show the handoff without opening a URL."""
    if not isinstance(collection, dict) or not {"state", "next"}.issubset(collection):
        raise core.DsError(INVALID)
    state = collection["state"]
    lines = [("Team wiki", "Not tracking this project. Sharing is optional.")] if state == "Outside collection" else [("collection", state)]
    if "revision" in collection:
        if not isinstance(collection["revision"], str) or "branch" not in collection:
            raise core.DsError(INVALID)
        lines.append(("source", f"{collection['branch']} @ {collection['revision'][:12]}"))
    notes = collection.get("notes", {})
    if not isinstance(notes, dict):
        raise core.DsError(INVALID)
    for key, label in (("local", "local edits"), ("committed", "not indexed"), ("collected", "indexed")):
        paths = notes.get(key, [])
        if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
            raise core.DsError(INVALID)
        if paths:
            lines.append((label, ", ".join(paths[:3]) + (f" (+{len(paths) - 3})" if len(paths) > 3 else "")))
    if state != "Outside collection" or notes:
        lines.append(("next", collection["next"]))
    if "registration" in collection:
        handoff = collection["registration"]
        url = handoff.get("url") if isinstance(handoff, dict) else None
        if (collection["state"] != "Not registered" or not isinstance(url, str)
                or not re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::[0-9]+)?/[a-zA-Z0-9./%_?=&-]+", url)):
            raise core.DsError(INVALID)
        lines.append(("review", url))
    return lines


def check() -> dict:
    """Check the active project's standards and collection, or identify the wiki outside a project."""
    root = core.project_root(Path.cwd())
    path = root / "standards.json" if root else None
    if path and (path.is_symlink() or (path.exists() and not path.is_file())):
        raise core.UsageError("Expected a regular project receipt, not a directory or linked file.")
    tracked = bool(path and path.is_file())
    if tracked:
        data = request("check", str(path))
        _, guidance = summary(data, data.get("type"))
    else:
        data = request("status")
        if not {"provider", "projects", "accepted"}.issubset(data):
            raise core.DsError(INVALID)
        if not root:
            show([("wiki", "Local wiki" if data["provider"] == "local" else data["provider"]),
                  ("published", f"{data['projects']} projects · {data['accepted']} accepted standards"),
                  ("next", "Search with /find or start a project with /create")])
            return {"mode": "wiki", **data}
        # A project selected explicitly in the menu may not have a marker on disk.
        # Never borrow the parent repository's collection result.
        if data.get("project") != str(root):
            data.pop("collection", None)
        data = {"revision": data["revision"], "collection": data.get("collection"), "changes": None}
    collection = data.get("collection") or {"state": "Unverified", "next": "Use a reader with collection status."}
    lines = collection_lines(collection)
    if not tracked:
        show(lines + [("baseline", "no receipt · use /find to search without a standards comparison")])
        return {**data, "mode": "untracked", "collection": collection}
    if not isinstance(data.get("changes"), list):
        raise core.DsError(INVALID)
    for row in data["changes"]:
        if not isinstance(row, dict) or not {"id", "before", "after", "change"}.issubset(row):
            raise core.DsError(INVALID)
        lines.append((row["change"], f"{row['id']}: {row['before'] or '-'} to {row['after'] or '-'}"))
    if not data["changes"] and data["accepted"]:
        lines.append(("versions", "unchanged since creation · not a compliance check"))
    show(lines + guidance)
    return {**data, "mode": "project", "collection": collection}


def record(
    title: Annotated[str, typer.Argument(help="Short title for the project note.")],
    finding: Annotated[str, typer.Option("--finding", help="What did you learn?")],
    evidence: Annotated[str, typer.Option("--evidence", help="Which test or observation supports it?")],
    limits: Annotated[str, typer.Option("--limits", help="When does this apply?")] = "",
    dry_run: options.DryRun = False,
) -> dict:
    """Preview or save one project finding. Never stage, commit, publish or approve it."""
    root = core.project_root(Path.cwd())
    if not root or not (root / ".git").exists() or (root / ".git").is_symlink():
        raise core.UsageError("Run inside a project with its own Git repository, not an enclosing project.")
    if title.startswith("-") or any(core.redact(s) != s for s in (title, finding, evidence, limits)):
        raise core.UsageError("Use a plain title and remove secrets from the finding.")
    args = ["record", title, f"--project={root}", f"--finding={finding}", f"--evidence={evidence}", f"--limits={limits}"]
    if dry_run:
        args.append("--dry-run")
    data = request(*args)
    if (data.get("written") is not (not dry_run) or data.get("committed") is not False
            or not isinstance(data.get("path"), str) or not isinstance(data.get("markdown"), str)):
        raise core.DsError(INVALID)
    if dry_run:
        show([("preview", data["path"]), *[("", line) for line in data["markdown"].splitlines() if line]])
    else:
        show([("local note", data["path"]), ("next", f"Review and commit with the project. Check collection with {core.program()} check.")])
    return data
