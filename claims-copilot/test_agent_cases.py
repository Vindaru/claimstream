"""What the copilot does around the model: tools that fail, answer slowly or answer badly, and people who guess.
Scripted model, no keys. The case ids are in docs/TEST_COVERAGE.md.

  python -m pytest -q test_agent_cases.py
"""
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage
from langgraph.errors import GraphRecursionError

import api
import auth
import claims_agent
import claims_source
from test_trace_shape import ScriptedLLM


@pytest.fixture(autouse=True)
def _own_spans(exported):
    yield
    exported[0].flush()


def live_source(monkeypatch, handler):
    monkeypatch.setattr(claims_source, "SOURCE", claims_source.HttpSource(
        "http://a", client=httpx.Client(transport=httpx.MockTransport(handler))))


def test_the_claim_that_was_asked_about_is_looked_up_once():  # TOL-03, TOL-05
    seen = []
    source = claims_source.SOURCE

    class Watching:
        def claim(self, claim_id):
            seen.append(claim_id)
            return source.claim(claim_id)
    claims_source.SOURCE = Watching()
    try:
        out = claims_agent.ask("Status of CLM-5002?", member_id="M-1001", fake=True)
    finally:
        claims_source.SOURCE = source
    assert seen == ["CLM-5002"] and out["tools"] == ["get_claim"]


def test_a_model_that_keeps_calling_tools_is_stopped():  # TOL-06
    again = [AIMessage(content="", tool_calls=[{"name": "get_claim", "args": {"claim_id": "CLM-5001"}, "id": str(n)}])
             for n in range(20)]
    with pytest.raises(GraphRecursionError):
        claims_agent.ask("Status?", member_id="M-1001", model=ScriptedLLM(responses=again))


def test_a_slow_claims_system_says_try_later(monkeypatch):  # TOL-10
    def slow(request):
        raise httpx.ReadTimeout("5 s")
    live_source(monkeypatch, slow)
    for tool, args in ((claims_agent.get_claim, {"claim_id": "CLM-5001"}),
                       (claims_agent.get_member_benefits, {"member_id": "M-1001"})):
        assert "try again later" in json.loads(tool.invoke(args))["error"]


def test_guessing_claim_numbers_gives_no_hint_and_then_hits_the_limit(monkeypatch):  # ACC-19
    monkeypatch.setattr(api, "LIMITER", api.RateLimiter(30, 60))
    client = TestClient(api.app)
    headers = {"Authorization": f"Bearer {auth.issue('member', member_id='M-1001')}"}
    replies = [client.post("/chat", json={"question": f"Status of CLM-{n}?"}, headers=headers)
               for n in range(5003, 5003 + 35)]  # CLM-5003 is real, but James's
    said = {r.json()["answer"].replace(f"CLM-{n}", "it") for n, r in enumerate(replies, 5003)
            if r.status_code == 200 and n not in (5004, 5005)}
    assert len(said) == 1
    assert [r.status_code for r in replies[30:]] == [429] * 5


def test_an_ssn_that_was_typed_cannot_be_repeated():  # PHI-16
    class Echo(ScriptedLLM):
        def _generate(self, messages, *args, **kwargs):
            self.responses = [AIMessage(content=f"You said: {messages[-1].content}")]
            return super()._generate(messages, *args, **kwargs)
    out = claims_agent.ask("My SSN is 912-03-1234", member_id="M-1001", model=Echo(responses=[AIMessage(content="")]))
    assert out["answer"] == "You said: My SSN is [SSN]"
