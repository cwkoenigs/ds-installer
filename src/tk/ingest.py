"""Private inputs for the existing draft workflow. No model call, commit, push or policy change."""

import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import connection
import knowledge as k
import library
import repo_input
import safety
import work

RECEIPT = ".tk-source.json"
TEXT = {".md", ".rst", ".txt", ".csv", ".tsv"}
AGENT_FILES = {"AGENTS.MD", "CLAUDE.MD", "SKILL.MD", "COPILOT-INSTRUCTIONS.MD", "GEMINI.MD"}
# Native, local PDFKit text only. The input is data, never interpolated into code.
PDF_TEXT = """ObjC.import("PDFKit")
function run(argv) {
  const pdf = $.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(argv[0]))
  if (!pdf || !pdf.pageCount || pdf.isLocked) throw Error("Unreadable PDF")
  const pages = []
  let size = 0
  for (let i = 0; i < Number(pdf.pageCount); i++) {
    const text = ObjC.unwrap(pdf.pageAtIndex(i).string) || ""
    if ((size += text.length) > 524288 || i >= 500) throw Error("Large PDF")
    pages.push(text)
  }
  return JSON.stringify(pages)
}"""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def text_of(path):
    """Return searchable text and any reader limitation. Never OCR or guess."""
    ext = path.suffix.lower()
    if ext in TEXT:
        try:
            return safety.screen(path.read_text(encoding="utf-8-sig"), "input document"), ""
        except UnicodeError:
            raise ValueError("Save the text document as UTF-8 and try again.") from None
    if ext == ".pdf" and sys.platform == "darwin":
        try:
            proc = subprocess.run(
                ["/usr/bin/osascript", "-l", "JavaScript", "-e", PDF_TEXT, str(path)],
                check=True,
                capture_output=True,
                timeout=15,
            )
            pages = json.loads(proc.stdout)
        except (OSError, subprocess.SubprocessError, ValueError):
            return "", "PDF text unavailable. Use an approved PDF reader or OCR."
        lines = [f"Page {i}: {text.strip()}" for i, text in enumerate(pages, 1) if text.strip()]
        if not lines:
            return "", "No PDF text found. Use an approved reader with OCR."
        note = "Some pages need visual review or OCR." if len(lines) != len(pages) else ""
        return safety.screen("\n".join(lines), "PDF text"), note
    return "", "Use an approved document reader to interpret this format."


def check_private(root, paths):
    """Require the actual checkout to ignore the private area, including specific destinations."""
    for folder in (work.INPUT, work.DRAFT, ".sites"):
        if (root / folder).is_symlink():
            raise ValueError(f"Linked {folder} is not a private input folder.")
    names = [work.INPUT + "/", work.DRAFT + "/", ".sites/", *paths]
    ignored = subprocess.run(
        ["git", "-C", str(root), "check-ignore", "-z", "--stdin"],
        input=b"".join(os.fsencode(name) + b"\0" for name in names),
        capture_output=True,
        check=False,
    )
    if (
        ignored.returncode
        or len(ignored.stdout.split(b"\0")) - 1 != len(names)
        or k.git(root, "ls-files", "--", work.INPUT, work.DRAFT, ".sites")
    ):
        raise ValueError(
            "Private inputs are not safely ignored. Check the wiki's .gitignore and tracked files."
        )


def audience(root):
    """Do not combine private snapshots from two URL selections in a single checkout."""
    record = connection.saved(root)
    cfg = k.config(root)
    url = (record or {}).get("url")
    if not url and cfg["collection"]["provider"] != "local":
        url = k.repository_url(cfg) + ".git"
    key = digest((url or "local").encode())
    folder = root / work.INPUT
    if folder.is_symlink():
        raise ValueError("Use a real local folder for private inputs.")
    for child in folder.iterdir() if folder.is_dir() else ():
        if child.name.startswith(".") or child.is_symlink() or not child.is_dir():
            continue
        marker = child / RECEIPT
        if marker.is_symlink():
            raise ValueError("Linked input receipts are not supported.")
        if not marker.exists():
            continue
        if not marker.is_file() or marker.stat().st_size > 524288:
            raise ValueError("Check the private input receipt.")
        receipt = json.loads(marker.read_bytes())
        if not isinstance(receipt, dict) or not isinstance(receipt.get("files"), dict):
            raise ValueError("Check the private input receipt.")
        if receipt.get("audience", key) != key:
            raise ValueError(
                "Private inputs belong to another wiki. Reconnect that wiki, or use tk connect . "
                "in a separate wiki clone for this team. No files moved."
            )
    return key


