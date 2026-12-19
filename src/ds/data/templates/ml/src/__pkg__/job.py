"""Batch entrypoint: `python -m {{pkg}}.job`. Runs the pipeline and prints one JSON summary line."""

import json
import sys

from .data import RECORDS
from .pipeline import run_pipeline


def main() -> int:
    result = run_pipeline(RECORDS)
    print(json.dumps({"count": result["count"], "sum": result["sum"], "status": "complete"}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
