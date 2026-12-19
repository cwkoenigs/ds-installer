"""Service entrypoint: answers every GET with the pipeline summary as JSON, on PORT (default 8501)."""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .data import RECORDS
from .pipeline import run_pipeline


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - http.server API
        body = json.dumps(run_pipeline(RECORDS)).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def main() -> int:
    port = int(os.environ.get("PORT", "8501"))
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()  # noqa: S104 - container endpoint
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
