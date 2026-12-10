from evalsys.controller import evaluate, headline, run_apps
from evalsys.crew import load_claims
from evalsys.history import RunStore, compare

CASES = load_claims()


def run(run_id, model):
    return evaluate(run_id, run_apps(CASES, ["claims-crew"], model))


def test_save_and_load_round_trip(tmp_path):
    card = run("v1", "fake-llm-v1")
    store = RunStore(tmp_path)
    store.save(card, "fake-llm-v1", headline(card))
    record, loaded = store.load("v1")
    assert record["model"] == "fake-llm-v1" and record["headline"]["accuracy"] == 1.0
    assert loaded.results == card.results
    assert [r["run_id"] for r in store.list_runs()] == ["v1"]


def test_v2_regressions_are_caught_and_located():
    cmp = compare(run("v1", "fake-llm-v1"), run("v2", "fake-llm-v2"))
    assert not cmp.ok
    assert set(cmp.regressions) == {"No made-up denial codes", "Correct decision and code", "Faithful explanation"}
    made_up = [r for r in cmp.newly_failing if r.check == "No made-up denial codes"]
    # v2 invents CO-4 on every "not an emergency" ER denial, and the blame lands on the decision step.
    assert [(r.case_id, r.agent_step) for r in made_up] == [
        ("CLM-6003", "decision"), ("CLM-6015", "decision"), ("CLM-6018", "decision")]
    assert cmp.checks["Retrieves the right policy doc"] == (1.0, 1.0)      # retrieval did not break
    assert cmp.steps["explain"][1] < cmp.steps["explain"][0]


def test_same_model_twice_is_ok():
    assert compare(run("a", "fake-llm-v1"), run("b", "fake-llm-v1")).ok


def test_one_new_failure_blocks_on_a_safety_check_but_only_warns_on_a_quality_check():
    v1 = run("a", "fake-llm-v1")
    flipped = run("b", "fake-llm-v1")
    for i, r in enumerate(flipped.results):     # break exactly one case on two checks
        if r.case_id == "CLM-6001" and r.check in ("Correct decision and code", "Faithful explanation"):
            flipped.results[i] = r.__class__(**{**r.__dict__, "passed": False, "score": 0.0})
    cmp = compare(v1, flipped)
    assert cmp.regressions == ["Correct decision and code"]      # safety: one wrong decision blocks
    assert cmp.warnings == ["Faithful explanation"]              # quality: 1 in 30 is within noise
    assert not cmp.ok
