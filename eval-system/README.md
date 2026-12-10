# eval-system: one evaluation controller for ClaimStream

Scores every agent step and every final answer of the claims AI, on every run.
Local first and $0: local S3 and Kafka in Docker, a deterministic fake LLM, no paid calls.

![dashboard](docs/dashboard.png)

```
claim ─► Kafka claims.submitted ─► crew: Intake → Policy (RAG over S3 docs) → Decision → Explain
                                        │ trace of every step (input, output, ms, tool calls)
                                        ▼
                       Kafka claims.decided ─► controller ─► 7 checks per claim ─► report card
                                                                  │
                                         runs/v1.json, v2.json ◄──┤
                                         compare → dashboard → CI gate
```

## Run it (Mac)

```bash
cd eval-system
conda deactivate                       # if conda is on
uv venv --python 3.12 .venv && source .venv/bin/activate
uv pip install -r requirements-dev.txt
python -m pytest -q                    # 73 tests (+1 Kafka test when KAFKA_BOOTSTRAP is set)
ruff check . && mypy                   # lint and types, as in CI
python -m pytest -q --cov              # coverage (CI floor: 80%)
```

## The main commands

```bash
python -m evalsys.controller --run-id v1                                   # report card for every check
python -m evalsys.controller --run-id v2 --model fake-llm-v2 --compare-to v1  # catch v2's regressions
python -m evalsys.gate --baseline v1                                       # exit 0 = pass, 1 = blocked
python -m evalsys.dashboard --runs v1 v2 && open reports/dashboard.html
```

The report shows a 95% confidence interval per check (30/30 means "at least ~89%"). The gate blocks
on any new failure of a safety check (decision, made-up codes, tool calls) and on any other drop
whose paired-bootstrap interval is entirely below zero; smaller drops are warnings.

Add `--save` to the controller to store a run in `runs/<run-id>.json`. `runs/v1.json` is the
baseline the CI gate compares against.

## Retrieval metrics

```bash
python -m evalsys.retrieval_eval      # recall@1/@3, MRR, abstention, threshold sweep -> reports/retrieval.md
```

40 questions in `data/retrieval_questions.jsonl` (paraphrases, shorthand, code lookups, and 10 that no
policy answers). Tests hold the floors: recall@1 >= 95%, abstention 100%.

## With Kafka and local S3 in Docker

```bash
docker compose -f infra/docker-compose.yml up -d --build   # S3 :5000, Kafka :9094, crew-worker
export KAFKA_BOOTSTRAP=localhost:9094
python -m evalsys.stream submit --run-id k1                # 30 claims -> claims.submitted
python -m evalsys.controller --run-id k1 --source kafka    # scores what the worker put on claims.decided
KAFKA_BOOTSTRAP=localhost:9094 python -m pytest -q         # includes the real Kafka round trip
docker compose -f infra/docker-compose.yml down
```

Policy docs from local S3 instead of the folder:

```bash
export AWS_ENDPOINT_URL=http://localhost:5000 AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_DEFAULT_REGION=us-east-1
python -m evalsys.load_docs                                # uploaded 3 docs: POL-001, POL-002, POL-003
EVAL_DOC_STORE=s3 python -m evalsys.retriever "MRI, no prior auth"
```

## Pieces

| Step | File | What it does |
|---|---|---|
| 1 | `evalsys/scorecard.py` | `Result` (one check on one case) and `Scorecard` (one run) |
| 2 | `evalsys/doc_store.py`, `load_docs.py`, `docs/policies/` | 3 Silver PPO policies, read from a folder or S3 |
| 3 | `evalsys/retriever.py` | BM25 search: "MRI, no prior auth" → POL-002 |
| 4 | `evalsys/crew.py`, `fake_llm.py`, `data/claims.jsonl` | 4 agents with a per-step trace; 30 golden claims (`note` says why each exists) |
| 5 | `evalsys/checks.py` | 7 named checks, each tied to an agent step |
| 6 | `evalsys/controller.py`, `apps.py` | one command: every app, every case, every check |
| 7 | `evalsys/bus.py`, `stream.py`, `Dockerfile`, `infra/` | claims through Kafka topics; crew as a container |
| 8 | `evalsys/history.py`, `runs/` | saved runs, v1 vs v2 compare; `fake-llm-v2` has planted regressions |
| 9 | `evalsys/dashboard.py`, `gate.py`, `../.github/workflows/eval-gate.yml` | HTML dashboard; CI gate with real Kafka |
| 10 | `docs/AWS_PLAN.md`, `docs/INTERVIEW.md` | AWS plan and cost (not deployed); teach-back |

## Plugging in a real or fine-tuned model
Write a class with the four `FakeLLM` methods (`extract`, `write_query`, `decide`, `explain`) and add
it to `MODELS` in `evalsys/apps.py`. Then `--model <name>`: same cases, same checks, same report.
Real models cost money: add a spending cap before running one.
