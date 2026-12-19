"""Read guidance for a project. An optional creation receipt is a baseline, not a compliance claim."""

import argparse
import json
import math
import re
import subprocess
from collections import Counter
from pathlib import Path

import library
from knowledge import (
    ROOT,
    TYPES,
    applies,
    config,
    read,
    rules,
    slug,
    source_trail,
    trail_markdown,
    verified_revision,
)

SKIP = {
    "the",
    "and",
    "our",
    "how",
    "with",
    "from",
    "this",
    "that",
    "their",
    "which",
    "when",
    "for",
    "are",
    "should",
    "would",
    "will",
    "have",
    "must",
    "about",
    "could",
    "new",
    "some",
    "what",
    "use",
    "before",
    "after",
    "there",
    "does",
    "need",
    "into",
}


def tokens(text):
    # Preserve issue identifiers even when both halves are shorter than a keyword.
    yield from re.findall(r"\b[a-z][a-z0-9]*-[0-9]+\b", text.casefold())
    for w in re.findall(r"[a-z0-9]{3,}|\b(?:ai|bi|cd|ci|db|ml|qa|ui|ux)\b", text.casefold()):
        if w in SKIP:
            continue
        if w.endswith("ies"):
            w = w[:-3] + "y"
        elif w.endswith("s") and not w.endswith("ss"):
            w = w[:-1]
        if len(w) > 5 and w.endswith("ing"):
            w = w[:-3]
        if len(w) > 3 and w.endswith("e"):
            w = w[:-1]
        if w in ("retryabl", "retried"):
            w = "retry"
        yield w


def tokenize(text):
    return set(tokens(text))


def rank_references(catalog, issues, query):
    """Rare terms and matches in titles count more than repetition in a long manual."""
    if not query:
        return []
    counts = {}
    freq = Counter()
    for key, r in catalog.items():
        if r["status"] in library.HISTORICAL or set(issues[key]).intersection(
            library.INACTIVE
        ):
            continue
        body = Counter(tokens(r["body"]))
        labels = tokenize(r["title"] + " " + r["document"])
        counts[key] = (body, labels)
        freq.update(query.intersection(set(body) | labels))
    if not counts:
        return []
    avg = max(1, sum(sum(body.values()) for body, _ in counts.values()) / len(counts))
    result = []
    for key, (body, labels) in counts.items():
        score = 0
        for word in query.intersection(set(body) | labels):
            idf = math.log(1 + (len(counts) - freq[word] + 0.5) / (freq[word] + 0.5))
            hits = body[word]
            score += idf * (
                hits * 2.2 / (hits + 1.2 * (0.25 + 0.75 * sum(body.values()) / avg)) + 3 * (word in labels)
            )
        if score > 0:
            result.append((-score, key))
    return result


def guidance(root, ref, kind, query="", baseline=None):
    """One selection for a new starter, a returning team and a local agent."""
    if not isinstance(kind, str) or kind not in TYPES or not isinstance(query, str):
        raise ValueError("Choose a project type and describe the work.")
    if baseline is not None:
        if not isinstance(baseline, dict) or any(type(v) is not int or v < 1 for v in baseline.values()):
            raise ValueError("Expected a map of standard IDs to positive versions.")
        for key in baseline:
            slug(key)
    accepted, skipped, changes = [], [], []
    pending = dict(baseline or {})
    for key, rule in rules(root, ref).items():
        before = pending.pop(key, None)
        matches = applies(rule, kind)
        if rule["status"] == "accepted" and matches:
            accepted.append(rule)
            after = rule["version"]
            if baseline is None or before == after:
                continue
            change = "New" if before is None else ("Updated" if before < after else "Check version")
        else:
            change = rule["status"].capitalize() if matches else "Different project type"
            skipped.append({"id": key, "title": rule["title"], "reason": change})
            if before is None:
                continue
            after = None
        changes.append({"id": key, "title": rule["title"], "before": before, "after": after, "change": change})
    for key, before in pending.items():
        changes.append({"id": key, "title": key, "before": before, "after": None, "change": "Not found"})

    data = read(root, ref, "state/manifest.json")
    topics = data["topics"]
    catalog = library.catalog(root, ref)
    issues = library.flags(catalog, config(root).get("review", {}).get("stale_days", 180) if catalog else 180)

    words = tokenize(query)
    matches = rank_references(catalog, issues, words)
    refs = [
        {
            "id": k,
            "title": catalog[k]["title"],
            "status": catalog[k]["status"],
            "warnings": issues[k],
            "source": catalog[k]["source"],
        }
        for _, k in sorted(matches)[:5]
    ]
    topic_flags = library.flags(topics, config(root).get("review", {}).get("stale_days", 180) if root else 180)
    topics = {
        k: v
        for k, v in topics.items()
        if not library.INACTIVE.intersection(topic_flags[k])
    }
    scores = {
        key: len(words.intersection(tokenize(t["title"] + " " + t["summary"]))) for key, t in topics.items()
    }
    related = sorted((k for k in topics if scores[k]), key=lambda k: (-scores[k], k))[:4]
    # Direct matches first. Fill spare slots from the same primary evidence, not an entire repo.
    evidence = {
        src
        for k in related
        for src in topics[k]["sources"]
        if src.split(":", 1)[-1] not in {"README.md", "docs/wiki.md"}
    }
    nearby = [k for k, t in topics.items() if k not in related and evidence.intersection(t["sources"])]
    related.extend(nearby[: 4 - len(related)])
    # Rank original project material separately. A guide can answer a question even
    # if the curator did not include that detail in a topic summary.
    cited = {s.split(":", 1)[0] for k in related for s in topics[k]["sources"]}
    matches = []
    for name, project in data.get("projects", {}).items():
        trail = project.get("evidence", {})
        searchable = " ".join([name, *project["files"], *trail.get("targets", {}),
                               *trail.get("passages", []), *trail.get("overview", {}).values()])
        score = len(words.intersection(tokenize(searchable)))
        if score or name in cited:
            matches.append((-score, name))
    sources = [source_trail(name, data["projects"][name]) for _, name in sorted(matches)[:4]]
    return {
        "revision": ref,
        "type": kind,
        "accepted": accepted,
        "skipped": skipped,
        "changes": changes if baseline is not None else None,
        "topics": [{"id": key, **topics[key], "warnings": topic_flags[key]} for key in related],
        "sources": sources,
        "references": refs,
        "index": [t["title"] for t in topics.values()][:8] if not related else [],
    }


