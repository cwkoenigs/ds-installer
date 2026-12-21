"""Git is the database. Only the protected knowledge branch feeds new projects and the site."""

import argparse
import hashlib
import json
import os
import re
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

import library
from curate import edit, record
from knowledge import (
    ROOT,
    applied,
    check,
    config,
    dump,
    git,
    plain,
    published,
    rules,
    slug,
    source_link,
    source_trail,
    trail_markdown,
)
from providers import destination
from sources import scan


BLOCKING_FLAGS = library.INACTIVE | {"Compare sources"}


def source_blobs(refs, projects):
    """Pin the actual files, not the project HEAD (unrelated commits are harmless)."""
    return [
        projects.get(repo, {}).get("files", {}).get(path)
        for repo, path in (source.split(":", 1) for source in refs)
    ]


def primary_records(topics):
    """Index individual source signals, including those behind a synthesis."""
    records = {}
    for topic in topics.values():
        if "primary" in topic:
            records.update(topic["primary"])
        elif len(topic["sources"]) == 1:
            records[topic["sources"][0]] = {
                k: topic[k] for k in ("title", "status", "key", "date", "expires") if k in topic
            }
    return records


def corroborated(refs, projects, topics, pins=None):
    """Distinct current, indexed primary documents from independent projects."""
    flags = library.flags(topics)
    blocked = {
        source for key, topic in topics.items() if BLOCKING_FLAGS.intersection(flags[key])
        for source in topic["sources"]
    }
    originals = primary_records(topics)
    for source, warnings in library.flags(originals).items():
        if BLOCKING_FLAGS.intersection(warnings):
            blocked.add(source)
    if not set(refs) <= originals.keys() - blocked:
        return False
    blobs = source_blobs(refs, projects)
    if not all(blobs) or (pins is not None and pins != blobs):
        return False
    evidence = set()
    for source, oid in zip(refs, blobs):
        repo, path = source.split(":", 1)
        if not projects[repo].get("starter") or path not in {"README.md", "docs/wiki.md"}:
            evidence.add((repo, oid))
    return len({repo for repo, _ in evidence}) >= 2 and len({oid for _, oid in evidence}) >= 2


def eligible(sources, data, references, pins=None):
    """One pinned source-approved practice OR independent project observations."""
    if len(sources) == 1 and sources[0].startswith("applied:"):
        # What most ingested projects decided. Their records are private, so only the count is cited.
        return applied(sources[0]) is not None
    if len(sources) == 1 and sources[0].startswith("reference:"):
        parts = sources[0].split(":")
        if len(parts) != 3:
            return False
        _, key, digest = parts
        item = references.get(key)
        if not item or item["status"] != "accepted" or item["blob"] != digest:
            return False
        return not BLOCKING_FLAGS.intersection(library.flags(references)[key])
    return corroborated(sources, data["projects"], data["topics"], pins)


def evidence_header(refs, projects):
    refs = sorted(set(refs))
    header = f"sources = {json.dumps(refs, ensure_ascii=False)}\n"
    if not (len(refs) == 1 and refs[0].startswith("reference:")):
        header += f"source_blobs = {json.dumps(source_blobs(refs, projects))}\n"
    return header


def suggest(key, title, rule, scope, evidence, reference=None, root=ROOT, submit=False):
    """A human-written rule becomes a proposal only; approval is a different review."""
    base = published(root)
    key = slug(key)
    if key in rules(root, base) or "\n" in title or bool(evidence) == bool(reference):
        raise ValueError(
            "Choose a new ID, a one-line title and either project evidence or one approved reference."
        )
    data = check(root, base)
    refs = library.catalog(root, base)
    if reference:
        entry = refs.get(slug(reference))
        if not entry:
            raise ValueError("Unknown library reference.")
        evidence = [f"reference:{reference}:{entry['blob']}"]
    if not eligible(evidence, data, refs):
        raise ValueError(
            "Use distinct primary evidence from two projects or one current source-approved reference. "
            "Check for expired, retired or competing sources."
        )
    body = (
        f"+++\nversion = 1\napplies_to = {json.dumps(sorted(set(scope)))}\n"
        f"{evidence_header(evidence, data['projects'])}+++\n\n# {plain(title)}\n\n{plain(rule)}\n"
    )
    from safety import screen

    screen(body, key)
    digest = hashlib.sha256((base + key + body).encode()).hexdigest()[:12]
    return branch(
        root,
        base,
        "proposal/" + digest,
        "Propose: " + title,
        lambda target: dump(target / "standards/proposed" / (key + ".md"), body),
        submit,
    )


