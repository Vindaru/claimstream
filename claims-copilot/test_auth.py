"""Login tokens, demo login, rate limit and secrets (threat model T-01, T-05, T-11).

  python -m pytest -q test_auth.py
"""
import os
import subprocess
import sys
import time

import jwt
import pytest
from fastapi.testclient import TestClient

import api
import auth

SECRET = os.environ["CLAIMSTREAM_JWT_SECRET"]  # set for the tests by conftest.py


@pytest.fixture
def client(tmp_path, monkeypatch, exported):
    monkeypatch.setenv("COPILOT_MODE", "fake")
    monkeypatch.setattr(api, "FEEDBACK_FILE", tmp_path / "feedback.jsonl")
    yield TestClient(api.app)
    exported[0].flush()


def chat(client, token, question="Status of CLM-5001?"):
    return client.post("/chat", json={"question": question}, headers={"Authorization": f"Bearer {token}"})


def forged(secret=SECRET, algorithm="HS256", **changes):
    now = int(time.time())
    claims = {"iss": "claimstream", "aud": "claimstream", "sub": "M-1001", "role": "member", "member_id": "M-1001",
              "iat": now, "exp": now + 60} | changes
    return jwt.encode({k: v for k, v in claims.items() if v is not None}, secret, algorithm=algorithm)


def test_valid_member_token_is_accepted(client):
    assert chat(client, forged()).status_code == 200


@pytest.mark.parametrize("token", [
    "not-a-token",
    forged(secret="another-secret-that-is-also-32-bytes-long"),
    forged(secret=None, algorithm="none"),
    forged(exp=int(time.time()) - 3600),
    forged(exp=None),
    forged(iss="someone-else"),
    forged(aud="another-app"),
    forged(role="provider"),       # only members may use the member chat
    forged(member_id=None),        # a member token with no member would mean "no scope", so it must never get in
    forged(member_id=""),
], ids=["garbage", "wrong-secret", "alg-none", "expired", "no-expiry", "issuer", "audience", "role", "no-member",
        "blank-member"])
def test_bad_tokens_are_rejected(client, token):
    assert chat(client, token).status_code == 401


def test_the_old_identity_header_no_longer_works(client):
    res = client.post("/chat", json={"question": "Status of CLM-5001?"}, headers={"X-Member-Id": "M-1001"})
    assert res.status_code == 401


def test_feedback_needs_a_login(client):
    assert client.post("/feedback", json={"rating": "up"}).status_code == 401


def test_demo_login_is_off_by_default(client, monkeypatch):
    monkeypatch.delenv("DEMO_LOGIN", raising=False)
    assert client.post("/demo-login", json={"member_id": "M-1001"}).status_code == 404


def test_demo_login_signs_in_sample_members_only(client, monkeypatch):
    monkeypatch.setenv("DEMO_LOGIN", "1")
    token = client.post("/demo-login", json={"member_id": "M-2002"}).json()["token"]
    assert "COVERAGE_TERMINATED" in chat(client, token, "Why was CLM-5003 denied?").json()["answer"]
    assert client.post("/demo-login", json={"member_id": "M-7777"}).status_code == 404
    assert [m["member_id"] for m in client.get("/demo-members").json()] == ["M-1001", "M-2002"]


def test_demo_members_are_a_setting(client, monkeypatch):
    monkeypatch.delenv("DEMO_LOGIN", raising=False)
    assert client.get("/demo-members").status_code == 404
    monkeypatch.setenv("DEMO_LOGIN", "1")
    monkeypatch.setenv("DEMO_MEMBERS", "M-2002")
    assert client.get("/demo-members").json() == [{"member_id": "M-2002", "first_name": "James"}]
    assert client.post("/demo-login", json={"member_id": "M-1001"}).status_code == 404


def test_rate_limit_is_per_member(client, monkeypatch):
    monkeypatch.setattr(api, "LIMITER", api.RateLimiter(limit=2, window_s=60))
    maria, james = auth.issue("member", member_id="M-1001"), auth.issue("member", member_id="M-2002")
    assert [chat(client, maria).status_code for _ in range(3)] == [200, 200, 429]
    assert int(chat(client, maria).headers["Retry-After"]) >= 1
    assert chat(client, james).status_code == 200


def test_rate_limit_window_moves_on():
    now = [0.0]
    limiter = api.RateLimiter(limit=1, window_s=60, clock=lambda: now[0])
    assert limiter.wait_s("a") == 0
    assert limiter.wait_s("a") > 0
    now[0] = 61
    assert limiter.wait_s("a") == 0


@pytest.mark.parametrize("secret", [None, "", "too-short"])
def test_missing_or_short_secret_stops_the_api_from_starting(secret):
    env = {k: v for k, v in os.environ.items() if k != "CLAIMSTREAM_JWT_SECRET"}
    if secret is not None:
        env["CLAIMSTREAM_JWT_SECRET"] = secret
    run = subprocess.run([sys.executable, "-c", "import api"], env=env, capture_output=True, text=True)
    assert run.returncode != 0 and "CLAIMSTREAM_JWT_SECRET" in run.stderr


def test_sending_traces_without_a_salt_is_refused():
    """With a public default salt, anyone could hash every member id and reverse the Langfuse aliases."""
    env = {k: v for k, v in os.environ.items() if k != "USER_ID_SALT"}
    env |= {"LANGFUSE_PUBLIC_KEY": "pk-lf-x", "LANGFUSE_SECRET_KEY": "sk-lf-x", "LANGFUSE_TRACING_ENABLED": "false"}
    run = subprocess.run([sys.executable, "-c", "import tracing"], env=env, capture_output=True, text=True)
    assert run.returncode != 0 and "USER_ID_SALT" in run.stderr
