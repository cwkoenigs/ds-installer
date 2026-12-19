"""Print the sample summary: `uv run python scripts/run_analysis.py`."""

import json

from {{pkg}}.analysis import SAMPLE, summarize

if __name__ == "__main__":
    print(json.dumps(summarize(SAMPLE)))
