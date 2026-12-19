"""Monitoring: summary numbers and a sanity check for one run."""


def summarize(records: list[dict], predictions: list[dict]) -> dict:
    return {
        "count": len(records),
        "sum": sum(row["value"] for row in records),
        "max_abs_residual": max((abs(p["residual"]) for p in predictions), default=0.0),
    }


def check(summary: dict) -> None:
    if summary["count"] == 0:
        raise ValueError("no input records: refusing to report an empty run as complete")
