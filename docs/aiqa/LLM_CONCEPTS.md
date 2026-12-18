# LLM concepts, hands-on: re-ranking, cosine traps, temperature, tokens and prompt caching

Personal project. Each concept below has a script that measures it on the ClaimStream plan documents, an offline
version that runs in CI for $0, and a Bedrock version for real numbers. Offline numbers come from stand-ins (a
lexical re-ranker, a bag-of-words embedder, a fake sampler) and are labelled as such: they show the method, not
what a model does.

| Concept | Script | What it measures | Offline result (2026-12-18) |
|---|---|---|---|
| Re-ranking | `rag_eval.py --rerank-compare` | recall@3 and MRR with vs without a re-ranker on the same top 10 | BM25 alone: recall@3 94%, MRR 0.90. Lexical re-ranker: 91%, 0.79 (worse) |
| Cosine similarity traps | `cosine_traps.py` | 11 pairs where vector closeness and meaning disagree | bag-of-words: 5 traps, 4 misses |
| Temperature | `temperature_check.py` | the same 6 questions 5 times at temperature 0 and 1 | fake sampler: t=0 100% consistent, t=1 70% consistent, 4 flaky |
| Tokens | `token_cost_check.py count` | the chars/4 estimate vs the real tokenizer (CountTokens); language and id costs | needs Bedrock |
| Prompt caching | `token_cost_check.py cache` | cache write/read tokens when all documents are in a cached prefix | needs Bedrock |

## Re-ranking (`rag/rerank.py`)

First-stage retrieval (BM25 or vector search) scores the question and each chunk separately: fast, blunt. A
re-ranker (cross-encoder) reads the question and one chunk together and scores the pair. Too slow for every chunk,
fine for 10. So: retrieve top 10 for recall, re-rank, keep top 3 for precision and tokens.

How it is tested: the same first stage with and without the re-ranker, plus the first stage's recall@10 as the
ceiling (a re-ranker can only reorder what it was given).

```
| Setting                             | k  | recall@k | MRR  | context tokens |
| first stage only (BM25 heading/400) | 3  | 94%      | 0.90 | 307            |
| first stage top 10 (ceiling)        | 10 | 100%     | 0.91 | 790            |
| top 10 re-ranked by lexical         | 3  | 91%      | 0.79 | 313            |
```

The offline lexical re-ranker made retrieval worse (lookup-02 dropped from rank 1 to 3, paraphrase-01 fell out
of the top 3). It is a word-overlap heuristic, not a model, and it cannot match "fight a denied claim" to "appeal".
That is the point of measuring: a re-ranker is not better by default. The real test is a reranking model:

```bash
python rag_eval.py --rerank-compare --rerank bedrock                               # Amazon Rerank 1.0, us-west-2
python rag_eval.py --rerank-compare --rerank bedrock --rerank-model cohere.rerank-v3-5:0 --rerank-region us-east-1
```
Rerank models are not offered in us-east-2 (Amazon Rerank 1.0: us-west-2, ca-central-1, eu-central-1,
ap-northeast-1; Cohere Rerank 3.5 also us-east-1), so the re-ranker has its own region setting. Enable model
access for the rerank model in that region first.

## Cosine similarity traps (`rag/embeddings.py`, `cosine_traps.py`, `cosine_traps.jsonl`)

Vector search returns chunks whose embedding is closest (cosine similarity) to the question's. Cosine measures
shared topic, not truth. Two kinds of failure:
- **TRAP**: different meaning, close vectors. "covered" vs "not covered", 2026 vs 2027, approved vs denied, another
  member's claim that differs only in an id.
- **MISS**: same meaning, distant vectors. "fight a denied claim" vs "file an appeal".

Mitigations, each with a test: metadata filters (plan year, member id) applied before similarity; exceptions kept
in the same chunk as the rule (heading chunking); a re-ranker; and eval cases for each trap (`rag_cases.jsonl`
distractor, versioned and exception categories).

```bash
python cosine_traps.py                     # bag-of-words, $0
python cosine_traps.py --embedder titan    # Titan Text Embeddings V2 (the Knowledge Base's model)
```
The threshold (0.5 for bag-of-words, 0.7 for Titan) is a chosen cut-off for "close", not a property of the model.

## Temperature (`temperature_check.py`)

Temperature reshapes the next-token probabilities: 0 picks the most likely token (repeatable), higher spreads the
choice (variety). Factual answers and tests use 0. Hosted models are not guaranteed identical even at 0, which is
why the golden-set harness repeats each case 3 times and reports flaky cases.

```bash
python temperature_check.py                                          # fake sampler, $0
python temperature_check.py --generator bedrock --repeats 5          # Claude: 6 questions x 5 runs x 2 temperatures
```

## Tokens (`token_cost_check.py count`)

Billing and context limits are in tokens. The offline harness estimates 4 characters per token; this compares the
estimate with the model's tokenizer through the free CountTokens API (falling back to a 1-token Converse call if
the model or region does not offer it). It also shows tokenizer cost bias: the same sentence in Spanish or Hindi,
and strings of ids, dates and amounts, cost more tokens than plain English.

## Prompt caching (`token_cost_check.py cache`)

When every request starts with the same long prefix, Bedrock can cache it: the first call writes the cache
(`cacheWriteInputTokens`), later calls read it at a discount (`cacheReadInputTokens`). The prefix must reach the
model's minimum per cache checkpoint: 4,096 tokens on Claude Haiku 4.5. Our six documents are about 2,200 tokens,
so `--copies 2` stands in for a larger document set.

```bash
python token_cost_check.py cache --calls 3              # expect cache write/read 0: prefix below the minimum
python token_cost_check.py cache --calls 3 --copies 2   # call 1 writes the cache, calls 2-3 read it
```
The comparison it supports: RAG sends about 300 context tokens per question; "all documents in every prompt"
sends thousands, which caching makes cheaper but not free, and which stops scaling once the documents outgrow the
context window.

IAM: see the `RerankEmbedAndCountTokens` and `RerankApi` statements in [BEDROCK.md](BEDROCK.md).
