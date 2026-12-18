# Plan-documents RAG: design, evals and the AWS Knowledge Base setup

The copilot answers claim questions from the rules engine's facts (tools). Members also ask *plan* questions
("do copays count toward my deductible?", "how long do I have to appeal?"). Those answers live in documents, so
they need retrieval-augmented generation (RAG): find the right passages, then have the model answer from them only.

All six documents in `claims-copilot/rag/docs/` are synthetic and describe an invented plan. They were written
with the traps real plan documents have:

| Trap | Where | What a good RAG must do |
|---|---|---|
| Two plan years | 2026 benefits vs 2027 amendment | Answer for the right year, or say both |
| Near-duplicate facts | 80% in network vs 60% out of network; 72 hours in three documents | Pick the one the question means |
| Tables | copays, drug tiers, appeal deadlines | Keep the row with its header |
| Exceptions | "copays do not count toward the deductible"; "the provider cannot bill you" | Not lose the "not" |
| Facts across sections | how to appeal + how long it takes | Retrieve both |
| Not in the documents | dental, Silver plan, pharmacy phone | Say "not found", never borrow a nearby number |

## Pipeline

```
documents ─▶ chunking ─▶ index (BM25 locally, or embeddings in a Bedrock Knowledge Base)
question  ─▶ retrieve top k chunks ─▶ prompt: numbered sources + rules ─▶ Claude ─▶ answer with [n] citations
```

- `rag/chunking.py`: `heading` (one chunk per section, prefixed "Title > Heading", tables kept whole) or
  `fixed` (N-token windows with overlap). Token counts are estimated at 4 characters per token.
- `rag/retrieval.py`: `BM25Retriever` (keyword, offline, $0) and `KnowledgeBaseRetriever` (Bedrock Retrieve API).
- `rag/generation.py`: the grounded prompt (cite every fact, "I couldn't find that in the plan documents" when
  the sources don't say), `BedrockGenerator` (Converse, real token usage) and an extractive fake for CI.
- Copilot: `search_plan_documents` tool, behind `COPILOT_PLAN_DOCS=1` so it can be A/B tested before it is on.

## How it is tested (`rag_eval.py`, 26 cases in `rag_cases.jsonl`)

Each case lists *evidence phrases*, the exact text that must be retrieved. Because evidence is text, not a chunk
id, the same cases score any chunking and the Knowledge Base too.

- Retrieval: hit@k, recall@k, MRR, context tokens per question.
- Answer: correct (must mention / must not say / refuses when not in docs), grounded (no number that isn't in the
  retrieved text), cited (valid [n] references), input/output tokens.
- CI runs the offline version and fails if recall@3 of the default setting drops below 90%.

## Chunking sweep (BM25, measured 2026-12-18, `python rag_eval.py --sweep`)

| Setting | recall@1 | recall@3 | context tokens/question at k=3 |
|---|---|---|---|
| fixed 80 tokens | 46% | 70% | 221 |
| fixed 150 tokens | 70% | 96% | 409 |
| fixed 300 tokens | 83% | 100% | 767 |
| heading, max 150 | 76% | 89% | 273 |
| heading, max 400 (default) | 80% | 94% | 307 |

Small fixed windows lose the context around a fact; big windows find everything but send 2.5x the tokens per
question. Heading-based chunks get most of the recall at the lowest cost, which is why they are the default.
These are keyword-retrieval numbers on a small corpus; the Knowledge Base run measures embeddings.

## Running it on AWS (Bedrock Knowledge Base)

Cost: the documents are about 2,000 tokens, so embedding them costs a fraction of a cent. **Choose Amazon S3
Vectors as the vector store.** OpenSearch Serverless has a minimum charge that runs even when idle.

1. Upload the documents (CloudShell, from `claims-copilot`):
   ```bash
   BUCKET=claimstream-plan-docs-$(aws sts get-caller-identity --query Account --output text)
   aws s3 mb s3://$BUCKET --region us-east-2
   aws s3 cp rag/docs/ s3://$BUCKET/plan-docs/ --recursive
   ```
2. Bedrock console → Knowledge Bases → Create → Knowledge Base with vector store.
   - Data source: Amazon S3, `s3://<bucket>/plan-docs/`.
   - Chunking: start with **Fixed-size, 300 tokens, 20% overlap**. Later, make a second data source or KB with
     **Hierarchical** or **Semantic** chunking and compare them with the same eval.
   - Embeddings model: **Titan Text Embeddings V2**.
   - Vector store: **Quick create, Amazon S3 Vectors**.
3. Create, then **Sync** the data source. Use "Test knowledge base" in the console to try a question by hand.
4. Copy the Knowledge Base ID and run the eval:
   ```bash
   export AWS_REGION=us-east-2
   python rag_eval.py --retriever kb --kb-id <KB_ID> --generator none            # retrieval only, ~$0
   python rag_eval.py --retriever kb --kb-id <KB_ID> --generator bedrock --model us.anthropic.claude-haiku-4-5-20251001-v1:0
   ```
5. Copilot with the Knowledge Base: `COPILOT_PLAN_DOCS=1 PLAN_DOCS_KB_ID=<KB_ID>`.

The IAM role that runs this needs `bedrock:Retrieve` on the knowledge base
(`arn:aws:bedrock:<region>:<account>:knowledge-base/<KB_ID>`), in addition to the invoke permissions in BEDROCK.md.

Next steps measured in [LLM_CONCEPTS.md](LLM_CONCEPTS.md): re-ranking, cosine similarity traps, temperature,
real token counts and prompt caching.
