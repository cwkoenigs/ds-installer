"""Untrusted content enters as text, never executable markup or instructions."""

import html
import re
from pathlib import PurePosixPath
from urllib.parse import urlsplit

_SECRET = re.compile(
    r"-----BEGIN (?:[A-Z ]+ )?PRIVATE KEY-----"
    # A token starts a word: ask-ai-... or task-4-... in prose is not an sk- key.
    r"|\b(?:gh[pousr]_|github_pat_|glpat-|sk-(?:proj-)?)[\w-]{18,}"
    r"|\bAKIA[A-Z0-9]{16}|https?://[^\s/]+:[^\s/]+@|\bxox[baprs]-[\w-]{14,}"
    r"|(?im:^\s*(?:password|api[_-]?key|access[_-]?token|private[_-]?key|client[_-]?secret)\s*[:=]\s*['\x22]?[\w/+.-]{12,})"
)
_PRIVATE = {
    "communications",
    "private",
    "rendered",
    "drafts",
    "secrets",
    "credentials",
    "node_modules",
    "vendor",
}


def safe_path(path):
    p = PurePosixPath(path)
    return (
        not p.is_absolute()
        and p.as_posix() == path
        and bool(p.parts)
        and len(path) <= 450
        and all(
            part.isprintable()
            and not part.startswith(".")
            and part.lower() not in _PRIVATE
            and not re.search(r"[\\:`<>\[\]{}|#?%]", part)
            for part in p.parts
        )
    )


def screen(text, key, limit=524288):
    if len(text.encode()) > limit:
        raise ValueError(f"Over the document size limit: {key}. Split or explicitly exclude it.")
    if "\x00" in text or _SECRET.search(text):
        raise ValueError(
            f"Blocked binary or suspected secret in {key}. Review the original; no content logged."
        )
    return text


def safe_text(text, strip=True):
    """Keep headings/lists and code formatting, remove active links, HTML, embeds and includes.

    Every rule works within a line, so strip=False keeps the line count for line anchors.
    """
    text = re.sub(r"!?\[([^\]\n]*)\]\([^)\n]*\)", r"\1", text)
    text = html.escape(text, quote=False)
    for old, new in [
        ("[", "&#91;"),
        ("]", "&#93;"),
        ("{", "&#123;"),
        ("}", "&#125;"),
        ("~~~", "&#126;&#126;&#126;"),
    ]:
        text = text.replace(old, new)
    text = re.sub(r"(?m)^(\s*```+).*?$", r"\1", text)
    return text.strip() if strip else text


def safe_origin(value, *, path=False):
    u = urlsplit(value)
    if (
        u.scheme != "https"
        or not u.hostname
        or not re.fullmatch(r"[a-zA-Z0-9.-]+(?::[0-9]{1,5})?", u.netloc)
        or u.query
        or u.fragment
        or (not path and u.path not in ("", "/"))
        or not re.fullmatch(r"[/a-zA-Z0-9_.-]*", u.path)
        or ".." in u.path.split("/")
    ):
        raise ValueError("Expected an HTTPS address without credentials, query or fragment.")
    return value.rstrip("/")
