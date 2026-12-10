# Architecture walkthrough and interview pitch

How ClaimStream is built, how one claim flows end to end, how it would handle 5,000 claims an hour,
and the pitch with follow-up answers. Built vs proposed is marked; see [IMPROVEMENT_PLAN.md](IMPROVEMENT_PLAN.md)
for the honest rating and what closes each gap. One-line summary: **production-grade patterns,
portfolio-scale deployment.**

## Stages and agents

| Stage | What | Tech | AI agents |
|---|---|---|---|
| M0–M1 | Immutable domain model | Java 21, Maven multi-module | 0 |
| M2 | Rules-engine adjudication: rule chain, pricing, benefits | Java | 0 (deterministic on purpose) |
| M3 | Batch intake of 100k claims: single thread vs pool vs virtual threads | Java 21 | 0 |
| M4 | REST intake with idempotency keys | Spring Boot 3.5, Postgres 16, Redis 7, Flyway, Testcontainers | 0 |
| M5 | Outbox → Kafka `claims.received` → Adjudication Service → `claims.adjudicated`, DLT | Kafka 3.9 KRaft, Spring Kafka | 0 |
| Copilot | Member Q&A ("Why did I pay $110?") | Python, LangChain, Claude Haiku, Langfuse, DeepEval | 1 real LLM agent (2 read-only tools) + intent guard + LLM judge |
| Eval system | Intake → Policy (BM25 over S3) → Decision → Explain; controller, 7 checks, history, dashboard, CI gate | Python 3.12, boto3/moto, confluent-kafka, pytest, GitHub Actions | 4 agent roles on a deterministic fake LLM (swappable) |

**The rule:** the deterministic engine decides payment; AI advises and explains; a person decides (ADR-0004).

## Architecture

```
 Client ─HTTP─► Intake Service ──SETNX──► Redis (lock 30 s, answer 24 h)
  (Idempotency-Key)   │ one transaction: claim + idempotency row + outbox row
                      ▼
                Postgres ──relay (200 ms, SKIP LOCKED)──► Kafka claims.received (key = member id, 6 partitions)
                                                                     │
                                       Adjudication Service (3 consumer threads, idempotent consumer)
                                       rule chain + pricing + benefits; one transaction: verdict + history + outbox
                                                                     │              └─poison─► claims.received.DLT
                                                                     ▼
                                                           Kafka claims.adjudicated

 Claims Copilot: 1 agent, Claude Haiku, 2 tools ─ PHI masking ─► Langfuse; golden set + LLM judge
 Eval system:   claims.submitted ─► crew (4 roles, per-step trace) ─► claims.decided ─► controller ─► 7 checks
                runs/v1, v2 ─► compare ─► dashboard ─► CI gate
```

Hosting today: Docker Compose on one host (Postgres, Redis, Kafka, intake :8080, adjudication :8081; eval stack:
moto S3 :5000, Kafka :9094, crew worker). CI: GitHub Actions (Maven verify + images, Copilot offline evals,
eval gate with a real Kafka service container).

## One claim, end to end (built)

1. `POST /api/v1/claims` with an `Idempotency-Key`; intake runs it on a Java 21 virtual thread.
2. Redis gate `SET key IN_PROGRESS NX EX 30`: of 50 simultaneous retries, one proceeds. Redis down → Postgres
   fallback. Redis is the fast path; the Postgres unique constraint is the guarantee.
3. Validation against the domain model (4xx on bad input).
4. One Postgres transaction: claim, idempotency record, `ClaimReceived` outbox row. No dual write.
5. `201`; Redis caches the answer for 24 h so retries skip Postgres.
6. Outbox relay (200 ms poll, `FOR UPDATE SKIP LOCKED`) publishes to `claims.received`, key = member id,
   `acks=all`, idempotent producer. Kafka down → the claim waits in the outbox (tested: CLM-5005 paid after recovery).
7. Adjudication Service: skip if already processed; rule chain + pricing + benefits; one transaction for verdict,
   history and a `ClaimAdjudicated` outbox row; offset committed after processing.
8. Failures: 2 retries 500 ms apart, then `claims.received.DLT`.
9. AI side: `claims.submitted` → crew → `claims.decided` (decision + 4-step trace) → controller joins the golden
   set by claim id → 7 checks → saved run → compare → gate. (Not yet wired to `claims.adjudicated`: plan item 4.7.)

## 5,000 claims an hour

5,000/h ≈ 1.4 claims/s; size for 10× peaks (~15/s), target 50/s headroom. Each request is ~2 Redis operations and
one small transaction. Measured ([LOADTEST.md](LOADTEST.md)): at 50/s (36× the average) through nginx and 2 replicas,
p95 9.5 ms, 0 failures; every claim adjudicated, end-to-end p95 200 ms (the outbox poll interval); a replica killed
mid-test at 15/s failed 0 of 983 requests.

