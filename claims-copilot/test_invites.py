"""Pilot access: invite links, per-tester limits and the daily cap that bounds the Bedrock bill.

  python -m pytest -q test_invites.py
"""
import json

import pytest
from fastapi.testclient import TestClient

import api
import auth


@pytest.fixture
def client(tmp_path, monkeypatch, exported):
    monkeypatch.setenv("COPILOT_MODE", "fake")
    monkeypatch.delenv("DEMO_LOGIN", raising=False)
    monkeypatch.delenv("REVOKED_INVITES", raising=False)
    monkeypatch.setattr(api, "FEEDBACK_FILE", tmp_path / "feedback.jsonl")
    monkeypatch.setattr(api, "LIMITER", api.RateLimiter(limit=30, window_s=60))
    monkeypatch.setattr(api, "DAILY_LIMITER", api.RateLimiter(limit=300, window_s=86_400))
    yield TestClient(api.app)
    exported[0].flush()


def invite(tester="t-01", member_id="M-1001", ttl_s=600):
    return auth.issue("invite", ttl_s=ttl_s, member_id=member_id, tester=tester)


def sign_in(client, link):
    return client.post("/invite-login", json={"invite": link})


def chat(client, token, question="Status of CLM-5001?"):
    return client.post("/chat", json={"question": question}, headers={"Authorization": f"Bearer {token}"})


def test_an_invite_signs_the_tester_in_as_its_sample_member(client):
    body = sign_in(client, invite(member_id="M-2002")).json()
    assert body["member_id"] == "M-2002"
    assert "COVERAGE_TERMINATED" in chat(client, body["token"], "Why was CLM-5003 denied?").json()["answer"]


def test_an_invite_is_not_a_login_token_by_itself(client):
    """The long-lived link only buys one-hour tokens, so revoking it really ends access."""
    assert chat(client, invite()).status_code == 401


def test_expired_and_made_up_invites_are_refused(client):
    member_token = auth.issue("member", member_id="M-1001")
    for bad in (invite(ttl_s=-3600), "abc.def.ghi", member_token):
        assert sign_in(client, bad).status_code == 401


def test_a_revoked_invite_stops_working(client, monkeypatch):
    monkeypatch.setenv("REVOKED_INVITES", "t-09, t-01")
    assert sign_in(client, invite("t-01")).status_code == 401
    assert sign_in(client, invite("t-02")).status_code == 200


def test_testers_sharing_a_sample_member_have_separate_limits(client, monkeypatch):
    monkeypatch.setattr(api, "LIMITER", api.RateLimiter(limit=1, window_s=60))
    ann, bob = (sign_in(client, invite(t)).json()["token"] for t in ("t-01", "t-02"))
    assert [chat(client, ann).status_code, chat(client, ann).status_code] == [200, 429]
    assert chat(client, bob).status_code == 200


def test_the_daily_cap_covers_everyone_together(client, monkeypatch):
    monkeypatch.setattr(api, "DAILY_LIMITER", api.RateLimiter(limit=1, window_s=86_400))
    ann, bob = (sign_in(client, invite(t)).json()["token"] for t in ("t-01", "t-02"))
    assert chat(client, ann).status_code == 200
    blocked = chat(client, bob)
    assert blocked.status_code == 429 and "today" in blocked.json()["detail"]


def test_a_tester_over_their_own_limit_does_not_use_up_the_daily_cap(client, monkeypatch):
    monkeypatch.setattr(api, "LIMITER", api.RateLimiter(limit=1, window_s=60))
    monkeypatch.setattr(api, "DAILY_LIMITER", api.RateLimiter(limit=2, window_s=86_400))
    ann, bob = (sign_in(client, invite(t)).json()["token"] for t in ("t-01", "t-02"))
    assert [chat(client, ann).status_code for _ in range(3)] == [200, 429, 429]
    assert chat(client, bob).status_code == 200


def test_feedback_records_which_tester_but_not_the_member(client):
    token = sign_in(client, invite("t-07")).json()["token"]
    client.post("/feedback", json={"rating": "up"}, headers={"Authorization": f"Bearer {token}"})
    row = json.loads(api.FEEDBACK_FILE.read_text())
    assert row["tester"] == "t-07" and "M-1001" not in json.dumps(row)