def review(data, root=ROOT):
    if not isinstance(data, dict) or ("standards" in data and data["standards"] is None):
        raise ValueError("Select a project receipt or choose a type.")
    query = f"{data.get('project', '')} {data.get('purpose', '')}"
    return guidance(root, verified_revision(root), data.get("scaffold"), query, data.get("standards"))


def report(info):
    yield f"# {TYPES[info['type']]} · knowledge {info['revision'][:8]}"
    if info["changes"] is not None:
        yield "\n## Since creation (versions only, not a code audit)"
        for row in info["changes"]:
            yield f"- {row['change']}: {row['title']} ({row['before'] or '—'} → {row['after'] or '—'})"
        if not info["changes"]:
            yield "No version or scope changes."
    yield "\n## Applicable standards"
    for r in info["accepted"]:
        yield f"- {r['title']} v{r['version']} · standards/accepted/{r['id']}.md\n\n{r['rule']}\n"
    if not info["accepted"]:
        yield "None published for this type."
    yield "\n## Evidence · full index: wiki/index.md"
    yield f"Read the checked revision, not a local draft: git show {info['revision']}:wiki/index.md"
    if not info["topics"]:
        yield "No topic match. That does not rule out relevant work."
        if info["index"]:
            yield "Browse the index, including: " + "; ".join(info["index"])
    for topic in info["topics"]:
        yield f"\n{topic['title']} · wiki/{topic['id']}.md\n{topic['summary']}"
        if topic["warnings"]:
            yield "Review: " + ", ".join(topic["warnings"])
        yield "Check sources: " + ", ".join(topic["sources"])
    if info["references"]:
        yield "\n## Reference library · not team policy"
        for r in info["references"]:
            note = ", ".join([r["status"], *r["warnings"]])
            yield f"- {r['title']} ({note}) · library/{r['id']}.md"
    if info["sources"]:
        yield "\n## Project evidence, not policy"
        for trail in info["sources"]:
            yield "\n" + trail_markdown(trail)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="Read team guidance without changing a project.")
    source = cli.add_mutually_exclusive_group(required=True)
    source.add_argument("project", type=Path, nargs="?", help="Project folder or standards.json")
    source.add_argument("--type", choices=TYPES, help="No receipt required")
    cli.add_argument("--purpose", default="", help="Find relevant topics when using --type")
    args = cli.parse_args()
    try:
        data = {"scaffold": args.type, "purpose": args.purpose}
        if args.project:
            path = args.project / "standards.json" if args.project.is_dir() else args.project
            data = json.loads(path.read_text())
            if not isinstance(data, dict) or "standards" not in data:
                raise ValueError("Not a project receipt. Use --type for projects without one.")
        print(*report(review(data)), sep="\n")
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        cli.error(str(error))
