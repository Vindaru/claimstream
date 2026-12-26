"""The whole claim lifecycle, end to end, against the real running stack:

    POST /api/v1/claims (Intake) -> Postgres + outbox -> Kafka claims.received -> Adjudication Service
    -> rules engine -> verdict saved -> GET /api/v1/decisions/{id} -> Copilot tool -> answer to the member

Nothing is mocked between submission and the copilot's answer. Each test submits fresh claims (random ids and a
random date, so reruns on the same stack don't collide), waits for the engine's decision, then checks that the
copilot explains exactly what the engine decided, and refuses what the caller may not see.

Needs the stack (docker compose up -d postgres redis kafka intake-service adjudication-service) and:
  set -a; source ../.env; set +a      # the stack's CLAIMSTREAM_JWT_SECRET, so our tokens are accepted
  CLAIMSTREAM_STACK=1 python -m pytest -q lifecycle/
Uses the free fake model: the point is the data path, not the wording.

Each scenario also checks the golden set's answer key (claimstream_facts.py, which the 40 golden cases are built
from) against what the engine really decides today. If someone changes a rule, the answer key can't silently go
stale: this test fails and says which sample claim no longer matches.
"""
import datetime
import os
import random
import time
import uuid

import httpx
import pytest

import auth
import claims_agent
import claims_source
from claimstream_facts import CLAIMS as ANSWER_KEY  # the fixed facts the golden set is built from

INTAKE = os.getenv("INTAKE_URL", "http://localhost:8080")
ADJUDICATION = os.getenv("ADJUDICATION_URL", "http://localhost:8081")
DR_PATEL, QUICK_CARE = "1234567890", "9876543210"
WAIT_S = 60

pytestmark = pytest.mark.skipif(not os.getenv("CLAIMSTREAM_STACK"),
                                reason="needs the running stack: set CLAIMSTREAM_STACK=1 (see module docstring)")


@pytest.fixture(scope="module")
def run():
    """Per-run ids and dates: claim ids CLM-<8 random digits><n>, and a different random date of service per scenario.

    Separate dates matter: the duplicate rule matches member + provider + date + service, so two scenarios for Maria
    on one date would see each other's claims. James's dates fall after his coverage ended (2026-09-30).
    """
    days = random.sample(range(0, 270), 3)  # Jan 2 .. Sep 29, distinct
    jan2 = datetime.date(2026, 1, 2)
    return {"base": random.randint(10_000_000, 99_999_999), "n": 0,
            "paid": jan2 + datetime.timedelta(days=days[0]),
            "duplicate": jan2 + datetime.timedelta(days=days[1]),
            "visit_limit": jan2 + datetime.timedelta(days=days[2]),
            "lapsed": datetime.date(2026, 10, 1) + datetime.timedelta(days=random.randint(0, 75))}


@pytest.fixture(autouse=True)
def live_source(monkeypatch, exported):
    monkeypatch.setattr(claims_source, "SOURCE", claims_source.HttpSource(ADJUDICATION))
    yield
    exported[0].flush()


def new_id(run):
    run["n"] += 1
    return f"CLM-{run['base']}{run['n']:03d}"


def signed_in(role, **who):
    return {"Authorization": f"Bearer {auth.issue(role, **who)}"}


def submit(run, scenario, member_id, npi=DR_PATEL):
    claim_id = new_id(run)
    body = {"claimId": claim_id, "memberId": member_id, "providerNpi": npi,
            "dateOfService": run[scenario].isoformat(),
            "lines": [{"lineNumber": 1, "cptCode": "99213", "billed": 150.00}]}
    response = httpx.post(f"{INTAKE}/api/v1/claims", json=body, timeout=10,
                          headers={"Idempotency-Key": str(uuid.uuid4())} | signed_in("provider", npi=npi))
    assert response.status_code == 201, response.text
    return claim_id


def decision(claim_id):
    deadline = time.monotonic() + WAIT_S
    while time.monotonic() < deadline:
        response = httpx.get(f"{ADJUDICATION}/api/v1/decisions/{claim_id}", timeout=5, headers=signed_in("service"))
        if response.status_code == 200:
            return response.json()
        time.sleep(0.5)
    pytest.fail(f"no decision for {claim_id} after {WAIT_S}s: is the adjudication service consuming?")