def check_review(root, base, ref):
    """Apply to the entire proposed diff, not just the last commit."""
    before, after = rules(root, base), rules(root, ref)
    data = check(root, ref)
    refs = library.catalog(root, ref)
    for key, old in before.items():
        if old["status"] == "accepted" and (key not in after or after[key]["status"] == "proposed"):
            raise ValueError("Retire accepted standards explicitly: " + key)
    for key, rule in after.items():
        old = before.get(key)
        if rule["status"] == "retired":
            continue
        if rule["status"] == "accepted" and (not old or old["status"] != "accepted"):
            if not old or old["status"] != "proposed" or dict(old, status="accepted") != rule:
                raise ValueError(
                    "Adopt an unchanged, previously reviewed proposal in a separate review: " + key
                )
            if git(root, "diff", "--name-only", base, ref, "--", "recipes/" + key):
                raise ValueError("Review the recipe before adopting its standard: " + key)
        elif old and old["status"] == "accepted":
            recipe = git(root, "diff", "--name-only", base, ref, "--", "recipes/" + key)
            if rule == old and not recipe:
                continue
            if rule["version"] <= old["version"]:
                raise ValueError("Increase the version for changed rules or recipes: " + key)
        elif old == rule:
            continue
        if not eligible(rule["sources"], data, refs, rule.get("source_blobs")):
            raise ValueError("Missing, outdated or insufficient evidence for " + key)


def topic_index(topics):
    index = "# Team knowledge\n\nStart with a topic. Follow its sources for the underlying evidence.\n\n"
    index += "\n".join(f"- [{t['title']}]({key}.md) — {t['summary']}" for key, t in sorted(topics.items()))
    index += "\n\n[Project sources](project-sources.md) — original guides, contracts, implementation and tests. Check these when matching an existing project.\n"

    return index


def indexes(projects, topics):
    directory = "# Project sources\n\nThese are project-specific references, not approved team standards. Excerpts come from project guides. Follow the links to verify behavior at the reviewed commit.\n"
    for name, project in sorted(projects.items()):
        directory += "\n" + trail_markdown(source_trail(name, project)) + "\n"
    return {"wiki/index.md": topic_index(topics), "wiki/project-sources.md": directory}


def write_indexes(root, projects, topics):
    for path, body in indexes(projects, topics).items():
        dump(root / path, body)


def damaged(root, ref, data):
    # Only these two outputs are derived. Never reconstruct policies or source claims by guessing.
    known = set(git(root, "ls-tree", "-r", "--name-only", ref, "--", "wiki").splitlines())
    return [
        path
        for path, body in indexes(data["projects"], data["topics"]).items()
        if path not in known or git(root, "show", ref + ":" + path) != body.strip()
    ]


def repair(root=ROOT, submit=False):
    base = published(root)
    data = check(root, base)
    if not damaged(root, base, data):
        return None
    return branch(
        root,
        base,
        "repair/" + base[:12],
        "Rebuild derived topic and evidence indexes",
        lambda scratch: write_indexes(scratch, data["projects"], data["topics"]),
        submit,
    )


