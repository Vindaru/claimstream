# ClaimStream

A distributed healthcare **claims adjudication platform**, built from scratch one milestone at a time to learn
how large-scale, multi-tier, event-driven systems are designed, built, tested and operated.

A claim flows through **submission → eligibility → pricing → adjudication → payment → remittance**.
By the end, ClaimStream does that across independent services over Kafka and gRPC, with idempotency,
sagas, circuit breakers, fraud scoring, caching and full observability.

On top of that sits an **AI layer, the Claims Copilot**: a LangChain / LangGraph agent that explains, triages and
answers questions about claims, while the deterministic engine stays the only thing that decides payment.

## 🤖 Claims Copilot (AI layer, planned for M8.5)

| Feature | What it does | AI technique |
|---|---|---|
| Fraud explainer | Turns a pended claim's signals (CLM-5004: 40 visits in a day) into a plain-English note for the reviewer | Prompting, structured output |
| Pend-queue triage agent | Looks at each pended claim, calls ClaimStream APIs as tools, suggests *retry*, *needs review* or *likely deny* | LangGraph agent, tool calling, human-in-the-loop |
| Member Q&A | Answers "Why did I pay $110?" from Maria's EOB and plan document | RAG on pgvector |
| Appeal drafter | Drafts an appeal or explanation letter for a denied claim (CLM-5003) | Prompt templates, guardrails |

```mermaid
flowchart LR
    K[[Kafka: claim events]] --> C[claims-copilot<br/>Python · LangGraph]
    C -- tools --> API[ClaimStream APIs<br/>eligibility · history · claims]
    C -- retrieve --> V[(pgvector<br/>plan docs, EOBs)]
    C --> H[Human reviewer<br/>approves or rejects]
    H --> API
```

**The rule:** the Copilot *advises*, a person *decides*. It never changes a payment, and PHI is masked before any
prompt leaves the service. See [ADR-0004](docs/adr/0004-claims-copilot-ai-layer.md).

## Quick start

Prerequisites: JDK 21, Docker Desktop running.

```bash
./mvnw verify                 # Checkstyle + unit + integration tests (Testcontainers)
docker compose up -d --build  # Postgres, Redis, Kafka + Intake and Adjudication services
curl -s localhost:8080/actuator/health
curl -s localhost:8080/api/v1/platform
# M4: submit CLM-5002; run it twice and the second answer says Idempotent-Replayed: true
curl -i -X POST localhost:8080/api/v1/claims -H 'Content-Type: application/json' -H 'Idempotency-Key: maria-5002' \
  -d '{"claimId":"CLM-5002","memberId":"M-1001","providerNpi":"1234567890","dateOfService":"2026-10-20",
       "lines":[{"lineNumber":1,"cptCode":"99213","billed":150.00}]}'
# M5: the claim is decided asynchronously by the Adjudication Service, via Kafka
docker compose exec postgres psql -U claimstream -c "select claim_id, status, reason_code from adjudication.adjudications"
docker compose down

# M3: batch intake benchmark (100k claims through 3 threading models)
./mvnw -q -pl batch-intake -am package -DskipTests && java -jar batch-intake/target/batch-intake.jar
```

| Service | Port |
|---|---|
| Intake Service | 8080 |
| Adjudication Service | 8081 |
| PostgreSQL (`claimstream` / `claimstream`) | 5432 |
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
├── claims-copilot/          # Python LangChain agent + Langfuse tracing and evals (docs/LANGFUSE_LEARNING.md)
├── eval-system/             # evaluation controller: scores every agent step on every run, CI gate (eval-system/README.md)
├── config/checkstyle/       # code style rules
├── docker-compose.yml       # local stack
├── .github/workflows/ci.yml # CI: style → compile → tests → image
├── .github/workflows/eval-gate.yml # eval-system tests + quality gate
└── docs/
    ├── LEARNING.md          # study guide, one section per milestone
    ├── lessons/             # full milestone lessons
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
| **M8.5** | **🤖 Claims Copilot: LangChain / LangGraph agent, tools, RAG on pgvector** | planned |
| M9 | Scaling & performance | |
| M10 | Observability & operations | |
| M11 | SDLC wrap-up | |

See [`docs/LEARNING.md`](docs/LEARNING.md) for the study guide.
