from {{pkg}}.analysis import SAMPLE, summarize


def test_summarize_sample():
    assert summarize(SAMPLE) == {"count": 3, "sum": 16, "mean": 5.3333}


def test_summarize_empty():
    assert summarize([]) == {"count": 0, "sum": 0, "mean": 0.0}
