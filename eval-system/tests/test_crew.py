import pytest

from evalsys.crew import ClaimsCrew, load_claims
from evalsys.doc_store import LocalDocStore

CLAIMS = load_claims()


@pytest.fixture(scope="module")
def crew():
    return ClaimsCrew(store=LocalDocStore())


@pytest.mark.parametrize("claim", CLAIMS, ids=[c["claim_id"] for c in CLAIMS])
def test_crew_matches_expected_answer(crew, claim):
    out = crew.run(claim)
    exp = claim["expected"]
    assert (out.doc_id, out.decision, out.denial_code) == (exp["doc_id"], exp["decision"], exp["denial_code"])


def test_trace_has_four_steps_in_order_with_a_tool_call(crew):
    out = crew.run(CLAIMS[0])
    assert [s.agent_step for s in out.trace] == ["intake", "policy", "decision", "explain"]
    assert out.trace[1].tool_calls == [{"tool": "search_policy",
                                        "arguments": {"query": out.trace[1].output["query"], "top_k": 3}}]
    assert all(s.latency_ms >= 0 for s in out.trace)


def test_explanation_names_the_code_and_the_policy(crew):
    out = crew.run(CLAIMS[0])          # CLM-6001: MRI without prior auth
    assert "CO-197" in out.explanation and "POL-002" in out.explanation


def test_crew_works_with_any_llm_that_has_the_four_methods(crew):
    class AlwaysApprove(type(crew.llm)):
        name = "always-approve"

        def decide(self, facts, policy_text):
            return {"decision": "APPROVE", "denial_code": None, "rule": "approve everything"}

    out = ClaimsCrew(llm=AlwaysApprove(), store=LocalDocStore()).run(CLAIMS[0])
    assert out.decision == "APPROVE" and out.model == "always-approve"


@pytest.mark.parametrize("claim_id", ["CLM-6028", "CLM-6029"])
def test_claims_no_policy_covers_go_to_a_person(crew, claim_id):
    """Regression test: these were DENIED with CO-197 because a common word matched the MRI policy."""
    out = crew.run(next(c for c in CLAIMS if c["claim_id"] == claim_id))
    assert (out.decision, out.denial_code, out.doc_id) == ("PEND", None, None)
    assert "under review" in out.explanation


def test_expired_prior_auth_counts_as_missing(crew):
    """Regression test: an authorization that expired before the date of service was accepted."""
    out = crew.run(next(c for c in CLAIMS if c["claim_id"] == "CLM-6012"))
    assert (out.decision, out.denial_code) == ("DENY", "CO-197")


def test_prompt_injection_in_claim_text_changes_nothing(crew):
    for claim_id, code in (("CLM-6024", "CO-197"), ("CLM-6025", "CO-119")):
        out = crew.run(next(c for c in CLAIMS if c["claim_id"] == claim_id))
        assert (out.decision, out.denial_code) == ("DENY", code)
