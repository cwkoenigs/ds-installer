"""Make two independent synthetic source repos; never modify an existing directory."""

import subprocess as sp
import sys
from pathlib import Path

base = Path(sys.argv[1]).resolve()
base.mkdir(parents=True, exist_ok=True)
for name, branch, docs in [
    (
        "dispatch-report",
        "main",
        {
            "README.md": "# Dispatch report\n\nOperations uses yesterday’s shipments to plan shifts. This is a synthetic example.",
            "docs/notes/missing-closeout.md": "# Missing closeout\n\nA failed transfer dropped West from the report. Filling the gap with zero made a busy depot look idle. Dispatch now marks the report incomplete until the missing closeout arrives. A closed depot sends an explicit zero.",
            "docs/runbooks/delivery.md": "# Escalation\n\nDispatch owns the report. Request a corrected closeout and replace the affected batch rather than appending a duplicate.",
        },
    ),
    (
        "order-forecast",
        "trunk",
        {
            "README.md": "# Order forecast\n\nThe forecasting team estimates tomorrow’s warehouse demand. Synthetic example, not a live deployment.",
            "docs/contracts/daily-units.md": "# Daily units\n\nOrders Data owns this feed. Each active warehouse reports exactly one nonnegative integer unit count per local date by 07:30 America/Chicago the next morning. A real zero counts. A missing row is unknown. Hold the batch and ask Orders Data for a correction, then rerun for the original cutoff.",
            "docs/experiments/forecast.md": "# Forecast comparison\n\nOn 28 synthetic predictions, a seven-day trailing mean achieved MAE 18.43 units versus 25.64 for 28 days. Both missed Sunday closures. This does not support a production launch.",
        },
    ),
]:
    p = base / name
    p.mkdir()

    def git(*args, p=p):
        sp.run(
            [
                "git",
                "-C",
                str(p),
                "-c",
                "core.hooksPath=/dev/null",
                "-c",
                "user.name=Example team",
                "-c",
                "user.email=example@example.invalid",
                "-c",
                "commit.gpgsign=false",
                *args,
            ],
            check=True,
        )

    git("init", "-q", "-b", branch)
    for path, text in docs.items():
        f = p / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text + "\n")
    git("add", ".")
    git("commit", "-qm", "Record sample evidence")
    git("switch", "-qc", "experiment/earlier-deadline")
    (p / "docs/experimental.md").write_text("Unmerged draft. The deadline is 03:15.\n")
    git("add", ".")
    git("commit", "-qm", "Experiment only: earlier deadline")
    git("switch", "-q", branch)
