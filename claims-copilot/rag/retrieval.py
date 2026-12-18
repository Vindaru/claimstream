"""Retrieval: given a question, return the k chunks most likely to hold the answer.

Two backends with the same interface, so one eval set measures both:
  * BM25Retriever: keyword scoring in pure Python (no model, no network, $0). Strong on exact terms such as
    "PRIOR_AUTH_REQUIRED" or "Tier 4", weak on paraphrases ("how long do I have to complain").
  * KnowledgeBaseRetriever: an Amazon Bedrock Knowledge Base. AWS chunks the documents in S3, embeds them with an
    embedding model (Titan Text Embeddings V2) and searches by meaning (vector similarity) through the Retrieve API.
"""
import math
import os
import re
from collections import Counter
from pathlib import PurePosixPath

from rag.chunking import Chunk

_STOP = set("a an the of to for in on and or is are be my i me do does what how when if it can with by at".split())


def _terms(text):
    return [t for t in re.findall(r"[a-z0-9_$]+", text.lower()) if t not in _STOP]


class BM25Retriever:
    name = "bm25"

    def __init__(self, chunks: list[Chunk], k1: float = 1.5, b: float = 0.75):
        self.chunks, self.k1, self.b = chunks, k1, b
        self.tf = [Counter(_terms(c.text)) for c in chunks]
        self.lengths = [sum(tf.values()) for tf in self.tf]
        self.avg = sum(self.lengths) / max(1, len(self.lengths))
        df = Counter(t for tf in self.tf for t in tf)
        n = len(chunks)
        self.idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    def retrieve(self, question: str, k: int = 3) -> list[Chunk]:
        q = _terms(question)
        scored = []
        for i, tf in enumerate(self.tf):
            s = 0.0
            for t in q:
                if t in tf:
                    f = tf[t]
                    s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * self.lengths[i] / self.avg))
            scored.append((s, i))
        scored.sort(key=lambda x: (-x[0], x[1]))
        return [self.chunks[i] for s, i in scored[:k] if s > 0]


class KnowledgeBaseRetriever:
    """Amazon Bedrock Knowledge Base through bedrock-agent-runtime Retrieve (needs bedrock:Retrieve)."""

    def __init__(self, kb_id: str | None = None, region: str | None = None, client=None):
        self.kb_id = kb_id or os.environ["PLAN_DOCS_KB_ID"]
        self.name = f"kb:{self.kb_id}"
        if client is None:
            import boto3
            from botocore.config import Config
            client = boto3.client("bedrock-agent-runtime", region_name=region or os.getenv("AWS_REGION", "us-east-1"),
                                  config=Config(retries={"max_attempts": 10, "mode": "adaptive"}))
        self.client = client

    def retrieve(self, question: str, k: int = 3) -> list[Chunk]:
        response = self.client.retrieve(
            knowledgeBaseId=self.kb_id, retrievalQuery={"text": question},
            retrievalConfiguration={"vectorSearchConfiguration": {"numberOfResults": k}})
        chunks = []
        for rank, r in enumerate(response.get("retrievalResults", [])):
            uri = r.get("location", {}).get("s3Location", {}).get("uri", "unknown")
            doc = PurePosixPath(uri).name
            chunks.append(Chunk(id=f"{doc}#kb{rank}", doc=doc, heading="", text=r["content"]["text"]))
        return chunks
