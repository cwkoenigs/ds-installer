"""Deterministic by default. CI cannot turn a generated claim into policy."""

import hashlib
import json
import re
from pathlib import Path

from library import LEVELS, parse
from safety import safe_text


def record(source, text):
    _, path = source.split(":", 1)
    meta, _, content = parse(text)
    body = safe_text(content or text)
    status = meta.get("status", "reference").lower()
    if status not in LEVELS:
        status = "reference"
    heading, _, rest = body.partition("\n")
    title = (
        heading.removeprefix("# ").strip() if heading.startswith("# ") else Path(path).stem.replace("-", " ")
    )
    key = re.sub("[^a-z0-9]+", "-", Path(path).stem.lower()).strip("-")[:48] or "document"
    digest = hashlib.sha256(source.encode()).hexdigest()[:12]
    if heading.startswith("# ") and rest.strip():
        body = rest.strip()
    summary = " ".join(body.partition("\n\n")[0].split())[:270] or title
    signals = {
        "status": status,
        "date": meta.get("reviewed", meta.get("date", "")),
        "expires": meta.get("expires", ""),
        "key": meta.get("knowledge_key", ""),
    }
    for field in ("date", "expires"):
        if signals[field] and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", signals[field]):
            raise ValueError(f"Invalid {field} metadata in {source}.")
    if signals["key"] and not re.fullmatch(r"[\w.-]{1,100}", signals["key"]):
        raise ValueError("Invalid knowledge_key in " + source)
    return {
        "signals": signals,
        "id": "doc-" + key + "-" + digest,
        "title": title[:150] or key,
        "body": body,
        "summary": summary,
        "sources": [source],
    }


def edit(root, old, changes, rules, ask=None):
    if ask is not None:  # injection point for a tested, trusted editor; never configured from project data
        data = json.dumps({"changes": changes, "standards": rules, "topics": old["topics"]})
        return json.loads(ask((root / "AGENTS.md").read_text(), data))
    affected = {k: t for k, t in old["topics"].items() if set(t["sources"]) & changes.keys()}
    prior = {}
    for key, topic in affected.items():
        if len(topic["sources"]) != 1:
            raise ValueError(
                f"Source for shared topic {key} changed. Review this synthesis before replacing it."
            )
        prior[topic["sources"][0]] = key
    result = {"topics": [], "remove": [], "proposals": []}
    for src, text in sorted(changes.items()):
        repo, path = src.split(":", 1)
        if (
            not text
            or not text.strip()
            or (old["projects"].get(repo, {}).get("starter") and path in ("README.md", "docs/wiki.md"))
        ):
            if src in prior:
                result["remove"].append(prior[src])
            continue
        page = record(src, text)
        if src in prior:
            page["id"] = prior[src]
        result["topics"].append(page)
    return result
