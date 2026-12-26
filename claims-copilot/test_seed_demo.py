"""The demo claims a fresh server starts with, against stand-ins for Intake and Adjudication."""
import json

import httpx

import auth
import seed_demo


def test_claims_are_submitted_in_an_order_that_gives_the_sample_decisions():
    submitted, waited_for = [], []

    def services(request):
        caller = auth.verify(request.headers["Authorization"].removeprefix("Bearer "))
        assert caller["role"] == "service"
        if request.method == "POST":
            claim = json.loads(request.content)
            submitted.append(claim)
            return httpx.Response(201)
        claim_id = request.url.path.split("/")[-1]
        waited_for.append((claim_id, len(submitted)))
        return httpx.Response(200, json={"status": "PAID", "reasonCode": None})

    seed_demo.seed(httpx.Client(transport=httpx.MockTransport(services)), "http://intake", "http://adjudication")
    ids = [c["claimId"] for c in submitted]
    assert ids[:3] == ["CLM-5001", "CLM-5002", "CLM-5003"]
    assert ids[-1] == "CLM-5004"  # Quick Care's claim over the daily limit of 25 goes last...
    assert sum(c["providerNpi"] == seed_demo.QUICK_CARE for c in submitted) == 26
    assert ("CLM-5001", 1) in waited_for  # the original is decided before its duplicate is sent
    before_last = {claim for claim, sent in waited_for if sent == len(submitted) - 1}
    assert len(before_last) == 25  # ...after all 25 before it are decided
    assert len({c["claimId"] for c in submitted}) == len(submitted)


def test_running_it_again_is_harmless():
    def services(request):
        return (httpx.Response(409) if request.method == "POST"
                else httpx.Response(200, json={"status": "PAID", "reasonCode": None}))
    seed_demo.seed(httpx.Client(transport=httpx.MockTransport(services)), "http://intake", "http://adjudication")
