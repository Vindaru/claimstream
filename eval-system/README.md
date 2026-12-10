# eval-system: one evaluation controller for ClaimStream

Scores every agent step and every final answer of the claims AI, on every run.
Local first and $0: local S3 (moto) in Docker, fake LLMs, no paid calls.

```
policy docs (folder or S3 "claims-policy-docs")
        │
   Retriever (BM25)  ── "MRI, no prior auth" → POL-002
        │
   claims crew (Step 4) → checks (Step 5) → Scorecard (Step 1) → dashboard / CI gate
```

## Run it (Mac)

```bash
cd eval-system
conda deactivate                       # if conda is on
uv venv --python 3.12 .venv && source .venv/bin/activate
uv pip install -r requirements.txt
python -m pytest -q                    # 11 tests, no network, no Docker
```

## Local S3 (Step 2)

```bash
docker compose -f infra/docker-compose.yml up -d      # local S3 on :5000
export AWS_ENDPOINT_URL=http://localhost:5000 AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_DEFAULT_REGION=us-east-1
python -m evalsys.load_docs                           # uploaded 3 docs: POL-001, POL-002, POL-003
EVAL_DOC_STORE=s3 python -m evalsys.retriever "MRI, no prior auth"
docker compose -f infra/docker-compose.yml down
```

## Retriever (Step 3)

```bash
python -m evalsys.retriever "MRI, no prior auth"       # POL-002 first
python -m evalsys.retriever "22nd PT visit this year"  # POL-003 first
```

## Steps

| # | Step | Status |
|---|---|---|
| 1 | Report card: `Result` + `Scorecard` | done |
| 2 | Policy docs in S3: `doc_store.py`, `load_docs.py`, 3 Silver PPO policies | done |
| 3 | RAG retriever over the docs | done |
| 4 | Multi-agent claims crew (intake, policy, decision, explain), fake LLM | next |
| 5 | Checks library | |
| 6 | Controller: one command runs every app and every check | |
| 7 | Kafka: claims flow through topics | |
| 8 | Run history (v1 vs v2) | |
| 9 | HTML dashboard + GitHub Actions gate | |
| 10 | AWS deploy (only with a measured cost and an OK) | |