def update(root, old, projects, changes, answer, *, custom=False):
    topics = dict(old["topics"])
    known = {name + ":" + path for name, p in projects.items() for path in p["files"]}
    affected = {k for k, v in topics.items() if set(v["sources"]).intersection(changes)}

    def references(item):
        keys = item["sources"]
        if not keys or not set(keys) <= known:
            raise ValueError("Missing or unknown source in " + item["id"])
        return sorted(set(keys))

    if custom:
        # The editor can group or rename topics, but cannot erase a source's
        # expiration or retirement by omitting it from the synthesized page.
        originals = primary_records(topics)
        for src, text in changes.items():
            if text and text.strip():
                original = record(src, text)
                originals[src] = dict(original["signals"], title=original["title"])
            else:
                originals.pop(src, None)
    seen = set()
    for item in answer["topics"]:
        key = slug(item["id"])
        if key in seen or key in answer["remove"]:
            raise ValueError("Duplicate page: " + key)
        refs = references(item)
        if not set(refs).intersection(changes) and key not in affected:
            raise ValueError("Unrelated edit: " + key)
        seen.add(key)
        title, summary, body = map(plain, (item["title"], item["summary"], item["body"]))
        if "\n" in title + summary:
            raise ValueError("Title and summary must be single lines.")
        links = "\n".join("- " + source_link(k, projects) for k in refs)
        dump(root / "wiki" / f"{key}.md", f"# {title}\n\n{body}\n\n## Sources\n\n{links}\n")
        topics[key] = {"title": title, "summary": summary, "sources": refs, **item.get("signals", {})}
        if custom:
            topics[key]["primary"] = {src: originals[src] for src in refs if src in originals}
    for key in answer["remove"]:
        if key not in affected:
            raise ValueError("Cannot remove an unrelated topic.")
        (root / "wiki" / f"{slug(key)}.md").unlink()
        del topics[key]
    if affected - seen - set(answer["remove"]):
        raise ValueError("Affected topic left unreviewed: " + str(affected - seen - set(answer["remove"])))
    existing = set(rules(root, "HEAD"))
    for item in answer["proposals"]:
        key = slug(item["id"])
        if key in existing:
            raise ValueError("A rule with this ID already exists: " + key)
        refs = references(item)
        tags = item["applies_to"]
        if (
            not corroborated(refs, projects, topics)
            or not isinstance(tags, list)
            or not tags
            or not all(re.fullmatch(r"[a-z][a-z0-9-]*|\*", t) for t in tags)
        ):
            raise ValueError("A proposal needs scope and distinct primary documents from two projects.")
        title = plain(item["title"])
        if "\n" in title:
            raise ValueError("Proposal title must be one line.")
        dump(
            root / "standards/proposed" / f"{key}.md",
            f"+++\nversion = 1\napplies_to = {json.dumps(tags)}\n"
            f"{evidence_header(refs, projects)}+++\n\n# {title}\n\n{plain(item['rule'])}\n",
        )
        existing.add(key)
    write_indexes(root, projects, topics)
    with (root / "wiki/log.md").open("a") as f:
        f.write(
            f"\n- From `{git(root, 'rev-parse', '--short=12', 'HEAD')}` — {len(changes)} source changes · {len(seen)} topics updated · {len(answer['remove'])} removed · {len(answer['proposals'])} proposals.\n"
        )
    dump(root / "state/manifest.json", {"projects": projects, "topics": topics})


def safe_checkout(root):
    for folder in ("knowledge.toml", "wiki", "standards", "library", "state", "recipes", "templates"):
        p = root / folder
        if p.is_symlink() or any(x.is_symlink() for x in p.rglob("*")):
            raise ValueError("Symlinks are not supported in managed paths.")


@contextmanager
def checked_draft(root, base, default, title, change, extra=()):
    """Check a proposed commit in an isolated clone before exposing a branch."""
    with tempfile.TemporaryDirectory() as td:
        scratch = Path(td) / "proposal"
        subprocess.run(
            ["git", "clone", "-q", "--no-local", "--single-branch", "-b", default, str(root), str(scratch)],
            check=True,
        )
        if git(scratch, "rev-parse", "HEAD") != base:
            raise ValueError("Default branch changed, retry.")
        safe_checkout(scratch)
        change(scratch)
        git(
            scratch,
            "add",
            "--",
            "wiki",
            "standards",
            *extra,
            "state",
            *(["library"] if (scratch / "library").exists() else []),
        )
        git(
            scratch,
            "-c",
            "user.name=Knowledge curator",
            "-c",
            "user.email=curator@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            title,
        )
        check(scratch, "HEAD")
        if published(root) != base:
            raise ValueError("Base revision changed. Retry against current main.")
        yield scratch


