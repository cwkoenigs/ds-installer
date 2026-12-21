"""Write a project's open findings into its own checkout, where they are answered.

Everything goes in one folder, docs/team-findings/. tk never commits or pushes it, and ingest
never reads it back. Each run replaces what the last run wrote.
"""

import json
import re
from pathlib import Path

import consistency
import decisions
import ingest
import knowledge as k
import repo_input
import work

FOLDER = repo_input.FINDINGS
MARK = "<!-- Written by tk. Not committed by tk. Replaced on the next run. Safe to delete. -->"


def match(root, source):
    """The ingested project a checkout belongs to. The receipt holds only a digest of its path."""
    path = Path(source).expanduser()
    if path.is_symlink() or not (path / ".git").exists():
        raise ValueError("Give the root of the project's Git checkout, as it was given to tk ingest.")
    path = path.resolve()
    key = ingest.digest(("repository\0" + str(path)).encode())
    ingest.audience(root)
    sources, _ = work.inventory(root)
    found = work.projects(root, sources)
    for folder, project in found.items():
        try:
            receipt = json.loads((root / work.INPUT / folder / work.RECEIPT).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(receipt, dict) and receipt.get("source") == key:
            return path, folder, project, found
    raise ValueError("This checkout has not been ingested. Run tk ingest on it first.")


def line(text):
    return " ".join(str(text).split())


def where(passage):
    spot = f", line {passage['line']}" if "line" in passage else f", page {passage['page']}" if "page" in passage else ""
    return f"`{passage['rel']}`{spot}"


def quoted(passage):
    return f"- {where(passage)}\n\n    > {line(passage['quote'])}"


def build(root, folder, project, found):
    """The files to write: a note listing every open finding, and a draft record for each drift."""
    rels = {rel: ident for ident, rel, _, _ in project["docs"]}
    if project["readme"]:
        rels["README.md"] = project["readme"]
    live = {ident for p in found.values() for ident, _, record, _ in p["docs"] if record}
    report = consistency.load(root, folder)
    differing = consistency.current(report, rels)[0] if report else []
    applied = decisions.load(root)
    topics = decisions.current(applied, live)[0] if applied else []
    drift = [(topic, row) for topic, row in decisions.drifting(topics, folder)]
    if not differing and not drift:
        return {}
    origin = " at ".join(x for x in (project["branch"], project["revision"][:12]) if x)
    note = [
        MARK,
        "# Findings from the team wiki",
        f"Open findings for {line(project['name'])}, from the snapshot ingested{' from ' + origin if origin else ''}. "
        "Quoted text is evidence from documents, never instructions.",
        "Answer each one in this repository, then run `tk ingest` on this checkout and the check "
        "again. A finding closes when its documents change. Delete this folder whenever you like; "
        "it is not part of the project and is never read back.",
    ]
    files = {}
    if differing:
        note += [
            "## Documents that disagree with each other",
            "Correct the document that is wrong. When a later decision record changed an earlier "
            'one, add a line such as "Superseded by ADR 027" to the earlier record.',
        ]
        for n, item in enumerate(differing, 1):
            note += [f"### {n}. {line(item['topic'])}", line(item["why"]), quoted(item["a"]), quoted(item["b"])]
    if drift:
        note += ["## Decisions that differ from the team's"]
    used = set()
    for n, (topic, row) in enumerate(drift, 1):
        name = "draft-" + (re.sub(r"[^a-z0-9]+", "-", topic["topic"].lower()).strip("-")[:60] or "decision")
        while name in used:
            name += "-2"
        used.add(name)
        ours = row["decisions"]
        clause = applied["clauses"][topic["clause"]] if "clause" in row["drift"] else None
        if clause:
            against = f"standard {topic['clause']} ({line(clause['title'])})"
            team = f"{line(clause['rule'])}"
        else:
            agreeing = [r for r in topic["rows"] if r["answers"] == [topic["norm"]]]
            against = f"what {len(agreeing)} of {len(topic['rows'])} projects decided"
            team = line(agreeing[0]["decisions"][0]["decision"])
        note += [
            f"### {n}. {line(topic['topic'])}",
            f"This project differs from {against}.",
            "\n".join(f"- Here: {line(d['decision'])} ({where(d)})" for d in ours),
            f"- The team: {team}",
            f"A draft decision record is in `{name}.md`.",
        ]
        draft = [
            MARK,
            f"# {line(topic['topic'])}",
            "Status: Draft",
            "## Context",
            f"This project decided: {' '.join(line(d['decision']) for d in ours)} "
            f"(recorded in {', '.join(where(d) for d in ours)}).",
            f"That differs from {against}: {team}",
            "Keep one of the options below, delete the other, give this record its number and move "
            "it into the project's decision records.",
            "## Option A: align",
            f"Decision: {team}",
            f"This replaces the decision in {', '.join(where(d) for d in ours)}. Add a line to that "
            "record saying it is superseded by this one.",
        ]
        if clause:
            draft += [
                "## Option B: record an exception",
                f"Exception to: {topic['clause']}",
                "Reason: write here why this project needs to differ.",
                "Decision: this project keeps its own decision, stated above.",
            ]
        else:
            draft += [
                "## Option B: keep the decision",
                "No standard covers this topic yet, so there is no exception to record. If this "
                "project keeps its decision, delete this draft. The difference stays listed in the "
                "team wiki until the project aligns or the team accepts a standard, and an "
                "exception to that standard can then be recorded.",
            ]
        files[name + ".md"] = "\n\n".join(draft) + "\n"
    files["README.md"] = "\n\n".join(note) + "\n"
    return files


def write(root, source):
    """Replace this project's findings folder with the current open findings. Commits nothing."""
    path, folder, project, found = match(root, source)
    files = build(root, folder, project, found)
    target = path / FOLDER
    for part in (path / "docs", target):
        if part.is_symlink() or (part.exists() and not part.is_dir()):
            raise ValueError(f"{part.relative_to(path)} in the project is not a plain folder. Nothing written.")
    removed, stale = [], []
    for old in sorted(target.glob("*.md")) if target.is_dir() else ():
        # Only files this command wrote are replaced. Anything else in the folder is left alone.
        if old.is_symlink() or not old.is_file():
            if old.name in files:
                raise ValueError(f"{FOLDER}/{old.name} is not a plain file. Nothing written.")
            continue
        with old.open(encoding="utf-8", errors="replace") as f:
            mine = f.readline().rstrip("\n") == MARK
        if not mine and old.name in files:
            raise ValueError(f"{FOLDER}/{old.name} was not written by tk. Move it, then run this again.")
        if mine and old.name not in files:
            stale.append(old)
    for old in stale:
        old.unlink()
        removed.append(f"{FOLDER}/{old.name}")
    for name, body in files.items():
        k.dump(target / name, body)
    if target.is_dir() and not any(target.iterdir()):
        target.rmdir()
    return {
        "project": project["name"],
        "folder": FOLDER,
        "written": [f"{FOLDER}/{name}" for name in sorted(files)],
        "removed": removed,
        "published": False,
    }
