# Load test: claim intake at 1.4, 15 and 50 claims per second

Plan item 5.5. Measured 2026-12-10 with [k6](../infra/loadtest/claims.js) against the full local stack:
nginx → 2 intake replicas → Redis + Postgres → outbox relay → Kafka → Adjudication Service.

**Machine:** one 4-CPU, 15 GB Linux VM running everything (stack and k6). Absolute numbers depend on
the machine; the shape of the results is what carries over.

**Why these rates:** 5,000 claims an hour is **1.4/s** on average; **15/s** is a 10× peak; **50/s** is
headroom (36× the average). Each run lasts 60 s at a constant arrival rate (an open model: arrivals
don't slow down when the system does). 10% of claims are sent twice with the same Idempotency-Key,
like a client retry.

## Results: intake (the HTTP answer)

| Rate | Claims | p50 ms | p95 ms | p99 ms | max ms | Failed | Retries answered from the stored result |
|---|---|---|---|---|---|---|---|
| 1.4/s | 85 | 12.6 | 19.8 | 102.9 | 463 | 0.00% | 13 |
| 15/s | 901 | 9.1 | 13.7 | 17.8 | 43 | 0.00% | 88 |
| 50/s | 3,001 | 5.6 | 9.5 | 14.7 | 29 | 0.00% | 296 |

SLO thresholds in the script (p95 < 300 ms, < 1% errors, > 99% checks) passed at every rate, with
large margins. The 1.4/s run went first on a freshly started stack, so its max and p99 include JVM
warm-up. Latency *falls* as the rate rises: the JIT and connection pools warm up; nothing is near saturation.

## Results: the asynchronous side (claim accepted → claim decided)

A fast 201 only means intake accepted the claim, so the database was checked after the runs:

| Measure | Value |
|---|---|
| Claims accepted / adjudicated | 3,987 / 3,987 (all PAID) |
| Intake outbox rows not yet published | 0 |
| End to end, received → adjudicated: p50 / p95 / p99 / max | 110 / 200 / 209 / 384 ms |

End-to-end time is dominated by the outbox relay's **200 ms poll interval**
(`claimstream.outbox.poll-ms`): that is the setting to change if decisions must be faster, at the
cost of more database polling.

## Failover: kill a replica under load

At 15/s, one intake replica was killed with `docker kill` 20 s into a 60 s run:
**0 of 983 requests failed.** The slowest request took 2,009 ms: it hit the dead replica, waited for
nginx's 2 s connect timeout, then was retried on the healthy replica. Retrying a POST is safe here
only because every claim carries an Idempotency-Key.

## What the test found

The first attempt sent every claim from one provider on one date. After 25 claims, the provider
visit-limit rule (the fraud signal that catches Quick Care's 40 visits in a day) correctly **PENDED**
the rest. The engine was right; the test data was unrealistic. The script now spreads claims over
both providers and 300 dates. Lesson: load-test data must respect business rules, or you measure
the wrong code path.

## What these numbers do and don't say

- They say the deterministic path has large headroom for 5,000 claims an hour on one small machine.
- They don't cover the AI crew with a real model (seconds per call, rate limits, cost): that's the
  real bottleneck at scale, measured separately once a real model is plugged in (plan 2.2).
- One machine runs everything, including k6; in production, measure from outside, with replicated
  Kafka and managed databases.

## Run it

```bash
docker compose up -d --build
docker run --rm -u 0 --network claimstream_default -v "$PWD/infra/loadtest:/scripts" grafana/k6:1.4.2 \
  run -e RATE=15 -e DURATION=60s -e BASE=http://load-balancer /scripts/claims.js
docker compose exec postgres psql -U claimstream -c "select status, count(*) from adjudication.adjudications group by 1"
```
