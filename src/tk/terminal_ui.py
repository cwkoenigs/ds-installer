"""Small terminal-only presentation helpers. Keep display escapes out of data."""

import html
import os
import re
import shutil
import sys
import textwrap

from terminal_tokens import GLYPHS, INDENT, LABEL, PALETTE, WIDTH
from work import CITE, source_name

MODE = "auto"


def printable(value):
    return "".join(c if c.isprintable() else " " for c in str(value))


def paint(text, role="text", *, bold=False, stream=None):
    if MODE == "never" or (
        MODE == "auto"
        and (os.getenv("NO_COLOR") or os.getenv("TERM") == "dumb" or not (stream or sys.stdout).isatty())
    ):
        return text
    codes = ["1"] if bold or role == "strong" else []
    if role in PALETTE:
        dark, light, ansi = PALETTE[role]
        if os.getenv("COLORTERM", "").lower() in ("truecolor", "24bit"):
            rgb = bytes.fromhex((light if os.getenv("DS_THEME") == "light" else dark)[1:])
            codes.extend(["38", "2", *map(str, rgb)])
        else:
            codes.append(str(ansi))
    return f"\033[{';'.join(codes)}m{text}\033[0m" if codes and text else text


def width():
    return min(WIDTH, max(32, shutil.get_terminal_size((WIDTH, 24)).columns))


def labelled(label, value):
    label = printable(label)
    role = {
        "accepted": "ok",
        "created": "ok",
        "saved": "ok",
        "drafted": "ok",
        "stopped": "warn",
        "published": "ok",
        "warning": "warn",
        "review": "warn",
        "draft": "warn",
        "preview": "warn",
        "cancelled": "warn",
        "no matches": "warn",
        "next": "strong",
    }.get(label, "accent")
    pad = max(LABEL, len(label)) + 1
    value_role = (
        "muted" if label in ("path", "revision") else role if role in ("ok", "warn", "strong") else "text"
    )
    for n, line in enumerate(
        textwrap.wrap(printable(value), width=width() - INDENT - pad, break_on_hyphens=False) or [""]
    ):
        title = paint(label.ljust(pad), role, bold=True) if not n else " " * pad
        print(" " * INDENT + title + paint(line, value_role))


def prompt(label):
    return " " * INDENT + paint(GLYPHS["prompt"] + " " + label, "strong") + " "


def home():
    print("  " + paint("tk", "ok", bold=True) + GLYPHS["sep"] + paint("Team Knowledge", bold=True))
    for title, items in (
        (
            "Use the wiki",
            [
                ("find", "Search published knowledge"),
                ("check", "Check standards for this project"),
                ("open", "Open the team wiki"),
            ],
        ),
        (
            "Work on a project",
            [("new", "Preview and create a project"), ("record", "Save a finding in this project")],
        ),
        (
            "Your workspace",
            [
                ("ingest", "Add documents, a folder or a repository and draft pages"),
                ("preview", "Read the draft and its citations"),
                ("draft", "Write cited drafts using the installed agent CLI"),
                ("adopt", "Use or create a local wiki folder"),
                ("connect", "Read a remote wiki by HTTPS URL"),
                ("init", "Owner: set up an empty repository"),
                ("status", "Show the current wiki and project"),
                ("disconnect", "Clear the saved reader URL on this Mac"),
            ],
        ),
    ):
        print()
        paragraph(title, "strong", indent=INDENT)
        for name, description in items:
            print("    " + paint(f"tk {name}".ljust(15), "ok") + description)
    print()
    paragraph("Start with tk ingest and drag documents or a folder into Terminal.", "strong", indent=INDENT)
    paragraph("Use tk COMMAND --help for options, or --json for agents.", "muted", indent=INDENT)


def help_text(text):
    def decorate(line):
        if line.startswith("usage:"):
            return paint("usage:", "accent") + " " + paint(line[7:], "strong")
        if line.endswith(":") and not line.startswith(" "):
            return paint(line, "strong")
        return re.sub(
            r"^( {2,4})([a-z][a-z-]+|--?[a-z-]+(?:, --[a-z-]+)?)(?= |$)",
            lambda m: m[1] + paint(m[2], "ok", bold=True),
            line,
        )

    return "\n".join(map(decorate, text.splitlines())) + "\n"


def paragraph(text, role="text", *, indent=4, bold=False):
    """Wrap plain text first; ANSI escapes must not count toward line width."""
    for line in textwrap.wrap(printable(text), width=width() - indent, break_on_hyphens=False):
        print(" " * indent + paint(line, role, bold=bold))


def article(item):
    """Show short in-text citations. Preserve document IDs in machine output."""
    refs = {}

    def cite(m):
        key = m.groups()
        return f"[{refs.setdefault(key, len(refs) + 1)}]"

    text = html.unescape(item.get("body", item["excerpt"]))
    text = CITE.sub(cite, text)
    if "body" not in item:
        text = textwrap.shorten(text, width=220, placeholder=" …")
    for line in text.splitlines():
        line = printable(line).strip()
        if not line or line == "# " + item["title"]:
            continue
        if line.startswith("#"):
            print()
            paragraph(line.lstrip("# "), "strong")
            continue
        line = re.sub(r"\*\*(.+?)\*\*", r"\1", line)
        for part in textwrap.wrap(line, width=width() - 4, break_on_hyphens=False):
            print(
                "    "
                + re.sub(
                    r"\[\d+\]|\b\d{1,2}:\d\d(?: [AP]M)?\b|`[^`]+`",
                    lambda m: paint(m[0], "warn" if m[0][0].isdigit() else "accent", bold=True),
                    part,
                )
            )
    if refs:
        print()
        for (_, doc, locator), n in refs.items():
            paragraph(f"[{n}] {doc} / {locator}", "accent")


def search(data):
    draft = data["scope"] == "draft"
    count = len(data["results"])
    private = data["scope"] == "inputs"
    header = "private inputs · not policy" if private else "local drafts" if draft else "published wiki"
    print(
        "  "
        + paint(header, "warn" if draft or private else "ok", bold=True)
        + GLYPHS["sep"]
        + f"{count} result"
        + ("" if count == 1 else "s")
    )
    for issue in data.get("issues", []):
        labelled("warning", issue)
    notices = data.get("notices", [])
    for note in notices[:2]:
        labelled("review", note)
    if len(notices) > 2:
        labelled("review", f"{len(notices) - 2} more inputs need a reader. See --json for details.")
    for n, item in enumerate(data["results"], 1):
        print()
        label = item["authority"]
        if draft:
            label = {
                "question": "open question",
                "decision": "decision",
                "project": "project",
                "practice": "practice",
            }.get(item.get("kind"), "draft")
        role = "warn" if label == "open question" else "ok" if label == "accepted standard" else "accent"
        paragraph(f"{n}. {label}", role, indent=2, bold=True)
        paragraph(item["title"], bold=True)
        if item.get("source_status"):
            labelled("source", item["source_status"] + " (not team policy)")
        if item.get("version"):
            labelled("version", item["version"])
        if item.get("scope"):
            labelled(
                "applies to", ", ".join(item["scope"]) if isinstance(item["scope"], list) else item["scope"]
            )
        if item["warnings"]:
            labelled("review", ", ".join(item["warnings"]))
        print()
        article(item)
        if item.get("sources") and not item["path"].startswith("project:"):
            labelled("evidence", ", ".join(item["sources"]))
        if private:
            paragraph(source_name(item["document"]), "muted")
        else:
            paragraph(item["path"], "muted")
    if not count:
        labelled("no matches", "try another term or browse with tk " + ("preview" if draft or private else "open"))
