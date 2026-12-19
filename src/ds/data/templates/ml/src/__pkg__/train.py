"""Training: a mean baseline, small enough to verify by hand."""

from statistics import mean


def fit(features: list[dict]) -> dict:
    values = [row["value"] for row in features]
    return {"kind": "mean-baseline", "mean": round(mean(values), 6) if values else 0.0, "rows": len(values)}