def prior_snapshot(folder):
    """Only replace an intact generated copy. Reject edits, extra files and links."""
    reason = "Local input copy changed. Preserve your edits outside the managed copy before retrying."
    marker = folder / RECEIPT
    if folder.is_symlink() or not folder.is_dir() or marker.is_symlink() or not marker.is_file():
        raise ValueError(reason)
    try:
        info = json.loads(marker.read_bytes())
        expected = info["files"]
        seen = set()
        parents = {str(p) for name in expected for p in Path(name).parents}
        for f in folder.rglob("*"):
            name = f.relative_to(folder).as_posix()
            if f.is_symlink():
                raise ValueError(reason)
            if f.is_dir() and name in parents or name == RECEIPT:
                continue
            if (
                name not in expected
                or not f.is_file()
                or f.stat().st_size > repo_input.MAX_TOTAL
                or digest(f.read_bytes()) != expected[name]
            ):
                raise ValueError(reason)
            seen.add(name)
        if seen != set(expected):
            raise ValueError(reason)
        return info
    except (KeyError, TypeError, json.JSONDecodeError):
        raise ValueError(reason) from None


def store(dest, info, files, dry_run):
    """Install a complete snapshot on one filesystem; recover an interrupted rename on retry."""
    parent = dest.parent
    backup = parent / ("." + dest.name + ".previous")
    if backup.is_symlink() or (backup.exists() and dest.exists()):
        raise ValueError("A previous input backup needs inspection. No files replaced.")
    existing = dest if dest.exists() or dest.is_symlink() else backup
    previous = prior_snapshot(existing) if existing.exists() or existing.is_symlink() else None
    if previous and previous.get("source") != info["source"]:
        raise ValueError("Input identifier collision. No files replaced.")
    change = "unchanged" if previous == info else "updated" if previous else "added"
    if dry_run:
        return change
    if existing == backup and previous:
        backup.rename(dest)
    if previous == info:
        return change
    with tempfile.TemporaryDirectory(dir=parent, prefix=".ingest-") as tmp:
        ready = Path(tmp) / "new"
        ready.mkdir(mode=0o700)
        for name, body in files.items():
            target = ready / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(body)
            target.chmod(0o600)
        k.dump(ready / RECEIPT, info)
        if previous:
            if prior_snapshot(dest) != previous:
                raise ValueError("The input changed during the import. Retry.")
            dest.rename(backup)
        try:
            ready.rename(dest)
        except BaseException:
            if previous and not dest.exists():
                backup.rename(dest)
            raise
        if previous and prior_snapshot(backup) == previous:
            shutil.rmtree(backup)
    return change


def collect(root, source, dry_run=False):
    # Lock before reading: a slower clone must not overwrite a later snapshot.
    if dry_run:
        return _collect(root, source, True)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        return _collect(root, source, False)
    finally:
        os.close(fd)


def documents(root, folder):
    """Every supported document in a plain folder. Hidden files, links and agent instructions stay out."""
    folder = folder.resolve()
    if folder == root or folder.is_relative_to(root) or root.is_relative_to(folder):
        raise ValueError("Choose a folder of originals outside the wiki.")
    found = []
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder)
        if any(part.startswith((".", "~$")) for part in rel.parts) or path.is_symlink() or not path.is_file():
            continue
        if path.suffix.lower() in work.TYPES and path.name.upper() not in AGENT_FILES:
            found.append(path)
    if not found:
        raise ValueError("No supported documents in this folder. Use Markdown, text, PDF or Office files.")
    if len(found) > repo_input.MAX_DOCS:
        raise ValueError(f"More than {repo_input.MAX_DOCS} documents. Choose a smaller folder.")
    return found


def gather(root, sources, dry_run=False):
    """Ingest several sources in one pass. A plain folder (not a Git checkout) supplies each of its documents.

    One unusable document in a folder is skipped with its reason instead of stopping the rest.
    """
    items, skipped = [], []
    for source in sources:
        remote = "://" in source or source.startswith("git@")
        path = None if remote else Path(source).expanduser()
        if path is not None and path.is_dir() and not path.is_symlink() and not (path / ".git").exists():
            for doc in documents(root, path):
                try:
                    items.append(collect(root, str(doc), dry_run))
                except ValueError as exc:
                    skipped.append(f"{doc.relative_to(path.resolve())}: {exc}")
        else:
            items.append(collect(root, source, dry_run))
    if not items:
        raise ValueError(skipped[0] if skipped else "Nothing to ingest.")
    return items, skipped


