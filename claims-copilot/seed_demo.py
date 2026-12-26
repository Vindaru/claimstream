"""Gives a fresh server the sample claims CLM-5001 to CLM-5004, by submitting them like a clearinghouse would.

They go through the real path (Intake -> Kafka -> rules engine), so the copilot explains real decisions:
  CLM-5001 PAID, CLM-5002 DENIED (duplicate of 5001), CLM-5003 DENIED (James's coverage ended),
  CLM-5004 PENDED (Quick Care's 26th visit in one day; the limit is 25).
CLM-5005 (eligibility system down) can't be made on purpose and is left out. Running this again changes nothing.

  docker compose exec copilot-api python seed_demo.py
"""
import os
import time

import httpx

import auth

DR_PATEL, QUICK_CARE = "1234567890", "9876543210"
VISIT_DAY = "2026-10-20"
WAIT_S = 240  # the Java services need a while to start on a small server


def seed(client, intake, adjudication):
    def signed_in():
        return {"Authorization": f"Bearer {auth.issue('service', ttl_s=60)}"}

    def call(method, base, path, headers=None, **kwargs):
        """One request, waiting for a service that is still starting or too busy to answer."""
        deadline = time.monotonic() + WAIT_S
        while True:
            try:
                return client.request(method, base + path, headers=signed_in() | (headers or {}), **kwargs)
            except (httpx.ConnectError, httpx.TimeoutException):  # safe to repeat: see Idempotency-Key below
                if time.monotonic() >= deadline:
                    raise RuntimeError(f"{base} is not answering after {WAIT_S}s: check docker compose logs") from None
                time.sleep(2)

    def submit(claim_id, member_id, npi=DR_PATEL):
        response = call("POST", intake, "/api/v1/claims", headers={"Idempotency-Key": f"seed-{claim_id}"},
                        json={"claimId": claim_id, "memberId": member_id, "providerNpi": npi,
                              "dateOfService": VISIT_DAY,
                              "lines": [{"lineNumber": 1, "cptCode": "99213", "billed": 150.00}]})
        if response.status_code not in (201, 409):  # 409: already there from an earlier run
            raise RuntimeError(f"{claim_id}: intake answered {response.status_code} {response.text}")

    def decided(claim_id):
        deadline = time.monotonic() + WAIT_S
        while time.monotonic() < deadline:
            response = call("GET", adjudication, f"/api/v1/decisions/{claim_id}")
            if response.status_code == 200:
                return response.json()
            time.sleep(0.5)
        raise RuntimeError(f"no decision for {claim_id} after {WAIT_S}s: is the adjudication service running?")

    def show(claim_id):
        verdict = decided(claim_id)
        print(f"{claim_id}: {verdict['status']} {verdict.get('reasonCode') or ''}".rstrip())

    submit("CLM-5001", "M-1001")
    show("CLM-5001")  # decided first, so the next one is the duplicate
    submit("CLM-5002", "M-1001")
    submit("CLM-5003", "M-2002")
    show("CLM-5002")
    show("CLM-5003")
    others = [f"CLM-59{n:02d}" for n in range(1, 26)]
    for n, claim_id in enumerate(others, start=1):
        submit(claim_id, f"M-3{n:03d}", QUICK_CARE)
    for claim_id in others:
        decided(claim_id)
    submit("CLM-5004", "M-3040", QUICK_CARE)
    show("CLM-5004")


if __name__ == "__main__":
    with httpx.Client(timeout=10) as http:
        seed(http, os.environ["INTAKE_URL"], os.environ["ADJUDICATION_URL"])