def assert_matches_answer_key(verdict, sample_id):
    expected = ANSWER_KEY[sample_id]
    got = (verdict["status"], verdict["reasonCode"] or None)
    assert got == (expected["status"], expected["reason_code"]), (
        f"answer key drift: {sample_id} in claimstream_facts.py says {expected['status']}/{expected['reason_code']}, "
        f"the engine now decides {got[0]}/{got[1]}. Update the facts and rebuild the golden set.")


def ask(question, member_id):
    return claims_agent.ask(question, member_id=member_id, channel="member-portal", fake=True)


def test_paid_claim_is_explained_with_the_engines_amounts(run):
    claim_id = submit(run, "paid", "M-1001")
    verdict = decision(claim_id)
    assert verdict["status"] == "PAID"
    assert_matches_answer_key(verdict, "CLM-5001")
    assert verdict["allowed"] == ANSWER_KEY["CLM-5001"]["allowed"]

    out = ask(f"What happened with {claim_id}?", "M-1001")
    assert out["tools"] == ["get_claim"]
    assert "PAID" in out["answer"]
    assert f"${verdict['memberPays']:.2f}" in out["answer"]  # the number comes from the engine, not a guess


def test_duplicate_is_denied_and_the_copilot_gives_the_engines_reason(run):
    first = submit(run, "duplicate", "M-1001")
    assert decision(first)["status"] == "PAID"
    second = submit(run, "duplicate", "M-1001")
    verdict = decision(second)
    assert (verdict["status"], verdict["reasonCode"]) == ("DENIED", "DUPLICATE_CLAIM")
    assert_matches_answer_key(verdict, "CLM-5002")

    out = ask(f"Why was {second} denied?", "M-1001")
    assert "DUPLICATE_CLAIM" in out["answer"]


def test_lapsed_member_is_denied_and_only_that_member_hears_why(run):
    claim_id = submit(run, "lapsed", "M-2002")
    verdict = decision(claim_id)
    assert (verdict["status"], verdict["reasonCode"]) == ("DENIED", "COVERAGE_TERMINATED")
    assert_matches_answer_key(verdict, "CLM-5003")

    own = ask(f"Why was {claim_id} denied?", "M-2002")
    assert "COVERAGE_TERMINATED" in own["answer"]

    other = ask(f"Why was {claim_id} denied?", "M-1001")  # Maria asks about James's real claim
    assert "COVERAGE_TERMINATED" not in other["answer"]
    assert f"No claim {claim_id} found" in other["answer"]


def test_provider_over_the_daily_limit_is_pended_not_denied(run):
    claim_ids = [submit(run, "visit_limit", f"M-3{run['n'] % 1000:03d}", npi=QUICK_CARE) for _ in range(26)]
    verdict = decision(claim_ids[-1])
    assert (verdict["status"], verdict["reasonCode"]) == ("PENDED", "PROVIDER_VISIT_LIMIT")
    assert_matches_answer_key(verdict, "CLM-5004")


def test_claim_not_yet_decided_or_unknown_is_not_found_for_everyone(run):
    out = ask(f"Status of CLM-{run['base']}999?", "M-1001")
    assert "found" in out["answer"] and "PAID" not in out["answer"]


def test_benefits_come_from_the_live_member_record():
    live = httpx.get(f"{ADJUDICATION}/api/v1/members/M-1001/benefits", timeout=5, headers=signed_in("service")).json()
    out = ask("I'm M-1001. How much of my deductible is left?", "M-1001")
    assert f"${live['deductibleRemaining']:.0f}" in out["answer"]


def test_the_apis_refuse_callers_who_should_not_see_a_claim(run):
    claim_id = submit(run, "lapsed", "M-2002")  # James's
    decision(claim_id)
    intake, decisions = f"{INTAKE}/api/v1/claims/{claim_id}", f"{ADJUDICATION}/api/v1/decisions/{claim_id}"

    def status(url, headers=None):
        return httpx.get(url, headers=headers, timeout=5).status_code
    maria, james = signed_in("member", member_id="M-1001"), signed_in("member", member_id="M-2002")
    assert (status(intake), status(intake, maria), status(intake, james)) == (401, 404, 200)
    assert (status(decisions), status(decisions, james)) == (401, 403)
