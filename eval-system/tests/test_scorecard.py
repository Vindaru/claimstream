import pytest

from evalsys.scorecard import Result, Scorecard


def r(check, passed, score, step="final", run="v1"):
    return Result(run, "claims-crew", "CLM-5003", check, passed, score, "because", 12.0, step)


def test_pass_rate_and_steps():
    card = Scorecard("v1")
    card.add(r("Retrieves the right policy doc", True, 1.0, "policy"))
    card.add(r("No made-up denial codes", False, 0.0, "explain"))
    assert card.pass_rate() == 0.5
    assert card.by_step() == {"policy": 1.0, "explain": 0.0}
    assert [f.check for f in card.failures()] == ["No made-up denial codes"]


def test_rejects_bad_score_and_wrong_run():
    with pytest.raises(ValueError):
        r("x", True, 1.5)
    with pytest.raises(ValueError):
        Scorecard("v1").add(r("x", True, 1.0, run="v2"))
