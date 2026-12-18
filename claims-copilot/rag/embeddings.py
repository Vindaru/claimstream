"""Embeddings and cosine similarity: how vector search decides two texts are "close".

An embedding model turns a text into a list of numbers (a vector). Cosine similarity measures the angle between two
vectors: 1.0 = pointing the same way ("same meaning"), 0 = unrelated. Vector search returns the chunks whose
vectors are closest to the question's vector.

The traps (cosine_traps.py measures them): cosine measures topic overlap, not truth. "Acupuncture is covered" and
"Acupuncture is not covered" share almost every word and topic, so they score close to 1.0 even though they mean
the opposite. Same for 2026 vs 2027, approved vs denied, and two members' claims that differ only in an id. The
reverse also happens: a paraphrase ("fight a denied claim" vs "file an appeal") can score low with a weak embedder.

  * BagOfWordsEmbedder: TF-IDF word counts, offline ($0). Shows the traps in their plainest form.
  * TitanEmbedder: Amazon Titan Text Embeddings V2 on Bedrock (the model a Bedrock Knowledge Base uses).
"""
import json
import math
import os
from collections import Counter

from rag.chunking import load_docs
from rag.retrieval import _terms


def cosine(a, b):
    if isinstance(a, dict):  # sparse vectors
        dot = sum(v * b.get(t, 0.0) for t, v in a.items())
        na, nb = math.sqrt(sum(v * v for v in a.values())), math.sqrt(sum(v * v for v in b.values()))
    else:
        dot = sum(x * y for x, y in zip(a, b))
        na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


class BagOfWordsEmbedder:
    name = "bag-of-words (TF-IDF)"

    def __init__(self):
        docs = [p for text in load_docs().values() for p in text.split("\n\n")]
        df = Counter(t for p in docs for t in set(_terms(p)))
        self.idf = {t: math.log(1 + len(docs) / d) for t, d in df.items()}
        self.default_idf = math.log(1 + len(docs))

    def embed(self, text):
        tf = Counter(_terms(text.replace("not ", "not_ ")))  # keep "not" (the stop list would drop nothing else)
        return {t: n * self.idf.get(t, self.default_idf) for t, n in tf.items()}


class TitanEmbedder:
    def __init__(self, model_id=None, region=None, dimensions=512, client=None):
        self.model_id = model_id or os.getenv("EMBED_MODEL", "amazon.titan-embed-text-v2:0")
        self.dimensions, self.name = dimensions, f"bedrock:{self.model_id}"
        if client is None:
            import boto3
            client = boto3.client("bedrock-runtime", region_name=region or os.getenv("AWS_REGION", "us-east-1"))
        self.client = client

    def embed(self, text):
        body = json.dumps({"inputText": text, "dimensions": self.dimensions, "normalize": True})
        response = self.client.invoke_model(modelId=self.model_id, body=body)
        return json.loads(response["body"].read())["embedding"]