| Layer | At 5k/h | Scaling design |
|---|---|---|
| Load balancer | built: nginx, least-conn, retries on another replica | ALB or Kubernetes ingress in the cloud; health checks on `/actuator/health` |
| Intake (stateless) | 1 enough, 2 for availability | Any replica answers a retry (state in Redis/Postgres); autoscale on CPU/RPS |
| Redis | ~120k small keys (5k/h × 24 h TTL) | Managed replica for failover; loss costs speed, not correctness |
| Postgres | a few writes/s | Pool sizing, index on unsent outbox rows, outbox cleanup |
| Kafka | ~15 msg/s peak | Prod: 3 brokers, RF 3, `min.insync.replicas=2`; 6 partitions cap consumers at 6 per group; scale on lag; alert on DLT |
| Adjudication | ms per claim | Add instances up to the partition count |
| AI crew | real LLM: 4 calls × 1–3 s per claim | Only denied/pended claims; async workers with a concurrency cap; backoff on rate limits; small models for intake/explain; cached retrieval; spend cap |
| Evaluation | full golden set in CI | Sample 1–5% of live `claims.decided`; alert on pass-rate drops |
| Hosting | Compose, one host | Same images on ECS Fargate or Kubernetes with RDS, ElastiCache, MSK (`eval-system/docs/AWS_PLAN.md`) |

*"At 5k an hour the deterministic path is easy. The constraints are Kafka partitions as the ceiling on consumer
parallelism and LLM latency, cost and rate limits, so AI stays off the decision path and only sees the claims
that need explaining."*

## The pitch (about 2 minutes)

> I built ClaimStream, a healthcare claims platform, in stages, each teaching one distributed-systems problem. The
> core is Java 21 and Spring Boot: an immutable domain model, a rules-engine adjudicator, and a REST intake that is
> safe to retry, with a Redis lock as the fast path and a Postgres unique constraint as the guarantee.
>
> In M5 I made it event-driven. Intake writes the claim and an outbox event in one transaction; a relay publishes to
> Kafka keyed by member, so each member's claims stay in order. The Adjudication Service is an idempotent consumer
> that retries transient failures and sends bad messages to a dead-letter topic. I tested it with Kafka stopped: the
> claim still got a 201 and was paid once Kafka came back.
>
> On top sits an AI layer with one rule: AI advises, the engine decides. The Claims Copilot is a LangChain agent on
> Claude Haiku with two read-only tools; it masks PHI before anything reaches Langfuse and is scored against a golden
> set with code checks and an LLM judge.
>
> Then I built an evaluation system for multi-agent work: a four-role crew where every step leaves a trace. One
> controller scores every step with seven named checks: right policy retrieved, valid tool call, correct decision and
> code, no made-up denial codes, faithful explanation, latency. Runs are versioned, a GitHub Actions gate blocks
> regressions, and the same flow runs through Kafka. When I planted two regressions in v2, the gate blocked it and
> pointed at the decision and explanation steps.
>
> The crew runs on a deterministic fake model on purpose, so scores are repeatable. Next I score a real model as v3
> and connect the controller to the real `claims.adjudicated` topic.

## Follow-up questions

1. **Why an outbox?** Writing to the database and then to Kafka is two writes; a crash between them loses or invents an event. The outbox row commits with the data; the relay gives at-least-once, so consumers are idempotent.
2. **Exactly-once?** At-least-once delivery plus idempotent processing: effectively once. The processed-event check is in the same transaction as the verdict.
3. **Why key by member id?** Ordering is per partition, and duplicate and visit-limit rules depend on the member's earlier claims. Watch for hot partitions.
4. **Redis dies mid-request?** The lock expires in 30 s and the Postgres unique constraint still rejects the duplicate: loss of speed, not correctness.
5. **How do you evaluate a multi-agent system?** Per step, not just the final answer; deterministic checks first, an LLM judge only where meaning matters and only after calibration; versioned runs and a gate.
6. **Is the golden set big enough?** It started at 6 claims, which proves the pipeline but not much else. Growing it to 30
   (boundaries, expired auth, admission, injection, uncovered services) found three real bugs on the first run: claims no
   policy covers were *denied* because a common word matched the MRI policy, an expired prior auth was *approved*, and an
   ER visit ending in admission was *denied*. Fixes: a measured minimum relevance score with routing to a person, auth
   validity on the date of service, admission counts as emergency; each has a regression test. Next: confidence
   intervals (plan 2.4), because 30 is still small.
7. **Hallucinated denial codes?** The check accepts only codes present in the policy the agent retrieved; at runtime the same check becomes a guard (plan 4.4).
8. **Why not LangGraph or CrewAI?** A fixed 4-step pipeline is easier to test as plain code; LangGraph comes with branching and human review (plan 4.3).
9. **What breaks first at 10×?** LLM rate limits and cost, then partition count, then Postgres connections if replicas and pool are not sized together.
10. **Security and PHI?** PHI masking before tracing exists for the Copilot. Missing: API auth, cloud encryption/IAM, audit logs (plan 5.2).
