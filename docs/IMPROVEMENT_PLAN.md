# Improvement plan: from portfolio to production-grade

An honest rating of ClaimStream as of 2026-12-10, what is missing per dimension, and the work that closes
each gap. The Status column is updated as items land. Targets are realistic for a portfolio project.

| Dimension | Start | Target | What moves it most |
|---|---|---|---|
| Distributed-systems correctness | 8 | 9.5 | Replicated Kafka + broker-kill test, versioned event schemas, dead-letter replay |
| AI quality / evaluation | 8 | 9.5 | Real-model run, 30+ golden claims, calibrated LLM judge, confidence intervals, online sampling |
| Code quality and testing | 8 | 9 | Python lint and types in CI, coverage, CI cleanup |
| Multi-agent AI depth | 5 | 8 | Real Claude adapter, real MCP server, LangGraph routing + human review, runtime guardrails |
| Production readiness | 3 | 7 | Load balancer + replicas, auth, tracing and metrics, measured load test, AWS demo |
| **Overall** | ~7 | ~8.5 | |

## 1. Distributed-systems correctness (8 → 9.5)
| # | Work | Proof | Status |
|---|---|---|---|
| 1.1 | 3-broker Kafka profile, RF 3, `min.insync.replicas=2` | Kill a broker mid-run: every claim gets exactly one verdict | |
| 1.2 | JSON Schema per event + contract tests in producer and consumer | CI fails when a producer change breaks a consumer | |
| 1.3 | Dead-letter replay command + alert on a non-empty DLT | A poison message is fixed and processed | |
| 1.4 | Outbox cleanup job | Test + ADR note | |
| 1.5 | Automated "Kafka down, claim still paid later" test | Runs in CI | |

## 2. AI quality / evaluation (8 → 9.5)
| # | Work | Proof | Status |
|---|---|---|---|
| 2.1 | Golden set to 30+ claims (boundaries, expired auth, ER admitted, unknown CPT, injection) | Each case has a reason and a change note | ✅ 30 claims; found 3 real bugs, fixed with regression tests |
| 2.2 | Real-model run v3 (Claude) vs fake v1 | `runs/v3.json` on the dashboard | needs a spending cap |
| 2.3 | LLM judge for faithfulness, calibrated on ~20 hand labels | Agreement rate recorded | needs a spending cap |
| 2.4 | Bootstrap confidence intervals; gate blocks only real regressions | Ranges on the dashboard | ✅ Wilson ranges per check; paired bootstrap per change; safety checks block on any new failure |
| 2.5 | Retrieval metrics: recall@k, MRR over many questions | Report table | ✅ 40 questions: recall@1 100%, abstain 100%; threshold sweep; 3 known misses for 4.5 |
| 2.6 | Cost and token checks per run | New check + tile | |
| 2.7 | Online eval: score a sample of live `claims.decided`, alert on drops | Demo alert | |

## 3. Code quality and testing (8 → 9)
| # | Work | Status |
|---|---|---|
| 3.1 | ruff + mypy for the Python projects, in CI | ✅ ruff (both projects) + mypy (eval-system) |
| 3.2 | Coverage: pytest-cov with a floor, JaCoCo report | ✅ pytest-cov floor 80%; JaCoCo floor 75%/module (78–97%) |
| 3.3 | CI cleanup: current action versions, cache and retry the Maven download | ✅ |
| 3.4 | Dependabot for Maven, pip, GitHub Actions | ✅ |

## 4. Multi-agent AI depth (5 → 8)
| # | Work | Proof | Status |
|---|---|---|---|
| 4.1 | Claude adapter with structured output per agent and a hard spending cap | v3 run (= 2.2) | needs a spending cap |
| 4.2 | Real MCP server for `search_policy` / `get_claim` | Tool-call check on real MCP traffic | |
| 4.3 | LangGraph routing: approve → short path, deny → full path, low confidence → human review | Graph + route tests | |
| 4.4 | Runtime guardrail: made-up codes and PHI blocked before sending | Bad message blocked, not sent | |
| 4.5 | Embedding retriever (pgvector) vs BM25 | Metrics table | |
| 4.6 | Per-agent token/latency budgets + fallback model | Checks + test | |
| 4.7 | Crew explains real denials from `claims.adjudicated` | One connected demo | |

## 5. Production readiness (3 → 7)
| # | Work | Proof | Status |
|---|---|---|---|
| 5.1 | nginx load balancer + 2 intake replicas | Kill a replica under load: no failed requests | ✅ 0 of 983 failed with a replica killed at 15/s; worst request 2 s (connect timeout, then retried) |
| 5.2 | Authentication (Spring Security, API key/JWT) | 401 without a token | |
| 5.3 | OpenTelemetry tracing intake → Kafka → adjudication → AI | One claim's trace across services | |
| 5.4 | Prometheus + Grafana: RPS, p95, consumer lag, outbox backlog, DLT, eval pass rate | Dashboard | |
| 5.5 | k6 load test at 1.4, 15, 50 claims/s | Results table | ✅ [LOADTEST.md](LOADTEST.md): 0 failures; p95 ≤ 20 ms at every rate; end-to-end p95 200 ms |
| 5.6 | SLOs + runbook | `docs/RUNBOOK.md` | |
| 5.7 | AWS demo with measured cost (`eval-system/docs/AWS_PLAN.md`) | Cost Explorer figure | needs OK |

## Order
| Phase | Items | Cost |
|---|---|---|
| A: free quick wins | 3.3, 3.4, 3.1, 3.2, 2.1, 2.4, 2.5, 5.1, 5.5 | $0 |
| B: observability and correctness | 5.3, 5.4, 1.1, 1.3, 1.4, 1.5, 5.6 | $0 |
| C: real AI | 4.1/2.2, 2.3, 4.4, 4.6, 2.6 | ~$1–3, capped |
| D: agent depth | 4.2, 4.3, 4.5, 4.7, 2.7 | $0–1 |
| E: cloud and security | 5.2, 1.2, 5.7 | < $1, needs OK |
