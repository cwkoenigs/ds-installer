from {{pkg}}.data import RECORDS
from {{pkg}}.pipeline import run_pipeline


def test_pipeline_summary():
    result = run_pipeline(RECORDS)
    assert (result["count"], result["sum"]) == (3, 16)
    assert result["model"]["kind"] == "mean-baseline"
    assert len(result["predictions"]) == 3
