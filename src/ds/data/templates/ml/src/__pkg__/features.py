"""Feature engineering."""


def build_features(records: list[dict]) -> list[dict]:
    """Add each member's share of the total value."""
    total = sum(row["value"] for row in records)
    return [
        {"member": row["member"], "value": row["value"], "share": round(row["value"] / total, 6) if total else 0.0}
        for row in records
    ]
