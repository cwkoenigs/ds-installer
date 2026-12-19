import json

from {{pkg}}.job import main


def test_job_prints_the_summary(capsys):
    assert main() == 0
    assert json.loads(capsys.readouterr().out) == {"count": 3, "sum": 16, "status": "complete"}
