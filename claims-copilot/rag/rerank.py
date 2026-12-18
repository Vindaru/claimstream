"""Re-ranking: retrieve wide and cheap, then re-score the candidates with a slower, more careful model.

Why: a first-stage retriever (BM25 or vector search) scores the question and each chunk separately, so it is fast
enough to search millions of chunks but blunt. "How long do I have to fight a denied claim?" shares almost no words
with the appeals paragraph, and an embedding of "covered" sits right next to "not covered". A cross-encoder reads the
question and one chunk together and scores how well that chunk answers that question. Too slow to run on every
chunk, cheap enough on 10 candidates. So the pattern is: retrieve top 10 (recall), re-rank, keep top 3 (precision).

  * LexicalReranker: offline stand-in ($0, no model). Scores each (question, chunk) pair on exact-term overlap,
    matching word pairs, terms in the section heading, and plan-year agreement. It shows the pipeline and the eval
    work; it is not a cross-encoder and cannot understand paraphrases.
  * BedrockReranker: a real reranking model through the Bedrock Rerank API (bedrock-agent-runtime). Amazon Rerank 1.0
    runs in us-west-2, ca-central-1, eu-central-1 and ap-northeast-1; Cohere Rerank 3.5 also in us-east-1. Neither
    runs in us-east-2, so this client defaults to us-west-2 even when the rest of the app runs elsewhere.

How to test it: recall@3 and MRR with and without re-ranking, on the same candidates (rag_eval.py --rerank-compare).
The re-ranker can only reorder what the first stage found, so recall@10 of the first stage is its ceiling.
"""
import math
import os
import re

from rag.chunking import Chunk
from rag.retrieval import _terms

_YEAR = re.compile(r"\b20\d\d\b")


class LexicalReranker:
    name = "lexical"

    def __init__(self, chunks: list[Chunk]):
        df = {}
        for c in chunks:
            for t in set(_terms(c.text)):
                df[t] = df.get(t, 0) + 1
        n = max(1, len(chunks))
        self.idf = {t: math.log(1 + n / d) for t, d in df.items()}
        self.default_idf = math.log(1 + n)

    def score(self, question: str, chunk: Chunk) -> float:
        q = _terms(question)
        if not q:
            return 0.0
        first, _, body = chunk.text.partition("\n")
        head, body_terms = set(_terms(first)), set(_terms(body or first))
        s = 0.0
        for t in set(q):
            w = self.idf.get(t, self.default_idf)
            s += w * (2.0 if t in head else 0.0) + w * (1.0 if t in body_terms else 0.0)
        text = " ".join(_terms(chunk.text))
        s += 1.5 * sum(1 for a, b in zip(q, q[1:]) if f"{a} {b}" in text)  # word pairs in order
        s += 2.0 * len(set(q) & body_terms) / len(set(q))  # coverage of the question
        q_years, c_years = set(_YEAR.findall(question)), set(_YEAR.findall(chunk.text))
        if q_years and c_years:
            s += 2.0 if q_years & c_years else -2.0  # 2027 amendment when the member asked about 2026
        return s

    def rerank(self, question: str, chunks: list[Chunk], k: int) -> list[Chunk]:
        ranked = sorted(enumerate(chunks), key=lambda ic: (-self.score(question, ic[1]), ic[0]))
        return [c for _, c in ranked[:k]]


class BedrockReranker:
    """A reranking model on Amazon Bedrock (needs bedrock:Rerank and bedrock:InvokeModel on the model)."""

    def __init__(self, model_id: str | None = None, region: str | None = None, client=None):
        self.region = region or os.getenv("RERANK_REGION", "us-west-2")
        self.model_id = model_id or os.getenv("RERANK_MODEL", "amazon.rerank-v1:0")
        self.model_arn = f"arn:aws:bedrock:{self.region}::foundation-model/{self.model_id}"
        self.name = f"bedrock:{self.model_id}"
        if client is None:
            import boto3
            from botocore.config import Config
            client = boto3.client("bedrock-agent-runtime", region_name=self.region,
                                  config=Config(retries={"max_attempts": 10, "mode": "adaptive"}))
        self.client = client

    def rerank(self, question: str, chunks: list[Chunk], k: int) -> list[Chunk]:
        if not chunks:
            return []
        response = self.client.rerank(
            queries=[{"type": "TEXT", "textQuery": {"text": question}}],
            sources=[{"type": "INLINE", "inlineDocumentSource": {"type": "TEXT", "textDocument": {"text": c.text}}}
                     for c in chunks],
            rerankingConfiguration={"type": "BEDROCK_RERANKING_MODEL", "bedrockRerankingConfiguration": {
                "numberOfResults": min(k, len(chunks)), "modelConfiguration": {"modelArn": self.model_arn}}})
        ranked = sorted(response["results"], key=lambda r: -r["relevanceScore"])
        return [chunks[r["index"]] for r in ranked[:k]]


class RerankingRetriever:
    """First stage retrieves `candidates` chunks, the re-ranker keeps the best k. Same interface as a retriever."""

    def __init__(self, base, reranker, candidates: int = 10):
        self.base, self.reranker, self.candidates = base, reranker, candidates
        self.name = f"{base.name}+rerank:{reranker.name}@{candidates}"

    def retrieve(self, question: str, k: int = 3) -> list[Chunk]:
        return self.reranker.rerank(question, self.base.retrieve(question, max(k, self.candidates)), k)
