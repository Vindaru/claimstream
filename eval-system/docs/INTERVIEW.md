# Teach-back and interview answers

## The 30-second version
"I built an evaluation system for a multi-agent claims assistant. Four agents (intake, policy
lookup with RAG over S3, decision, explanation) process each claim and record a trace of every
step. One controller runs every test claim through the crew and scores every step with named
checks: right policy retrieved, valid tool call, correct decision and code, no made-up denial
codes, faithful explanation, under 2 seconds. Runs are saved, so v2 is compared with v1 check by
check, and a GitHub Actions gate blocks the merge when anything regresses. It runs the same way
with claims flowing through Kafka. When I planted two regressions in v2, the dashboard showed
exactly which agent step broke."

## The picture
```
claim ─► Kafka claims.submitted ─► crew worker: Intake → Policy(RAG, S3) → Decision → Explain
                                        │ trace of every step
                                        ▼
                       Kafka claims.decided ─► controller ─► 7 checks per claim ─► Scorecard
                                                                  │
                                    runs/v1.json, v2.json ◄───────┤
                                    compare → dashboard → CI gate (exit 1 blocks merge)
```

## Design decisions worth explaining
| Decision | Why |
|---|---|
| Score every agent step, not just the final answer | A wrong denial can come from intake, retrieval or decision. Per-step checks say which, so the fix goes to the right place. |
| Deterministic fake LLM behind a 4-method interface | Free, repeatable runs. A score change means the code changed, not the dice. A real or fine-tuned model plugs into the same registry. |
| BM25 retrieval first | Cheap, explainable and deterministic baseline. An embedding retriever would be measured against it with the same "Retrieves the right policy doc" check. |
| "No made-up denial codes" checks against the retrieved policy | Hallucinated codes are the most harmful failure in claims: they look real. The check is grounded in what the agent actually read. |
| Golden labels never go on Kafka | Production messages don't carry answers. The controller joins outputs to the golden set by claim id. |
| Kafka: idempotent producer, key = claim id, commit after work | No lost or duplicated decisions; one claim's events stay in order; at-least-once, and the scorer dedupes replays. |
| Gate = floors + no regressions | Floors stop unsafe releases (zero tolerance for made-up codes); the regression rule stops slow decay even above the floor. |
| Crashing check = FAIL, not a crashed run | One broken check must not hide the other results. |

## Likely questions
**How is this different from unit tests?** Unit tests check code paths with fixed answers. Evals
score model behaviour on realistic cases, give partial credit (a 0.5 for right decision, wrong code;
reciprocal rank for retrieval), and compare versions over time.

**Is the golden set big enough?** Six claims proved the pipeline. Growing it to 30 (boundaries,
expired auth, ER admission, injection, uncovered services) found three real bugs on the first run:
uncovered claims were *denied* on a coincidental keyword match, an expired prior auth was *approved*,
and an admitted ER visit was *denied*. Each fix has a regression test. It should keep growing from
production errors, and regressions should be judged with confidence intervals, not single pass rates.

**How would you score faithfulness with a real LLM?** Keep the rule-based check as a cheap first
gate, and add an LLM-as-judge (for example DeepEval GEval, already used in claims-copilot) that
reads the retrieved policy and the explanation. Calibrate the judge on a hand-labelled sample
before trusting it, and cap its spend.

**What does the trace give you in production?** The same checks can run on live traffic from
claims.decided (sampled), so quality is monitored after release, not only before.

**How do you compare a fine-tuned model to the base model?** Register both in `apps.MODELS`, run
the controller with each `--model`, save both runs, and compare. Same cases, same checks, one report.

**What would you do next?** Bigger golden set; LLM judge with a cost cap; embedding retriever
compared against BM25; latency measured with a real model; live sampling from Kafka with alerts.

## Check yourself
1. v2 failed "No made-up denial codes" on CLM-6003. Which step was blamed and why not retrieval?
2. Why does the scorer consume claims.decided with `commit=False`?
3. What two rules does the gate apply, and which one catches slow decay?
