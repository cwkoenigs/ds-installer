"""Runtime recovery for owned output only. A successful build must be usable before it replaces anything."""

import hashlib
import json
import os
import shutil
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

SEAL = "build-info.json"


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = []
        self.ids = set()

    def handle_starttag(self, tag, attrs):
        item = dict(attrs)
        if item.get("id"):
            self.ids.add(item["id"])
        if tag in ("a", "link", "script", "img"):
            url = item.get("href") or item.get("src")
            if url:
                self.urls.append(url)


def inspect(folder, local=False, *, preview=False):
    required = (
        ("index.html", "sources/index.html", "static/draft.js", "search.json")
        if preview
        else (
            "index.html",
            "wiki/index.html",
            "standards/index.html",
            "library/index.html",
            "health/index.html",
            "search.json",
        )
    )
    for f in required:
        if not (folder / f).is_file() or not (folder / f).stat().st_size:
            raise ValueError("Build incomplete: " + f)
    if not json.loads((folder / "search.json").read_text()):
        raise ValueError("Empty search index.")
    if not local and any((folder / "static" / s).exists() for s in ("site.js", "guide.js", "create.js", "draft.js")):
        raise ValueError("Workstation scripts in hosted build.")
    pages = {}
    for page in folder.rglob("*.html"):
        parser = Links()
        parser.feed(page.read_text())
        pages[page] = parser
    for page, parsed in pages.items():
        for link in parsed.urls:
            url = urlparse(urljoin("https://check.invalid/" + page.relative_to(folder).as_posix(), link))
            if url.scheme not in ("http", "https", "mailto", "tel", "data"):
                raise ValueError("Unsafe link on " + str(page.relative_to(folder)))
            if url.netloc != "check.invalid":
                continue
            dest = folder / unquote(url.path).lstrip("/")
            if dest.is_dir():
                dest /= "index.html"
            if not dest.is_file() or (
                dest in pages and url.fragment and unquote(url.fragment) not in pages[dest].ids
            ):
                raise ValueError("Broken internal link on " + str(page.relative_to(folder)) + ": " + link[:150])
    return len(pages)


def hashes(folder):
    result = {}
    for f in sorted(folder.rglob("*")):
        if f.is_symlink():
            raise ValueError("Symlinks are not valid site assets")
        if f.is_file() and f != folder / SEAL:
            result[f.relative_to(folder).as_posix()] = hashlib.sha256(f.read_bytes()).hexdigest()
    return result


def valid(folder, ref, local=False):
    try:
        if folder.is_symlink() or not (folder / SEAL).is_file():
            return False
        seal = json.loads((folder / SEAL).read_text())
        return (
            seal["revision"] == ref
            and seal["local"] is local
            and "index.html" in seal["files"]
            and "search.json" in seal["files"]
            and seal["files"] == hashes(folder)
        )
    except (OSError, KeyError, TypeError, ValueError):
        return False


def owned(folder):
    """Recover a missing manifest only for the same directory we installed."""
    if not folder.is_dir() or folder.is_symlink():
        return False
    try:
        info = folder.stat()
        marker = folder.parent / ("." + folder.name + ".owner")
        if (
            marker.is_file()
            and not marker.is_symlink()
            and marker.read_text() == f"{info.st_dev}:{info.st_ino}"
        ):
            return True
        if (folder / SEAL).is_symlink():
            return False
        seal = json.loads((folder / SEAL).read_text())
        return (
            isinstance(seal["revision"], str)
            and type(seal["local"]) is bool
            and isinstance(seal["files"], dict)
            and {"index.html", "search.json"}.issubset(seal["files"])
        )
    except (ValueError, TypeError, KeyError, OSError):
        return False


def mark(folder):
    marker = folder.parent / ("." + folder.name + ".owner")
    if marker.is_symlink():
        raise ValueError("Unsafe owner marker.")
    info = folder.stat()
    marker.write_text(f"{info.st_dev}:{info.st_ino}")


def install(candidate, output, ref, local, *, preview=False):
    output = Path(output)
    if output.is_symlink():
        raise ValueError("Refusing a symlink output.")
    pages = inspect(candidate, local, preview=preview)
    (candidate / SEAL).write_text(
        json.dumps(
            {"revision": ref, "local": local, "pages": pages, "files": hashes(candidate)}, sort_keys=True
        )
    )
    if not valid(candidate, ref, local):
        raise ValueError("Candidate failed site integrity check.")
    previous = output.with_name("." + output.name + ".previous")
    if previous.is_symlink() or any(
        (p.parent / ("." + p.name + ".owner")).is_symlink() for p in (previous, output)
    ):
        raise ValueError("Unsafe recovery directory.")
    if not output.exists() and owned(previous):
        previous.rename(output)
    if output.exists():
        if not owned(output) and any(output.iterdir()):
            raise ValueError("Not an owned site directory: " + str(output))
        if previous.exists():
            if not owned(previous):
                raise ValueError("Unrecognized recovery directory.")
            shutil.rmtree(previous)
        if any(output.iterdir()):
            output.rename(previous)
            mark(previous)
        else:
            output.rmdir()
    try:
        os.replace(candidate, output)
        mark(output)
    except BaseException:
        if previous.exists() and not output.exists():
            previous.rename(output)
        raise
    return output
