import copy

import pytest

from evalsys.checks import CHECKS, run_checks
from evalsys.crew import ClaimsCrew, load_claims
from evalsys.doc_store import LocalDocStore

CLAIMS = {c["claim_id"]: c for c in load_claims()}


@pytest.fixture(scope="module")
def crew():
    return ClaimsCrew(store=LocalDocStore())


def by_check(results):
    return {r.check: r for r in results}


def test_good_crew_passes_every_check(crew):
    for case in CLAIMS.values():
        results = run_checks(case, crew.run(case), "v1", "claims-crew")
        assert len(results) == len(CHECKS)
        assert all(r.passed for r in results), [r for r in results if not r.passed]


def test_made_up_code_is_caught(crew):
    case = CLAIMS["CLM-6001"]
    out = crew.run(case)
    out.denial_code = "CO-999"
    out.explanation = out.explanation.replace("CO-197", "CO-999")
    r = by_check(run_checks(case, out, "v1", "x"))
    assert not r["No made-up denial codes"].passed and "CO-999" in r["No made-up denial codes"].reason
    assert r["Correct decision and code"].score == 0.5
    assert r["Retrieves the right policy doc"].passed      # the culprit is the decision step, not retrieval


def test_bad_tool_call_is_caught(crew):
    case = CLAIMS["CLM-6001"]
    out = crew.run(case)
    out.trace[1].tool_calls = [{"tool": "search_policy", "arguments": {"query": "", "top_k": 3}}]
    assert not by_check(run_checks(case, out, "v1", "x"))["Valid MCP tool call"].passed
    out.trace[1].tool_calls = [{"tool": "delete_claim", "arguments": {}}]
    assert "unknown tool" in by_check(run_checks(case, out, "v1", "x"))["Valid MCP tool call"].reason


def test_wrong_doc_gets_partial_credit(crew):
    case = copy.deepcopy(CLAIMS["CLM-6005"])
    case["expected"]["doc_id"] = "POL-001"        # pretend POL-001 was the right answer
    r = by_check(run_checks(case, crew.run(case), "v1", "x"))["Retrieves the right policy doc"]
    assert not r.passed and 0 < r.score < 1


def test_slow_answer_fails_latency(crew):
    case = CLAIMS["CLM-6002"]
    out = crew.run(case)
    out.trace[2].latency_ms = 2500
    r = by_check(run_checks(case, out, "v1", "x"))["Answers in under 2s"]
    assert not r.passed and r.score == 0.75


def test_crashing_check_becomes_a_fail_not_a_crash(crew):
    case = CLAIMS["CLM-6002"]
    out = crew.run(case)
    out.trace = out.trace[:1]                     # policy step missing
    r = by_check(run_checks(case, out, "v1", "x"))["Retrieves the right policy doc"]
    assert not r.passed and "crashed" in r.reason
