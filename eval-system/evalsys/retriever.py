"""Step 3. RAG retriever: "which policy doc answers this question?"

Plain keyword search (BM25, the scoring most search engines started with), no embeddings and no
LLM, so it is free, fast and gives the same answer every time. It reads docs through a DocStore,
so the same code searches the local folder or the S3 bucket.

    "MRI, no prior auth"  ->  POL-002 (score 7.3, the next best scores 0)
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

from evalsys.doc_store import DocStore

STOPWORDS = {"a", "an", "the", "is", "are", "for", "of", "to", "in", "on", "and", "or", "no",
             "not", "with", "without", "this", "that", "be", "by", "after", "before", "per", "was"}

# Claims shorthand -> the words the policy docs use. Keeps search working on real-world phrasing.
SYNONYMS = {
    "auth": ["authorization"], "preauth": ["prior", "authorization"], "precert": ["authorization"],
    "er": ["emergency"], "pt": ["physical", "therapy"], "ct": ["imaging"], "mri": ["imaging"],
}


def tokenize(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+(?:-[0-9]+)?", text.lower())
    return [w for w in words if w not in STOPWORDS]


def expand(tokens: list[str]) -> list[str]:
    out = list(tokens)
    for t in tokens:
        out.extend(SYNONYMS.get(t, []))
    return out


@dataclass(frozen=True)
class Hit:
    doc_id: str
    score: float
    title: str      # first line of the doc, so a person can see what was found


class Retriever:
    def __init__(self, store: DocStore, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.texts = {doc_id: store.read(doc_id) for doc_id in store.list_ids()}
        self.terms = {d: Counter(tokenize(t)) for d, t in self.texts.items()}
        self.avg_len = sum(sum(c.values()) for c in self.terms.values()) / max(len(self.terms), 1)
        n = len(self.terms)
        df = Counter(term for c in self.terms.values() for term in c)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def _bm25(self, doc_id: str, query: list[str]) -> float:
        tf, length = self.terms[doc_id], sum(self.terms[doc_id].values())
        score = 0.0
        for q in set(query):
            if q in tf:
                f = tf[q]
                score += self.idf[q] * f * (self.k1 + 1) / (
                    f + self.k1 * (1 - self.b + self.b * length / self.avg_len))
        return score

    def search(self, question: str, top_k: int = 3) -> list[Hit]:
        query = expand(tokenize(question))
        hits = [Hit(d, round(self._bm25(d, query), 3), self.texts[d].splitlines()[0].lstrip("# "))
                for d in self.texts]
        hits = [h for h in hits if h.score > 0]
        return sorted(hits, key=lambda h: h.score, reverse=True)[:top_k]


if __name__ == "__main__":
    import sys

    from evalsys.doc_store import get_doc_store

    question = " ".join(sys.argv[1:]) or "MRI, no prior auth"
    for hit in Retriever(get_doc_store()).search(question):
        print(f"{hit.doc_id}  score={hit.score:<6}  {hit.title}")
