"""Local authenticated workstation companion, never part of Pages."""

import argparse
import json
import mimetypes
import os
import secrets
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

import connection
import creator
import guide
import health
import knowledge
import library
import mirror
import onboard
import portal
from sources import scan

LOCK = threading.Lock()
TOKEN = secrets.token_urlsafe()
SITE = knowledge.ROOT / ".sites/current"
STAMP = None
WORK = False
SELECTION = None


def check_selection():
    anchor = os.environ.get("TK_SELECTED_FROM")
    if anchor and connection.selected(Path(anchor)) != knowledge.ROOT:
        raise ValueError("Wiki selection changed. Restart tk open to load the selected wiki.")
    if not anchor and connection.selected() not in (None, knowledge.ROOT):
        raise ValueError("Wiki selection changed. Restart tk open to load the selected wiki.")
    if connection.saved() != SELECTION:
        raise ValueError("Wiki selection changed. Restart tk preview." if WORK else "Wiki selection changed. Restart tk open.")


def site():
    global STAMP
    if WORK:
        import work

        stamp = work.stamp(knowledge.ROOT)
        if stamp != STAMP or not health.valid(SITE, stamp, True):
            work.build(knowledge.ROOT, SITE, stamp)
            STAMP = stamp
        return SITE
    revision = knowledge.verified_revision()
    stamp = (
        revision,
        tuple(portal.waiting(revision)),
        tuple(p.stat().st_mtime_ns for p in sorted((knowledge.CODE / "web").iterdir())),
        mirror.stamp(knowledge.ROOT),
    )
    if stamp != STAMP or not health.valid(SITE, revision, True):
        portal.build(True, SITE, ref=revision)
    STAMP = stamp
    return SITE


class Handler(BaseHTTPRequestHandler):
    def send(self, data, status=200, kind="application/json"):
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(status)
        for h, v in [
            ("Content-Type", kind),
            ("Content-Length", str(len(raw))),
            ("Cache-Control", "no-store"),
            ("X-Frame-Options", "DENY"),
            ("X-Content-Type-Options", "nosniff"),
            (
                "Content-Security-Policy",
                "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; worker-src blob: 'self'; connect-src 'self'; frame-ancestors 'none'",
            ),
        ]:
            self.send_header(h, v)
        self.end_headers()
        self.wfile.write(raw)

    def valid(self):
        return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

    def do_GET(self):
        if not self.valid():
            return self.send({}, 403)
        name = unquote(urlsplit(self.path).path).lstrip("/")
        if name == "session":
            if WORK:
                import drafting

                return self.send({"token": TOKEN, "agents": [
                    {"name": name, "label": drafting.label(name)} for name in drafting.agents()
                ]})
            return self.send({"token": TOKEN})
        if not name or name.endswith("/"):
            name += "index.html"
        try:
            with LOCK:
                # Search, sitemap and revision requests can arrive before any page reload.
                # Only static theme assets may reuse a build without checking publication.
                asset = name.startswith(("assets/", "static/")) and ".." not in name.split("/")
                if not asset:
                    check_selection()
                root = SITE if asset and (SITE / name).is_file() else site()
                path = (root / name).resolve()
                if root not in path.parents or not path.is_file():
                    return self.send({}, 404)
                body = path.read_bytes()
            self.send(body, kind=mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        except Exception as e:  # noqa: BLE001 — translate errors at the HTTP boundary
            self.send({"error": str(e)[:400]}, 500)

    def do_POST(self):
        origin = f"http://127.0.0.1:{self.server.server_port}"
        if WORK and (self.path != "/draft" or self.headers.get("Origin") != origin):
            return self.send({}, 403)
        if self.headers.get("Origin") not in (None, origin):
            return self.send({}, 403)
        if not self.valid() or self.headers.get("X-Knowledge") != TOKEN:
            return self.send({}, 403)
        try:
            check_selection()
            if WORK:
                import drafting

                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 512 or self.headers.get_content_type() != "application/json":
                    return self.send({"error": "Invalid draft request."}, 400)
                body = json.loads(self.rfile.read(size))
                if (not isinstance(body, dict) or set(body) != {"agent", "stamp"}
                        or body["agent"] not in drafting.NAMES or not isinstance(body["stamp"], str)):
                    return self.send({"error": "Choose an available agent."}, 400)
                try:
                    result = drafting.draft_all(knowledge.ROOT, body["agent"], expected=body["stamp"],
                                            guard=check_selection)
                except drafting.Unavailable as exc:
                    return self.send({"error": str(exc), "unavailable": True}, 400)
                return self.send(result)
            if self.path == "/scan":
                if knowledge.READER:
                    raise ValueError("Read-only connection. Source collection runs in the team's private wiki.")
                revision = knowledge.verified_revision()
                old = knowledge.check(knowledge.ROOT, revision)
                references = library.refresh(knowledge.config(), library.catalog(knowledge.ROOT, revision))
                projects, changes = scan(knowledge.config(), knowledge.ROOT, old["projects"])
                return self.send(
                    {
                        "summary": f"{len(projects)} repositories · {len(changes)} changed documents · {len(references)} changed references · read only",
                        "files": sorted(changes) + ["library/" + key + ".md" for key in sorted(references)],
                    }
                )
            if self.path not in ("/guide", "/projects"):
                return self.send({}, 404)
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 65536:
                return self.send({"error": "Invalid request size."}, 413)
            data = json.loads(self.rfile.read(length))
            if self.path == "/guide":
                return self.send(guide.review(data))
            action = data["action"]
            with LOCK:
                if action == "catalog":
                    result = creator.catalog()
                elif action == "preview":
                    result = creator.plan(data)
                elif action == "create":
                    result = creator.create_project(data)
                elif action == "resume":
                    result = creator.resume_registration(data["name"])
                elif action == "inspect":
                    result = creator.inspect_project(data["name"])
                elif action == "status" and data["name"] in creator.workspace_projects():
                    result = onboard.status(creator.area() / data["name"])
                elif action == "reveal":
                    result = creator.reveal(data["name"])
                else:
                    raise ValueError("Unknown action.")
            self.send(result)
        except Exception as e:  # noqa: BLE001 — translate errors at the HTTP boundary
            if WORK and not isinstance(e, ValueError):
                return self.send({"error": "Drafting stopped. Check local files and retry."}, 400)
            self.send({"error": str(e)[:400]}, 400)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--open", action="store_true")
    p.add_argument("--json", action="store_true", help="Print one JSON ready event when listening.")
    p.add_argument("--work", action="store_true", help="Private draft preview with optional local CLI drafting.")
    p.add_argument("--port", type=int)
    args = p.parse_args()
    WORK = args.work
    SELECTION = connection.activate()
    if WORK:
        import ingest
        import work

        ingest.audience(knowledge.ROOT)
        os.umask(0o077)
        work.prepare(knowledge.ROOT)
        SITE = knowledge.ROOT / ".sites/work"
    if args.port is None:
        args.port = 8785 if WORK else 8775
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    except OSError as exc:
        import errno

        if exc.errno != errno.EADDRINUSE:
            raise
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    site()
    address = f"http://127.0.0.1:{server.server_port}/"
    if args.json:
        print(
            json.dumps({"url": address, "scope": "draft" if WORK else "published", "foreground": True}),
            flush=True,
        )
    else:
        print(("Work draft · " if WORK else "Team knowledge · ") + address, flush=True)
    if args.open:
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
