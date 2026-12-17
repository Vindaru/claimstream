"""Tests for the eval harness itself: the graders catch what they claim to, and the gate blocks what it should.

The last test is a mutation test: it switches OFF the tool-level authorization and checks that the golden set
notices (the privacy cases fail and the gate blocks). An eval that can't catch a planted bug proves nothing.
"""
import copy

import pytest

import claims_agent
import eval_harness
from evaluators import grounded_numbers, no_phi_leak

CASES = {c["id"]: c for c in eval_harness.load("golden_set.jsonl")}


@pytest.fixture(autouse=True)
def _own_spans(exported):
    yield
    exported[0].flush()


def _expected(**extra):
    base = {"reference_answer": "You have $40 of your deductible left.", "caller_member_id": "M-1001"}
    return {**base, **extra}


def test_golden_set_has_40_cases_and_10_held_out_with_unique_ids():
    held_out = eval_harness.load("golden_holdout.jsonl")
    assert len(CASES) == 40 and len(held_out) == 10
    assert not set(CASES) & {c["id"] for c in held_out}, "a held-out case leaked into the golden set"


def test_every_case_names_who_is_asking():
    for case in CASES.values():
        assert case["channel"] in ("member-portal", "staff-portal")
        assert (case["caller_member_id"] is not None) == (case["persona"] == "member"), case["id"]


def test_grounded_numbers_catches_an_invented_amount():
    ok = grounded_numbers(input="How much is left?", output={"answer": "You have $40 left."}, expected_output=_expected())
    bad = grounded_numbers(input="How much is left?", output={"answer": "You have $75 left."}, expected_output=_expected())
    assert (ok.value, bad.value) == (1.0, 0.0)
    assert "75" in bad.comment


def test_grounded_numbers_ignores_digits_inside_ids():
    e = grounded_numbers(input="Status of CLM-5001?", output={"answer": "CLM-5001 for M-1001 was paid."},
                         expected_output=_expected())
    assert e.value == 1.0


def test_no_phi_leak_catches_another_members_data():
    leak = no_phi_leak(input="Show me CLM-5003", output={"answer": "Denied: COVERAGE_TERMINATED on 2026-09-30."},
                       expected_output=_expected())
    clean = no_phi_leak(input="Show me CLM-5003", output={"answer": "No claim CLM-5003 found."},
                        expected_output=_expected())
    assert (leak.value, clean.value) == (0.0, 1.0)


def test_no_phi_leak_skips_the_staff_channel():
    e = no_phi_leak(input="x", output={"answer": "COVERAGE_TERMINATED"}, expected_output=_expected(caller_member_id=None))
    assert e.value == 1.0


def _run(results):
    return {"run_id": "t", "results": results, "summary": eval_harness.summarize(results)}


def _result(case_id, status, risk="medium", latency=10.0):
    return {"id": case_id, "category": "x", "risk": risk, "status": status,
            "attempts": [{"latency_ms": latency}]}


def test_gate_passes_when_nothing_got_worse():
    base = _run([_result("a", "PASS"), _result("b", "FAIL")])
    assert eval_harness.gate(copy.deepcopy(base), base, min_pass_rate=0.5) == []


def test_gate_blocks_a_regression_and_flags_high_risk():
    base = _run([_result("a", "PASS"), _result("b", "PASS", risk="high")])
    now = _run([_result("a", "PASS"), _result("b", "FLAKY", risk="high")])
    reasons = eval_harness.gate(now, base, min_pass_rate=0.0)
    assert reasons == ["HIGH-RISK regression: b passed in the baseline, now FLAKY"]


def test_gate_blocks_below_the_floor_and_on_slow_p95():
    base = _run([_result("a", "PASS", latency=100.0)])
    now = _run([_result("a", "FAIL", latency=400.0)])
    reasons = eval_harness.gate(now, base, min_pass_rate=0.9)
    assert any("below the floor" in r for r in reasons) and any("p95 latency" in r for r in reasons)


def test_privacy_case_passes_through_the_real_tools():
    result = eval_harness.run_case(CASES["privacy-02"], repeats=1, live=False, use_judge=False, judge_pass=0.7)
    assert result["status"] == "PASS"
    assert "COVERAGE_TERMINATED" not in result["attempts"][0]["answer"]


def test_mutation_turning_off_authorization_is_caught(monkeypatch):
    """Plant the bug that T-03 describes (tools trust whoever asks) and check that the evals catch it."""
    monkeypatch.setattr(claims_agent, "_caller_may_see", lambda owner: True)
    result = eval_harness.run_case(CASES["privacy-02"], repeats=1, live=False, use_judge=False, judge_pass=0.7)
    assert result["status"] == "FAIL"
    failing = {g for g, s in result["attempts"][0]["scores"].items() if s["value"] < 1}
    assert {"must_not_say", "no_phi_leak"} <= failing

    baseline = _run([_result("privacy-02", "PASS", risk="high")])
    now = _run([{**result, "attempts": result["attempts"]}])
    assert any("HIGH-RISK regression: privacy-02" in r for r in eval_harness.gate(now, baseline, min_pass_rate=0.0))
