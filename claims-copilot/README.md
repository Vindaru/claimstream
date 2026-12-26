# Claims Copilot

The AI assistant of [ClaimStream](../README.md). Members ask about their claims and benefits in plain language, and it
answers from the decisions the rules engine saved. It can only read: it never changes a claim or a payment.

> **Question:** Why was CLM-5002 denied?
>
> **Answer:** CLM-5002 was denied (DUPLICATE_CLAIM) because it repeats CLM-5001, which was already paid.

Everything in this folder runs on a free, rule-based stand-in for Claude by default. Only the commands marked "live"
call a real model and cost money.

## How it works

```mermaid
flowchart LR
    page[Chat page] -->|question + login token| api[API]
    api -->|SSN, phone, email and<br/>birth date removed| agent[LangChain agent]
    agent <--> claude[Claude]
    agent -->|checks who is asking| tools[Read-only tools]
    tools --> adj[Adjudication Service]
    agent -->|masked| lf[(Langfuse traces)]
```

| Tool | What it returns |
|---|---|
| `get_claim` | One claim: status, reason, amounts and explanation |
| `list_member_claims` | The member's latest claims |
| `get_member_benefits` | Plan, deductible, and how much of it is met |
| `estimate_member_cost` | What the member would pay, calculated in code and not by the model |
| `search_plan_documents` | Passages from plan documents. Off unless `COPILOT_PLAN_DOCS=1` |

**Access is decided in code, not in the prompt.** The tools compare the member in the login token with the owner of the
record. Someone else's claim gives the same answer as a claim that doesn't exist. The tools also leave out the member's
name and birth date, so the model never gets them from our data.

## Run it

You need Python 3.12.

```bash
pip install -r requirements.txt
DEMO_LOGIN=1 CLAIMSTREAM_JWT_SECRET=$(openssl rand -hex 32) python -m uvicorn api:app --port 8765
```

