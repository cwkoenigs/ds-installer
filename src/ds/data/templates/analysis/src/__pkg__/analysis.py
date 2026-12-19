"""Small, dependency-free analysis helpers used by the sample notebook and the smoke test."""

from statistics import mean

SAMPLE = [{"member": "A", "value": 2}, {"member": "B", "value": 5}, {"member": "C", "value": 9}]


def summarize(records: list[dict]) -> dict:
    """Count, sum and mean of the `value` field."""
    values = [row["value"] for row in records]
    return {"count": len(values), "sum": sum(values), "mean": round(mean(values), 4) if values else 0.0}
