"""The replay command signs in as a service and says so when the service refuses.

  python -m pytest -q test_replay_dead_letters.py
"""
import httpx
import pytest

import auth
from replay_dead_letters import replay


def test_it_signs_in_as_a_service_and_reports_the_count():
    def service(request):
        token = request.headers["Authorization"].removeprefix("Bearer ")
        ok = auth.verify(token)["role"] == "service" and request.url.path == "/api/v1/dead-letters/replay"
        return httpx.Response(200 if ok else 403, json={"replayed": 3})
    assert replay(httpx.Client(transport=httpx.MockTransport(service)), "http://a") == 3


def test_a_refusal_is_an_error_not_a_zero():
    refuse = httpx.MockTransport(lambda request: httpx.Response(403))
    with pytest.raises(httpx.HTTPStatusError):
        replay(httpx.Client(transport=refuse), "http://a")
