import os

import pytest

from evalsys.bus import DECIDED, SUBMITTED, InMemoryBus, KafkaBus
from evalsys.controller import evaluate
from evalsys.crew import load_claims
from evalsys.stream import collect, submit, work

CASES = load_claims()


def test_claims_flow_through_the_bus_and_get_scored():
    bus = InMemoryBus()
    assert submit(bus, "v1", CASES) == len(CASES)
    assert all("expected" not in m["claim"] for _, m in bus.topics[SUBMITTED])   # no labels on the wire
    assert work(bus, "claims-crew", "fake-llm-v1") == len(CASES)
    assert work(bus, "claims-crew", "fake-llm-v1") == 0                          # offsets committed
    card = evaluate("v1", collect(bus, "v1", CASES))
    assert len(card.results) == len(CASES) * 7 and card.pass_rate() == 1.0


def test_scorer_ignores_other_runs_and_dedupes_replays():
    bus = InMemoryBus()
    submit(bus, "v1", CASES[:2])
    submit(bus, "v0", CASES[2:])
    work(bus, "claims-crew", "fake-llm-v1")
    bus.topics[DECIDED].append(bus.topics[DECIDED][0])                           # a replayed message
    assert sorted(case["claim_id"] for _, case, _ in collect(bus, "v1", CASES)) == ["CLM-6001", "CLM-6002"]


@pytest.mark.skipif(not os.getenv("KAFKA_BOOTSTRAP"), reason="set KAFKA_BOOTSTRAP to run against real Kafka")
def test_real_kafka_round_trip():
    import uuid

    run_id = f"it-{uuid.uuid4().hex[:8]}"   # own consumer group: a running crew-worker cannot steal it
    bus = KafkaBus()
    submit(bus, run_id, CASES)
    assert work(bus, "claims-crew", "fake-llm-v1", idle_timeout=5, group=run_id) >= len(CASES)
    card = evaluate(run_id, collect(bus, run_id, CASES, idle_timeout=5))
    assert len({r.case_id for r in card.results}) == len(CASES) and card.pass_rate() == 1.0
