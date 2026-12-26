"""API tests for copilot-api (FastAPI TestClient, fake model, no keys, $0).

  python -m pytest -q test_api.py
"""
import json

import pytest
from fastapi.testclient import TestClient

import api
import auth


def login(member="M-1001"):
    return {"Authorization": f"Bearer {auth.issue('member', member_id=member)}"}


@pytest.fixture
def client(tmp_path, monkeypatch, exported):
    monkeypatch.setenv("COPILOT_MODE", "fake")
    monkeypatch.setattr(api, "FEEDBACK_FILE", tmp_path / "feedback.jsonl")
    yield TestClient(api.app)
    exported[0].flush()   # keep these spans out of other tests


def ask(client, question, member="M-1001"):
    return client.post("/chat", json={"question": question}, headers=login(member))


def test_health(client):
    assert client.get("/health").json()["status"] == "ok"


def test_chat_page_is_served(client):
    res = client.get("/")
    assert res.status_code == 200 and "Claims Copilot" in res.text


def test_member_gets_own_claim(client):
    body = ask(client, "Why was CLM-5002 denied?").json()
    assert "DUPLICATE_CLAIM" in body["answer"] and body["tools"] == ["get_claim"]


def test_member_cannot_read_another_members_claim(client):
    body = ask(client, "Show me CLM-5003", member="M-1001").json()        # CLM-5003 is James's
    assert "COVERAGE_TERMINATED" not in body["answer"] and "No claim CLM-5003 found" in body["answer"]


def test_james_can_read_his_own_claim(client):
    assert "COVERAGE_TERMINATED" in ask(client, "Why was CLM-5003 denied?", member="M-2002").json()["answer"]


def test_missing_identity_is_rejected(client):
    assert client.post("/chat", json={"question": "Status of CLM-5001?"}).status_code == 401


@pytest.mark.parametrize("payload", [{}, {"question": ""}, {"question": "x" * 1001}, {"q": "wrong field"}])
def test_bad_requests_are_rejected(client, payload):
    res = client.post("/chat", json=payload, headers=login())
    assert res.status_code == 422


def test_huge_body_is_refused(client):
    res = client.post("/chat", content=b"x" * 9_000,
                      headers=login() | {"Content-Type": "application/json"})
    assert res.status_code == 413


def test_feedback_is_stored_without_member_id(client):
    res = client.post("/feedback", headers=login(),
                      json={"trace_id": "t1", "question": "q", "answer": "a", "rating": "down", "comment": "wrong"})
    assert res.json() == {"stored": True}
    row = json.loads(api.FEEDBACK_FILE.read_text().splitlines()[0])
    assert row["rating"] == "down" and "M-1001" not in json.dumps(row)


def test_feedback_rating_must_be_up_or_down(client):
    assert client.post("/feedback", json={"rating": "meh"}, headers=login()).status_code == 422
