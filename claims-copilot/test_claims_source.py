"""The copilot's live data source, tested against a fake Adjudication Service (httpx.MockTransport): no network."""
import json

import httpx
import pytest

import auth
import claims_agent
import claims_source

DECISIONS = {
    "CLM-7001": {"claimId": "CLM-7001", "memberId": "M-1001", "status": "PAID", "reasonCode": "", "message": "",
                 "allowed": 110.00, "planPays": 0.00, "memberPays": 110.00, "adjudicatedAt": "2026-12-17T17:00:00Z"},
    "CLM-7003": {"claimId": "CLM-7003", "memberId": "M-2002", "status": "DENIED", "reasonCode": "COVERAGE_TERMINATED",
                 "message": "Coverage ended 2026-09-30", "allowed": None, "planPays": None, "memberPays": None,
                 "adjudicatedAt": "2026-12-17T17:00:01Z"},
}
BENEFITS = {"M-1001": {"memberId": "M-1001", "name": "Maria Lopez", "plan": "GOLD-PPO", "deductible": 500.0,
                       "deductibleMet": 460.0, "deductibleRemaining": 40.0, "planPaysAfterDeductible": "80%",
                       "memberCoinsurance": "20%", "coverageEnd": None}}


def fake_service(request):
    parts = request.url.path.strip("/").split("/")
    if parts[:3] == ["api", "v1", "decisions"] and parts[3] in DECISIONS:
        return httpx.Response(200, json=DECISIONS[parts[3]])
    if parts[:3] == ["api", "v1", "members"] and parts[3] in BENEFITS:
        return httpx.Response(200, json=BENEFITS[parts[3]])
    if parts[-1] == "CLM-5000":
        return httpx.Response(503)
    return httpx.Response(404)


@pytest.fixture
def live_source(monkeypatch):
    source = claims_source.HttpSource("http://adjudication:8081",
                                      client=httpx.Client(transport=httpx.MockTransport(fake_service)))
    monkeypatch.setattr(claims_source, "SOURCE", source)
    return source


@pytest.fixture(autouse=True)
def _own_spans(exported):
    yield
    exported[0].flush()


def test_paid_decision_maps_to_the_tool_shape(live_source):
    claim = live_source.claim("CLM-7001")
    assert claim["status"] == "PAID" and claim["reason_code"] is None
    assert claim["explanation"] == "Allowed $110.00: the plan paid $0.00 and the member owes $110.00."


def test_denied_decision_keeps_the_engine_reason(live_source):
    claim = live_source.claim("CLM-7003")
    assert (claim["member_id"], claim["reason_code"]) == ("M-2002", "COVERAGE_TERMINATED")


def test_unknown_claim_is_none_and_outage_is_an_error(live_source):
    assert live_source.claim("CLM-9999") is None
    with pytest.raises(claims_source.SourceUnavailable):
        live_source.claim("CLM-5000")


def test_tool_never_says_not_found_when_the_system_is_down(live_source):
    out = json.loads(claims_agent.get_claim.invoke("CLM-5000"))
    assert "not available" in out["error"] and "No claim" not in out["error"]


def test_authorization_still_applies_to_live_data(live_source):
    token = claims_agent._CALLER_MEMBER_ID.set("M-1001")
    try:
        mine = json.loads(claims_agent.get_claim.invoke("CLM-7001"))
        theirs = json.loads(claims_agent.get_claim.invoke("CLM-7003"))
        their_benefits = json.loads(claims_agent.get_member_benefits.invoke("M-2002"))
    finally:
        claims_agent._CALLER_MEMBER_ID.reset(token)
    assert mine["status"] == "PAID"
    assert theirs == {"error": "No claim CLM-7003 found"}
    assert their_benefits == {"error": "No member M-2002 found"}


def test_copilot_answers_from_the_live_decision(live_source):
    out = claims_agent.ask("Why was CLM-7003 denied?", member_id="M-2002", fake=True)
    assert "COVERAGE_TERMINATED" in out["answer"] and out["tools"] == ["get_claim"]


def test_source_from_env(monkeypatch):
    monkeypatch.delenv("ADJUDICATION_URL", raising=False)
    monkeypatch.delenv("CLAIMS_SOURCE", raising=False)
    assert claims_source.from_env().name == "file"
    monkeypatch.setenv("ADJUDICATION_URL", "http://localhost:8081")
    assert claims_source.from_env().name == "http"
    monkeypatch.delenv("ADJUDICATION_URL")
    monkeypatch.setenv("CLAIMS_SOURCE", "http")
    with pytest.raises(RuntimeError):
        claims_source.from_env()


def test_calls_carry_a_service_token():
    """The decisions API refuses anonymous callers (threat model T-15), so the copilot signs in as a service."""
    seen = []

    def record(request):
        seen.append(auth.verify(request.headers["Authorization"].removeprefix("Bearer ")))
        return httpx.Response(404)
    claims_source.HttpSource("http://adjudication:8081",
                             client=httpx.Client(transport=httpx.MockTransport(record))).claim("CLM-1")
    assert seen[0]["role"] == "service"
