from evalsys.checks import CHECKS
from evalsys.controller import evaluate, headline, main, run_apps
from evalsys.crew import load_claims


def test_one_command_scores_every_case_with_every_check(capsys):
    card = main(["--run-id", "v1"])
    assert len(card.results) == len(load_claims()) * len(CHECKS)
    assert card.pass_rate() == 1.0
    out = capsys.readouterr().out
    assert "REPORT CARD  run=v1" in out and "PASS  No made-up denial codes" in out


def test_headline_tiles():
    h = headline(evaluate("v1", run_apps(load_claims(), ["claims-crew"], "fake-llm-v1")))
    assert h["accuracy"] == 1.0 and h["faithfulness"] == 1.0
    assert 0 <= h["latency_p95_ms"] < 2000