def _collect(root, source, dry_run):
    owner = audience(root)
    remote = "://" in source or source.startswith("git@")
    path = None if remote else Path(source).expanduser()
    if path is not None:
        if not source or path.is_symlink() or not path.exists():
            raise ValueError("Choose an existing document or Git checkout, not a link.")
        path = path.resolve()
        if path == root or path.is_relative_to(root / work.INPUT) or path.is_relative_to(root / work.DRAFT):
            raise ValueError("Choose an original outside the wiki's inputs and drafts.")
    details = {}
    note = ""
    if path is not None and path.is_file():
        kind, name, identity = "document", path.name, str(path)
        if (
            path.suffix.lower() not in work.TYPES
            or not safety.safe_path(name)
            or name.upper() in AGENT_FILES
            or name.startswith("~$")
        ):
            raise ValueError(
                "Choose a supported document, not hidden files, instructions or executable code."
            )
        safety.screen(name, "filename")
        size = path.stat().st_size
        if not 0 < size <= (repo_input.MAX_FILE if path.suffix.lower() in TEXT else repo_input.MAX_TOTAL):
            raise ValueError("Use a nonempty document up to 16 MiB (512 KiB for text).")
        body = path.read_bytes()
        text, note = text_of(path)
        if path.read_bytes() != body:
            raise ValueError("The source changed while reading. Retry.")
        if path.suffix.lower() in TEXT and not text.strip():
            raise ValueError("The document contains no text.")
        files = {name: body}
    else:
        kind = "repository"
        if remote and not source.startswith("https://"):
            raise ValueError(repo_input.SOURCE_ERROR)
        try:
            identity = connection.normalize(source) if remote else str(path)
        except ValueError:
            raise ValueError(repo_input.SOURCE_ERROR) from None
        if (
            remote
            and k.config(root)["collection"]["provider"] != "local"
            and identity == k.repository_url(k.config(root)) + ".git"
        ):
            raise ValueError("Select a source project, not the team wiki.")
        snapshot = repo_input.read(identity)
        name, files = snapshot["name"], snapshot["files"]
        details = {key: snapshot[key] for key in ("revision", "branch", "ignored")}
    key = digest((kind + "\0" + identity).encode())
    label = re.sub(r"[^a-z0-9]+", "-", Path(name).stem.lower())[:46].strip("-") or kind
    dest = root / work.INPUT / f"{label}-{key[:12]}"
    info = {
        "source": key,
        "audience": owner,
        "kind": kind,
        "files": {n: digest(body) for n, body in files.items()},
        **details,
    }
    paths = [(dest / entry).relative_to(root).as_posix() for entry in [*files, RECEIPT]]
    check_private(root, paths)
    if owner != audience(root):
        raise ValueError("Wiki selection changed. Check tk status and retry.")
    if not dry_run:
        work.prepare(root)
    change = store(dest, info, files, dry_run)
    return {
        "state": change,
        "dry_run": dry_run,
        "kind": kind,
        "wiki": str(root),
        "name": name,
        "count": len(files),
        "paths": sorted(files),
        "folder": str(dest),
        "note": note,
        "published": False,
        "registered": False,
        **details,
    }


def inputs(root):
    """Private search is explicit. Never copy source text into web search, drafts or policy."""
    pages, issues, notices = {}, [], []
    for ident, name in work.inventory(root)[0].items():
        path = root / work.INPUT / name
        if path.stat().st_size > repo_input.MAX_TOTAL:
            issues.append("Oversized input skipped.")
            continue
        try:
            text, note = text_of(path)
        except ValueError:
            issues.append("An input failed the text check. Review it locally.")
            continue
        if note:
            notices.append(f"{path.name}: {note}")
        info = {}
        marker = root / work.INPUT / name.split("/")[0] / RECEIPT
        if "/" in name and marker.is_file() and not marker.is_symlink():
            receipt = json.loads(marker.read_bytes())
            if receipt.get("revision") and receipt.get("files", {}).get(name.partition("/")[2]) == digest(
                path.read_bytes()
            ):
                info["revision"] = receipt["revision"]
        meta, title, body = library.parse(text)
        info.update({field: meta[field] for field in ("date", "expires") if field in meta})
        pages[f"{work.INPUT}/{name}"] = dict(
            title=title or path.name,
            body=body,
            document=name,
            ids=[ident],
            authority="private input",
            status=meta.get("status", "reference"),
            **info,
        )
    return pages, issues, notices
