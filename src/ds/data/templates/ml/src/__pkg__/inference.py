"""Inference with a fitted baseline model."""


def predict(model: dict, features: list[dict]) -> list[dict]:
    return [
        {"member": row["member"], "prediction": model["mean"], "residual": round(row["value"] - model["mean"], 6)}
        for row in features
    ]
