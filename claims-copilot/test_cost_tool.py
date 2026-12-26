"""estimate_member_cost does the money math in code. The first live run (2026-12-17) showed the model getting it wrong
($62 answered as $70, $80 answered as $88), so the model may only repeat these numbers, never compute them.

  python -m pytest -q test_cost_tool.py
"""
import json

import pytest

import claims_agent
import claims_source


@pytest.fixture(autouse=True)
def _own_spans(exported):
    yield
    exported[0].flush()


def estimate(allowed, member_id="M-1001"):
    return json.loads(claims_agent.estimate_member_cost.invoke({"member_id": member_id, "allowed_amount": allowed}))


# Maria: $40 of deductible left, then the plan pays 80%.
@pytest.mark.parametrize("allowed,to_deductible,member,plan", [
    (150, "40.00", "62.00", "88.00"),    # math-01, the live failure
    (240, "40.00", "80.00", "160.00"),   # math-03, the live failure
    (40, "40.00", "40.00", "0.00"),      # exactly the deductible
    (25, "25.00", "25.00", "0.00"),      # inside the deductible
    (0, "0.00", "0.00", "0.00"),
    (40.13, "40.00", "40.03", "0.10"),   # cents round like the engine (BenefitCalculator), and the two shares add up
])
def test_amounts_match_the_rules_engine(allowed, to_deductible, member, plan):
    out = estimate(allowed)
    assert (out["goes_to_deductible"], out["member_pays"], out["plan_pays"]) == (to_deductible, member, plan)


@pytest.mark.parametrize("bad", [-1, float("nan"), float("inf"), 1e12])
def test_impossible_amounts_are_refused(bad):
    assert "error" in estimate(bad)


def test_ended_coverage_gets_no_estimate():
    """James's coverage ended 2026-09-30: an estimate would promise plan money he won't get."""
    out = estimate(150, "M-2002")
    assert "member_pays" not in out and "2026-09-30" in out["error"]


def test_a_member_cannot_estimate_with_another_members_benefits():
    token = claims_agent._CALLER_MEMBER_ID.set("M-1001")
    try:
        assert estimate(150, "M-2002") == {"error": "No member M-2002 found"}
    finally:
        claims_agent._CALLER_MEMBER_ID.reset(token)


def test_outage_is_not_reported_as_unknown_member(monkeypatch):
    class Down:
        def member(self, _):
            raise claims_source.SourceUnavailable("down")
    monkeypatch.setattr(claims_source, "SOURCE", Down())
    assert "not available" in estimate(150)["error"]


def test_copilot_answers_a_cost_question_with_the_tools_numbers():
    out = claims_agent.ask("I'm M-1001. If my next visit is allowed at $150, how much will I pay?",
                           member_id="M-1001", fake=True)
    assert out["tools"] == ["estimate_member_cost"]
    assert "$62.00" in out["answer"] and "$88.00" in out["answer"]
