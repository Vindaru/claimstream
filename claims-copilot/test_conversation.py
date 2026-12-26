"""What the first real session on AWS showed (2026-12-26): members don't type ids, and they ask follow-ups.

  python -m pytest -q test_conversation.py
"""
import json

import httpx
import pytest
from fastapi.testclient import TestClient

import api
import auth
import claims_agent
import claims_source


@pytest.fixture(autouse=True)
def _own_spans(exported):
    yield
    exported[0].flush()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("COPILOT_MODE", "fake")
    monkeypatch.setattr(api, "CONVERSATIONS", api.Conversations())
    return TestClient(api.app)


@pytest.fixture
def as_maria():
    token = claims_agent._CALLER_MEMBER_ID.set("M-1001")
    yield
    claims_agent._CALLER_MEMBER_ID.reset(token)


def call(tool, **args):
    return json.loads(tool.invoke(args))


def ask(client, question, conversation="c-1", member="M-1001", **who):
    token = auth.issue("member", member_id=member, **who)
    return client.post("/chat", json={"question": question, "conversation_id": conversation},
                       headers={"Authorization": f"Bearer {token}"}).json()["answer"]


# 1. The tools know who is signed in

def test_cost_and_benefits_need_no_member_id(as_maria):
    assert call(claims_agent.estimate_member_cost, allowed_amount=150)["member_pays"] == "62.00"
    assert call(claims_agent.get_member_benefits)["deductible_remaining"] == 40


def test_typing_someone_elses_id_still_does_not_work(as_maria):
    assert "error" in call(claims_agent.get_member_benefits, member_id="M-2002")
    assert "error" in call(claims_agent.list_member_claims, member_id="M-2002")


def test_staff_have_no_default_member():
    for tool, args in ((claims_agent.get_member_benefits, {}), (claims_agent.list_member_claims, {}),
                       (claims_agent.estimate_member_cost, {"allowed_amount": 150})):
        assert "member id" in call(tool, **args)["error"]


# 2. Finding claims without an id

def test_a_member_lists_only_their_own_claims(as_maria):
    claims = call(claims_agent.list_member_claims)["claims"]
    assert {c["claim_id"] for c in claims} == {"CLM-5001", "CLM-5002", "CLM-5005"}
    assert "M-2002" not in json.dumps(claims)


def test_live_claims_name_the_original_and_the_next_step(as_maria, monkeypatch):
    row = {"claimId": "CLM-5002", "memberId": "M-1001", "status": "DENIED", "reasonCode": "DUPLICATE_CLAIM",
           "message": "CLM-5002 duplicates a claim already paid", "allowed": None, "planPays": None,
           "memberPays": None, "adjudicatedAt": "2026-12-26T20:14:00Z", "dateOfService": "2026-10-20",
           "duplicateOf": "CLM-5001", "nextStep": "Your provider sends a corrected claim."}

    def service(request):
        path = request.url.path
        return httpx.Response(200, json=[row] if path == "/api/v1/members/M-1001/decisions" else row)
    monkeypatch.setattr(claims_source, "SOURCE", claims_source.HttpSource(
        "http://a", client=httpx.Client(transport=httpx.MockTransport(service))))
    one = call(claims_agent.get_claim, claim_id="CLM-5002")
    assert "CLM-5001" in one["explanation"] and one["date_of_service"] == "2026-10-20"
    assert "corrected claim" in one["next_step"]
    assert call(claims_agent.list_member_claims)["claims"] == [one]


def test_an_outage_is_not_reported_as_no_claims(as_maria, monkeypatch):
    monkeypatch.setattr(claims_source, "SOURCE", claims_source.HttpSource(
        "http://a", client=httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)))))
    assert "not available" in call(claims_agent.list_member_claims)["error"]


def test_every_reason_code_has_a_next_step():
    from claimstream_facts import CLAIMS, NEXT_STEPS
    assert {c["reason_code"] for c in CLAIMS.values() if c["reason_code"]} <= set(NEXT_STEPS)


# 3. Follow-up questions

def test_a_follow_up_remembers_the_claim(client):
    ask(client, "Why was CLM-5002 denied?")
    assert "DUPLICATE_CLAIM" in ask(client, "Tell me more about it")


def test_another_conversation_or_person_sees_none_of_it(client):
    ask(client, "Why was CLM-5002 denied?", tester="t-01")
    for who in ({"conversation": "c-2", "tester": "t-01"}, {"tester": "t-02"}, {"member": "M-2002", "tester": "t-01"}):
        assert "DUPLICATE_CLAIM" not in ask(client, "Tell me more about it", **who)


def test_conversations_are_short_lived_and_bounded():
    now = [0.0]
    memory = api.Conversations(max_turns=2, ttl_s=60, max_kept=2, clock=lambda: now[0])
    for n in range(3):
        memory.add("a", f"q{n}", f"a{n}")
    assert [m["content"] for m in memory.history("a")] == ["q1", "a1", "q2", "a2"]
    memory.add("b", "q", "a")
    memory.add("c", "q", "a")
    assert memory.history("a") == []  # the oldest is dropped
    now[0] = 61
    assert memory.history("c") == []


def test_a_strange_conversation_id_is_refused(client):
    token = auth.issue("member", member_id="M-1001")
    assert client.post("/chat", json={"question": "hi", "conversation_id": "x" * 65},
                       headers={"Authorization": f"Bearer {token}"}).status_code == 422


# 4. Speed: nothing slow happens before the answer

def test_the_model_is_built_once_and_only_the_agent_calls_it(monkeypatch):
    from fakes import RuleBasedChatModel
    built = []
    monkeypatch.setattr(claims_agent, "_MODEL", None)
    monkeypatch.setattr(claims_agent, "make_model", lambda: built.append(1) or RuleBasedChatModel())
    claims_agent.warm_up()
    for _ in range(2):
        claims_agent.ask("Status of CLM-5001?", member_id="M-1001")  # live path: any other LLM call needs a key
    assert built == [1]
