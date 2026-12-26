# ClaimStream

[![CI](https://github.com/Vindaru/claimstream/actions/workflows/ci.yml/badge.svg)](https://github.com/Vindaru/claimstream/actions/workflows/ci.yml)
![Java 21](https://img.shields.io/badge/java-21-orange)
![Spring Boot 3.5](https://img.shields.io/badge/spring%20boot-3.5-brightgreen)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)

ClaimStream is an event-driven platform that decides healthcare claims, with an AI assistant that explains each
decision to the member.

A provider submits a claim over REST. A rules engine checks coverage, duplicates and visit limits, prices each service,
applies the deductible, and saves one decision: **paid**, **denied** or **pended** for a person to review. Members then
ask **Claims Copilot** questions such as "Why was my claim denied?" and get an answer based on the saved decision.

> All members, providers and claims in this repository are invented. The platform is a pilot and is not set up for real
> health information.

## Features

**Claims processing**
- Claim intake with idempotency keys: a retried request returns the first answer and never creates a second claim.
- Rules for eligibility, duplicates, provider visit limits and medical necessity, then pricing from a fee schedule.
- One deductible per member and plan year, chosen by the date of service.
- Members, plans, providers and fees are kept in PostgreSQL, not in code.
- Batch processing of 100,000 claims, with single-thread, thread-pool and virtual-thread modes.

**Claims Copilot**
- A LangChain agent on Claude, through Amazon Bedrock or the Anthropic API.
- Four read-only tools: one claim, a member's claims, a member's benefits, and a cost estimate calculated in code.
- Follow-up questions, and optional search over plan documents.

**Reliability**
- Events are saved in the same transaction as the claim (transactional outbox), then sent to Kafka.
- If Redis is down, PostgreSQL takes over. If Kafka or the database is down, accepted claims wait and are decided later.
- Messages that can't be processed go to a dead-letter topic and can be replayed.

**Security and privacy**
- Signed tokens and roles on every API. Members see only their own claims; someone else's claim looks like a missing one.
- Social Security numbers, phone numbers, emails and birth dates typed in chat are removed before they reach the model.
- Traces are masked before they leave the service.

## Architecture

```mermaid
flowchart LR
    provider[Provider] -->|submit claim| intake[Intake Service]
    intake --> pg[(PostgreSQL)]
    intake --> redis[(Redis)]
    intake -->|claims.received| kafka[[Kafka]]
    kafka --> adj[Adjudication Service]
    adj --> engine[Rules engine]
    adj --> pg
    adj -->|claims.adjudicated| kafka
    member[Member] -->|question| copilot[Claims Copilot]
    copilot -->|read-only tools| adj
    copilot --> claude[Claude]
    copilot -->|masked traces, optional| langfuse[(Langfuse)]
```

| Service | What it does | Local port |
|---|---|---|
| Intake Service | Accepts claims and publishes `claims.received` | 8080 |
| Adjudication Service | Decides claims, stores decisions, publishes `claims.adjudicated` | 8081 |
| Claims Copilot | Chat page and API | 8765 |
| PostgreSQL, Redis, Kafka | Storage, idempotency cache, events | 5432, 6379, 9092 |

The copilot only reads and explains. It can't change a claim or a payment. The main design decisions are in
[docs/adr](docs/adr/).

**Built with:** Java 21, Spring Boot, PostgreSQL, Flyway, Redis, Kafka, Python 3.12, FastAPI, LangChain, Claude, Langfuse,
Testcontainers, Playwright, Docker Compose, Caddy, AWS CloudFormation.

## Quick start

You need Docker with Compose. The copilot starts with a free stand-in for Claude, so no API key is needed.

```bash
./scripts/make-env.sh          # writes random local secrets to .env, which git ignores
docker compose up -d --build
docker compose exec -e INTAKE_URL=http://intake-service:8080 copilot-api python seed_demo.py   # sample claims
```

Open <http://localhost:8765>, choose a member and ask "Why was CLM-5002 denied?"

To use the real model, set `COPILOT_MODE=live` and `ANTHROPIC_API_KEY` in `.env`, then run `docker compose up -d` again.
For Amazon Bedrock, see [docs/aiqa/BEDROCK.md](docs/aiqa/BEDROCK.md).

Stop with `docker compose down`. Adding `-v` also deletes the local data.

## API

Every request needs `Authorization: Bearer <token>`. For local use, make a token for a role:

```bash
TOKEN=$(docker compose exec -T copilot-api python auth.py provider --npi 1234567890)

curl -i -X POST localhost:8080/api/v1/claims \
  -H "Authorization: Bearer $TOKEN" -H 'Idempotency-Key: visit-6001' -H 'Content-Type: application/json' \
  -d '{"claimId":"CLM-6001","memberId":"M-1001","providerNpi":"1234567890","dateOfService":"2026-11-02",
       "lines":[{"lineNumber":1,"cptCode":"99213","billed":150.00}]}'
```

| Endpoint | Service | Who can call it |
|---|---|---|
| `POST /api/v1/claims` | Intake | Provider (own claims), service |
| `GET /api/v1/claims/{id}` | Intake | Whoever may see that claim |
| `GET /api/v1/decisions/{id}` | Adjudication | Service, reviewer |
| `GET /api/v1/members/{id}/decisions` | Adjudication | Service, reviewer |
| `GET /api/v1/members/{id}/benefits?on=YYYY-MM-DD` | Adjudication | Service, reviewer |
| `POST /api/v1/dead-letters/replay` | Adjudication | Service |
| `POST /chat` | Copilot | Member |

## Testing

```bash
./mvnw verify                                                             # Java, needs JDK 21 and Docker
cd claims-copilot && pip install -r requirements.txt && python -m pytest  # Python, no API key needed
```

| Layer | What it checks |
|---|---|
| Unit and integration | 176 Java tests, with real PostgreSQL, Redis and Kafka, and 197 Python tests |
| Decision replay | 1,918 claims with known answers, compared to the cent |
| Copilot evaluation | 45 questions plus 10 held out, graded by code checks and optionally by a second model |
| Security | Access control, prompt injection and privacy cases, and a [threat model](security/THREAT_MODEL.md) |
| Browser and end to end | 18 Playwright tests, and 7 tests from claim to answer on the full stack |

These run on every push, with the stand-in model. The latest full run on real Claude passed 36 of 40 questions, on
2026-12-17 with an earlier prompt; the current prompt has not been measured on Claude yet.

See the [QA framework](docs/QA_FRAMEWORK.md) and the [coverage of all 232 test cases](docs/TEST_COVERAGE.md).

## Deployment

The pilot runs on one AWS server. CloudFormation creates it, Docker Compose runs the services, and Caddy provides HTTPS.
Follow the [deployment guide](docs/DEPLOY.md).

## Project structure

```
claims-domain/          Domain model: money, members, claims
adjudication-engine/    Rules, pricing and benefits, without any framework
adjudication-service/   Kafka consumer, decision storage and decision API
intake-service/         Claim submission API
event-outbox/           Transactional outbox shared by both services
batch-intake/           Batch processing and threading benchmark
claims-copilot/         AI assistant, chat page and evaluations
eval-system/            Separate evaluation harness for a multi-step claims agent
risk-model/             Claim-risk scoring model and its tests
testdata/               Invented members, providers and claims with expected decisions
deploy/                 AWS template, HTTPS settings and server setup
security/               Threat model and red-team settings
docs/                   Design decisions, QA, AI and deployment guides
```

## Known limitations

- It runs on a single server, with no automatic backups or alerts yet.
- Pended claims are not retried automatically, and there is no review screen for them.
- A duplicate service inside a larger claim is not detected, and out-of-network charges have no cap.
- A street address, or a name the member types in chat, is not removed before the question reaches the model.

## Documentation

| Topic | Where |
|---|---|
| Design decisions | [docs/adr](docs/adr/) |
| Deployment and operations | [docs/DEPLOY.md](docs/DEPLOY.md) |
| QA approach and coverage | [docs/QA_FRAMEWORK.md](docs/QA_FRAMEWORK.md), [docs/TEST_COVERAGE.md](docs/TEST_COVERAGE.md) |
| Threat model | [security/THREAT_MODEL.md](security/THREAT_MODEL.md) |
| Copilot system card | [docs/aiqa/SYSTEM_CARD.md](docs/aiqa/SYSTEM_CARD.md) |
| Copilot evaluations | [claims-copilot/README.md](claims-copilot/README.md) |
| Plan document search | [docs/aiqa/RAG.md](docs/aiqa/RAG.md) |
