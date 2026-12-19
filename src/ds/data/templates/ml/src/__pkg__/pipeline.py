"""End-to-end pipeline: features -> train -> predict -> monitor."""

from .features import build_features
from .inference import predict
from .monitoring import check, summarize
from .train import fit


def run_pipeline(records: list[dict]) -> dict:
    features = build_features(records)
    model = fit(features)
    predictions = predict(model, features)
    summary = summarize(records, predictions)
    check(summary)
    return {**summary, "model": model, "predictions": predictions}
