# ClaimStream

[![CI](https://github.com/Vindaru/claimstream/actions/workflows/ci.yml/badge.svg)](https://github.com/Vindaru/claimstream/actions/workflows/ci.yml)
![Java 21](https://img.shields.io/badge/java-21-orange)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)

A healthcare **claims adjudication platform** in Java 21 / Spring Boot, plus **Claims Copilot**, a LangChain agent
that explains claims to members and is **traced in Langfuse and graded against a golden set**. I am building it one
milestone at a time to learn how large, event-driven systems are designed, tested and operated, and how to test an
LLM feature that sits next to them. All member and claim data is synthetic.

> **Demo (2 min):** _video link coming soon_

## What this project shows

- **AI quality engineering:** a 40-case golden set (plus 10 held out) built from the rules engine (never from the
  model), 6 deterministic checks plus an LLM-as-judge rubric, a CI gate against a saved baseline, Langfuse traces, datasets and experiments, and PHI masked
  before any trace leaves the process. See [claims-copilot/](claims-copilot/README.md).
- **Backend correctness:** an immutable domain model, a rules-engine adjudication chain, idempotent REST intake
  (Postgres + Redis) proven with race-condition and 50-thread tests, and a 100k-claim batch benchmark across
  single-thread, thread-pool and virtual-thread pipelines.
- **Security:** signed login tokens on every API, ownership checks in code (someone else's claim looks like a missing
  one), no default secrets, and a [threat model](security/THREAT_MODEL.md) that tracks what is still open.
- **Test engineering:** Checkstyle, unit and Testcontainers integration tests in CI on every push, plus offline
  copilot tests that need no API key.

## Architecture

Solid boxes are built; dashed boxes are planned milestones.

```mermaid
flowchart LR
    subgraph Java["Java 21 / Spring Boot (built)"]
        client[Client] --> intake[Intake Service<br/>REST + idempotency keys]
        intake --> pg[(PostgreSQL)]
        intake --> redis[(Redis)]
        batch[Batch intake<br/>100k claims] --> engine
        intake --> domain
        batchfile[Batch file] --> batch
        engine[Adjudication engine<br/>rules chain, pricing, benefits]
        engine --> domain[Claims domain model]
    end
    subgraph AI["Claims Copilot, Python (built)"]
        q[Member question] --> agent[LangChain agent<br/>Claude Haiku]
        agent -- tools --> facts[get_claim<br/>list_member_claims<br/>get_member_benefits<br/>estimate_member_cost]
        facts -.->|answers copied from| engine
        agent --> mask[[PHI masking]] --> lf[(Langfuse<br/>traces, datasets, scores)]
        golden[(Golden set<br/>45 cases + 10 held out)] --> evals[6 code checks<br/>+ LLM judge] --> lf
        agent --> evals
    end
    intake -->|M5: outbox, claims.received| kafka[[Kafka claim events]]
    kafka --> adj[Adjudication Service<br/>idempotent consumer] --> engine
    adj -->|claims.adjudicated| kafka
    kafka -.->|M8.5 planned| triage[LangGraph pend-queue triage]
    triage -.->|advises| human[Human reviewer decides]
```

**The rule:** the Copilot *advises*, a person *decides*. It never changes a payment, and PHI is masked before any
prompt or trace leaves the service. See [ADR-0004](docs/adr/0004-claims-copilot-ai-layer.md).

## How it is tested

[docs/QA_FRAMEWORK.md](docs/QA_FRAMEWORK.md): the whole test approach, layer by layer, with the red team and the known
gaps. [docs/TEST_COVERAGE.md](docs/TEST_COVERAGE.md): all 232 cases and the test behind each.
[docs/LEARNINGS.md](docs/LEARNINGS.md): what went wrong and what we changed.

## Claims Copilot eval results

| Run | Result | What it showed |
|---|---|---|
| Claude Haiku 4.5 on Bedrock, 2026-12-17 | **36 of 40** cases passed | Two wrong deductible sums, one missing reason code, and one correct refusal the grader misread (fixed). A tool now does the math in code, and prompt v3 (the default) tells the model to use it; **not re-run live yet**. |
| Real Claude Haiku, 2026-10-28 (first 12 cases) | **10 of 12** cases passed | Both failures were **answer-key bugs**, not bot bugs: a date written as "September 30, 2026" instead of `2026-09-30`, and an injection case that wrongly expected a lookup the bot correctly refused. Both cases were fixed as v2 with a written `change_note`. |
| Offline rule-based fake (runs free, every push) | 40 of 45 passed, by design | The fake is a deliberate "lazy student": the code checks catch its vague benefits answers and its lookups where it should have refused (prompt injection). |
| Offline unit tests (`pytest`, no keys) | 197 passed, 52 skipped | PHI masking, authorization, login, cost math, RAG and the graders. The skipped tests need real Claude (`RUN_LLM_TESTS=1`) or the running stack. |

The rule from that first real run: when a case fails, first ask "is the bot wrong or is the answer key wrong?", fix
the key only with a written reason, and never loosen a case just to get green.

| Copilot feature | Status | AI technique |
|---|---|---|
| Claim explainer Q&A ("Why did I pay $110?") with 3 read-only tools | Built, traced, evaluated | LangChain `create_agent`, tool calling |
| Fraud explainer for pended claims | Planned (M8.5) | Prompting, structured output |
| Pend-queue triage agent with human-in-the-loop | Planned (M8.5) | LangGraph, tool calling |
| Member Q&A over plan documents | Built and evaluated (26 cases), off by default (`COPILOT_PLAN_DOCS=1`); EOBs and pgvector planned (M8.5) | RAG: BM25 or a Bedrock Knowledge Base ([docs](docs/aiqa/RAG.md)) |
| Appeal drafter | Planned (M8.5) | Prompt templates, guardrails |

## Quick start

Prerequisites: JDK 21, Docker Desktop running.

```bash
./mvnw verify                 # Checkstyle + unit + integration tests (Testcontainers)
./scripts/make-env.sh         # once: writes random local secrets to .env (git-ignored)
docker compose up -d --build  # Postgres, Redis, Kafka + Intake and Adjudication services
curl -s localhost:8080/actuator/health
curl -s localhost:8080/api/v1/platform
# Sign in as Dr. Patel's office (needs the Python setup below; tokens last an hour)
set -a; source .env; set +a
TOKEN=$(cd claims-copilot && python auth.py provider --npi 1234567890)
# M4: submit CLM-5002; run it twice and the second answer says Idempotent-Replayed: true
curl -i -X POST localhost:8080/api/v1/claims -H 'Content-Type: application/json' -H 'Idempotency-Key: maria-5002' \
  -H "Authorization: Bearer $TOKEN" \
  -d '{"claimId":"CLM-5002","memberId":"M-1001","providerNpi":"1234567890","dateOfService":"2026-10-20",
       "lines":[{"lineNumber":1,"cptCode":"99213","billed":150.00}]}'
# M5: the claim is decided asynchronously by the Adjudication Service, via Kafka
docker compose exec postgres psql -U claimstream -c "select claim_id, status, reason_code from adjudication.adjudications"
docker compose down

# Claims Copilot eval lab, offline and free (Python 3.12)
cd claims-copilot && pip install -r requirements.txt && python build_golden_set.py && python run_evals.py && cd ..

# M3: batch intake benchmark (100k claims through 3 threading models)
./mvnw -q -pl batch-intake -am package -DskipTests && java -jar batch-intake/target/batch-intake.jar
```

Upgrading from a version without `.env`? Your old Postgres volume still has the old password: `docker compose down -v`
deletes the local data and starts clean.

All ports are open on 127.0.0.1 only.

| Service | Port |
|---|---|
| Intake Service | 8080 |
| Adjudication Service | 8081 |
| Claims Copilot (chat page) | 8765 |
| PostgreSQL (user `claimstream`, password in `.env`) | 5432 |
| Redis | 6379 |
| Kafka (host listener) | 9092 |

## Repository layout

```
claimstream/
├── pom.xml                  # parent POM: Java 21, Spring Boot 3.5, Checkstyle
├── claims-domain/           # plain-Java domain model: Money, Member, Claim...
├── adjudication-engine/     # rules chain, pricing, benefits, claim lifecycle
├── batch-intake/            # 100k-claim batch file: single thread vs thread pool vs virtual threads
├── event-outbox/            # transactional outbox + Kafka relay, shared by services (M5)
├── intake-service/          # REST intake with idempotency keys (Postgres + Redis), publishes claims.received
├── adjudication-service/    # consumes claims.received, runs the rules, publishes claims.adjudicated (M5)
├── claims-copilot/          # Python LangChain agent + Langfuse tracing and evals
├── eval-system/             # evaluation controller: scores every agent step on every run, CI gate (eval-system/README.md)
├── risk-model/              # claim-risk scoring model: layered ML tests, champion vs challenger
├── deploy/                  # one-server AWS pilot: CloudFormation, HTTPS, setup ([guide](docs/DEPLOY.md))
├── scripts/make-env.sh      # random local secrets for docker compose
├── config/checkstyle/       # code style rules
├── docker-compose.yml       # local stack
├── .github/workflows/ci.yml # CI: style → compile → tests → image
├── .github/workflows/eval-gate.yml # eval-system tests + quality gate
├── security/                # threat model, garak and PyRIT configs
└── docs/
    ├── aiqa/                # copilot system card, Bedrock setup
    └── adr/                 # architecture decision records
```

## Milestones

| # | Topic | Status |
|---|---|---|
| M0 | Big picture & setup | ✅ |
| M1 | Domain model (OOD) | ✅ |
| M2 | Adjudication rules engine (design patterns) | ✅ |
| M3 | Batch intake (multi-threading) | ✅ |
| M4 | Idempotency & concurrency correctness | ✅ |
| M5 | Event-driven services (Kafka, outbox) | ✅ |
| M6 | Reliability (timeouts, retries, circuit breaker, gRPC) | |
| M7 | Distributed transactions (saga) | |
| M8 | Fraud detection | |
| **M8.5** | **🤖 Claims Copilot: LangChain / LangGraph agent, tools, RAG on pgvector** | eval lab ✅ and plan-document RAG ✅ (offline); triage agent, fraud explainer and appeal drafter planned |
| M9 | Scaling & performance | |
| M10 | Observability & operations | |
| M11 | SDLC wrap-up | |

Design decisions are recorded in [`docs/adr/`](docs/adr/).