def branch(root, base, name, title, change, submit=False, *, deterministic=True):
    default = config(root)["knowledge"]["branch"]
    if submit:
        cfg = config(root)
        remote = os.getenv("KNOWLEDGE_REPO", cfg["knowledge"].get("repository", ""))
        if (
            remote != cfg["knowledge"].get("repository")
            or os.getenv("KNOWLEDGE_HOST", cfg["collection"]["provider"]) != cfg["collection"]["provider"]
        ):
            raise ValueError("Refusing to submit to an unexpected knowledge repository.")
        host, _, revision = destination(cfg)
        if base != revision or git(root, "status", "--porcelain", "--", "knowledge.toml"):
            raise ValueError("Use the current default commit and clean configuration for submission.")
        current = host.pending(remote, name, default)
        if current:
            return current
    ref = "refs/heads/" + name
    exists = git(root, "branch", "--list", name)
    if exists:
        if git(root, "rev-list", "-1", "--parents", ref).split()[1:] != [base]:
            raise ValueError(
                "A review branch with a different parent already exists. Inspect it before retrying."
            )
        check(root, ref)
    # Never re-run a custom editor merely to retry a review. Deterministic drafts,
    # especially reviewed work imports, must still match the entire intended tree.
    if not exists or deterministic:
        with checked_draft(root, base, default, title, change) as scratch:
            if exists:
                if git(root, "rev-parse", ref + "^{tree}") != git(scratch, "rev-parse", "HEAD^{tree}"):
                    raise ValueError("Existing review branch has different contents. Inspect it before retrying.")
            else:
                git(root, "fetch", "--no-write-fetch-head", "--no-tags", "-q", str(scratch), "HEAD:" + ref)
    if submit:
        paths = git(root, "diff", "--name-only", base + "..." + name).splitlines()
        allowed = (
            ("wiki/", "state/")
            if name.startswith(("curate/", "repair/"))
            else ("library/",)
            if name.startswith("import/")
            else ("standards/",)
        )
        if not paths or any(not path.startswith(allowed) for path in paths):
            raise ValueError("Unexpected review scope. No push performed.")
        return host.submit(root, remote, name, default, title)
    return name


def inventory(rows):
    return {
        name: (p["branch"], p["files"], p.get("starter", False), p.get("evidence")) for name, p in rows.items()
    }


def sync(root=ROOT, submit=False, ask=None, *, draft=None):
    base = published(root)
    old = check(root, base)
    settings = config(root)
    if submit and settings["collection"]["provider"] == "local":
        raise ValueError("Choose a hosted collection before submitting reviews from CI.")
    projects, changes = scan(settings, root, old["projects"])
    for row in projects.values():
        row["provider"] = settings["collection"]["provider"]

    fingerprint = inventory(projects)
    if not changes and fingerprint == inventory(old["projects"]):
        if settings.get("review", {}).get("repair_indexes", True):
            fix = repair(root, submit)
            if fix:
                return fix
        return "No document changes. No model call."
    digest = hashlib.sha256(json.dumps([base, projects], sort_keys=True).encode()).hexdigest()[:12]

    def apply(scratch):
        if not changes:
            answer = {"topics": [], "remove": [], "proposals": []}
        elif draft is not None:
            answer = draft(old, projects, changes)
        else:
            answer = edit(
                scratch,
                dict(old, projects=projects),
                changes,
                list(rules(scratch, "HEAD").values()),
                **({"ask": ask} if ask else {}),
            )
        update(scratch, old, projects, changes, answer, custom=ask is not None or draft is not None)

    return branch(
        root,
        base,
        "curate/" + digest,
        f"Curate {len(changes)} document changes across {len(projects)} projects"
        if changes
        else f"Refresh source references across {len(projects)} projects",
        apply,
        submit,
        deterministic=ask is None and draft is None,
    )


def propose(key, root=ROOT, submit=False):
    base = published(root)
    r = rules(root, base)[slug(key)]
    if r["status"] != "proposed":
        raise ValueError("Only a proposal can be promoted.")
    current = check(root, base)
    evidence = r.get("sources", [])
    if not eligible(evidence, current, library.catalog(root, base), r.get("source_blobs")):
        raise ValueError("Check the proposal: evidence changed or no longer qualifies.")

    def apply(scratch):
        dest = scratch / "standards/accepted" / f"{key}.md"
        dest.parent.mkdir(parents=True, exist_ok=True)
        (scratch / "standards/proposed" / f"{key}.md").rename(dest)

    return branch(
        root, base, "standard/" + key + "-" + base[:8], "Review adoption: " + r["title"], apply, submit
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["sync", "propose", "check", "build"])
    parser.add_argument("id", nargs="?")
    parser.add_argument(
        "--submit",
        action="store_true",
        help="Push a review branch and open a PR/MR in the configured knowledge repository",
    )
    args = parser.parse_args()
    if args.action == "sync":
        print(sync(submit=args.submit))
    elif args.action == "propose":
        print(propose(args.id or "", submit=args.submit))
    elif args.action == "check":
        check(ROOT, "HEAD")
        print("Source references and standard states checked.")
    else:
        from portal import build

        print(build())