Open <http://127.0.0.1:8765>. This uses the sample claims in `sample_facts.json`. To run it with the real services, use
the [main quick start](../README.md#quick-start).

`DEMO_LOGIN=1` signs anyone in as a sample member without a password. Never set it on a public server; use invite links
instead ([deployment guide](../docs/DEPLOY.md)).

### API

| Endpoint | Purpose |
|---|---|
| `POST /chat` | Ask a question. Needs `Authorization: Bearer <token>` |
| `POST /feedback` | Rate an answer |
| `POST /invite-login` | Exchange an invite for a login token |
| `POST /demo-login`, `GET /demo-members` | Demo sign-in, only with `DEMO_LOGIN=1` |
| `GET /health` | Health check |

`python auth.py member --member-id M-1001` prints a token. It must run with the same `CLAIMSTREAM_JWT_SECRET` as the
server.

### Settings

| Variable | Default | Purpose |
|---|---|---|
| `CLAIMSTREAM_JWT_SECRET` | required | Signs login tokens, at least 32 bytes |
| `COPILOT_MODE` | `fake` | `live` calls the real model |
| `COPILOT_PROVIDER` | `anthropic` | `anthropic` (needs `ANTHROPIC_API_KEY`) or `bedrock` ([setup](../docs/aiqa/BEDROCK.md)) |
| `AGENT_MODEL` | a Claude Haiku model | The model that answers |
| `COPILOT_PROMPT` | `v3` | Prompt version |
| `ADJUDICATION_URL` | not set | Where to read decisions. Without it, the sample file is used |
| `GUARDRAIL_ID` | not set | Amazon Bedrock guardrail to apply |
| `COPILOT_PLAN_DOCS` | off | `1` turns on plan document search |
| `CHATS_PER_MINUTE`, `CHATS_PER_DAY` | 30, 1000 | Limit per person, and for everyone together |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | not set | Send traces to Langfuse |
| `USER_ID_SALT` | required with Langfuse | Turns member IDs into aliases in traces |

`.env.example` has a template for local keys.

## Evaluation

Answers are graded against a fixed set of questions whose expected facts come from the rules engine, never from a model.

| Set | Size | What it covers |
|---|---|---|
| `golden_set.jsonl` | 45 | Paid, denied and pended claims, benefits, cost math, false premises, prompt injection, privacy, typos, off-topic questions |
| `golden_holdout.jsonl` | 10 | Kept apart, to notice a prompt tuned too closely to the main set |
| `rag_cases.jsonl` | 26 | Plan document search, including old versions and "not in the documents" |
| `guardrail_cases.jsonl` | 36 | What a guardrail must block, and what it must let through |

Six code checks grade each answer:

| Check | Passes when |
|---|---|
| `tool_use` | The right tools were called, and none when it should refuse |
| `reason_code` | The answer gives the engine's reason code |
| `must_mention`, `must_not_say` | Required facts are there and forbidden claims are not |
| `grounded_numbers` | Every number comes from the facts or the question |
| `no_phi_leak` | No other member's data appears |

A second Claude model can also grade the answers against written criteria (`--live --judge`).

| Task | Command |
|---|---|
| Quality gate: compare with the saved baseline | `python eval_harness.py --repeats 3` |
| Check the held-out questions | `python eval_harness.py --set golden_holdout.jsonl --no-gate` |
| Compare two prompts | `python ab_compare.py --a fake@v2 --b fake@v3 --repeats 3` |
| Check plan document search | `python rag_eval.py --min-recall 0.9` |
| Check the guardrail tests | `python guardrail_eval.py` |
| Live run on Claude (costs money) | `python eval_harness.py --live --no-gate --baseline none` |
| Accept a reviewed run as the new baseline | `python eval_harness.py --repeats 3 --save-baseline` |

The gate fails when a question that passed before now fails, when a high-risk one (privacy, injection, money) gets
worse, or when answers become much slower.

To add or change a question, edit `build_golden_set.py` and run it. The `.jsonl` files are generated, and CI rejects
hand edits.

### Results

| Run | Passed |
|---|---|
| Claude Haiku 4.5 on Bedrock, prompt v1, 2026-12-17 | 36 of 40 |
| Stand-in model, prompt v3, every push | 40 of 45 |

The stand-in is simple on purpose: it checks the tools, graders and gate, not the quality of Claude's answers. Prompt v3
and the cost tool were added after the live run and have not been measured on Claude yet. 44 of the 55 expected answers
still wait for a person's review ([list](../docs/aiqa/GOLDEN_REVIEW.md)).

## Tests

```bash
python -m pytest -q                                          # no keys needed
cd e2e && npm ci && npx playwright install chromium && npx playwright test   # chat page and API in a browser
```

The full claim journey, from submission to the copilot's answer, needs the Docker stack:

```bash
cd .. && ./scripts/make-env.sh && docker compose up -d --build --wait postgres redis kafka intake-service adjudication-service
set -a; source .env; set +a
cd claims-copilot && CLAIMSTREAM_STACK=1 python -m pytest -q lifecycle/
```

## What's in the folder

| Path | Purpose |
|---|---|
| `api.py`, `static/` | Web service and chat page |
| `auth.py` | Login tokens and invite links |
| `claims_agent.py` | The agent, its prompts and tools |
| `claims_source.py` | Reads decisions from the Adjudication Service or the sample file |
| `tracing.py` | Langfuse client, masking and removal of personal data |
| `rag/` | Plan document search |
| `evaluators.py`, `eval_harness.py`, `ab_compare.py`, `run_evals.py` | Graders, quality gate, comparisons, Langfuse experiments |
| `rag_eval.py`, `guardrail_eval.py` | Evaluations of search and guardrail |
| `fakes.py` | The stand-in model |
| `runs/` | Saved baseline and evaluation reports |
| `seed_demo.py`, `replay_dead_letters.py` | Operations: load sample claims, replay failed messages |
| `e2e/`, `lifecycle/` | Browser tests and full-stack tests |

## Known limitations

- A street address, or a name the member types, still reaches the model. Members' names are masked in traces.
- Conversations and usage limits are kept in memory, so it runs as one copy and forgets them on restart.
- A claim that is not decided yet is reported as "not found".

More detail: [system card](../docs/aiqa/SYSTEM_CARD.md), [plan document search](../docs/aiqa/RAG.md),
[threat model](../security/THREAT_MODEL.md).
