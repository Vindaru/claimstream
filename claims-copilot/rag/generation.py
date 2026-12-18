"""Generation: answer the question from the retrieved chunks only, with citations.

The prompt numbers each chunk [1], [2], ... and tells the model to answer only from them, cite the number for every
fact, and say it could not find the answer when the chunks don't hold it. That last rule is what stops the model
from filling gaps with general knowledge about "typical" insurance plans: the most common RAG failure in practice.

  * FakeGenerator: extractive, no model ($0): returns the sentence from the retrieved chunks that shares the most
    words with the question. It shows the harness works; its scores are never the model's. With temperature > 0 it
    samples among candidate sentences instead of always taking the best one, which imitates how sampling works.
  * BedrockGenerator: Claude on Amazon Bedrock (Converse API), reporting the real input/output token counts.
"""
import math
import os
import random
import re

from rag.chunking import count_tokens

NOT_FOUND = "I couldn't find that in the plan documents."

SYSTEM = f"""You answer member questions about the ClaimStream Health Gold PPO plan using ONLY the numbered sources.
Rules:
1. Every fact must come from the sources. Put the source number after it, like [2].
2. If the sources do not contain the answer, reply exactly: "{NOT_FOUND}" Do not use general knowledge.
3. If sources disagree because of plan years, say which year each applies to.
4. Two to four sentences. No medical advice."""


def build_prompt(question, chunks):
    sources = "\n\n".join(f"[{i}] ({c.doc}) {c.text}" for i, c in enumerate(chunks, 1))
    return f"Sources:\n{sources}\n\nQuestion: {question}"


class FakeGenerator:
    """temperature 0: always the best-matching sentence. temperature > 0: pick a sentence at random, weighted by
    exp(score / temperature), the same softmax-with-temperature a language model applies to its next-token scores."""

    def __init__(self, temperature: float = 0.0, seed: int | None = None):
        self.temperature, self.rng = temperature, random.Random(seed)
        self.name = "fake-extractive" + (f" t={temperature}" if temperature else "")

    def answer(self, question, chunks):
        q = set(re.findall(r"[a-z0-9$]+", question.lower()))
        candidates = []  # (score, sentence); need at least 2 shared words, else "not found"
        for i, c in enumerate(chunks, 1):
            for sentence in re.split(r"(?<=[.!?])\s+|\n", c.text):
                if " > " in sentence:  # the "Title > Heading" prefix is a label, not an answer
                    continue
                score = len(q & set(re.findall(r"[a-z0-9$]+", sentence.lower())))
                if score > 1:
                    candidates.append((score, f"{sentence.strip()} [{i}]"))
        best = None
        if candidates and self.temperature <= 0:
            best = max(candidates, key=lambda sc: sc[0])[1]  # first of the best, like greedy decoding
        elif candidates:
            top = max(s for s, _ in candidates)
            weights = [math.exp((s - top) / self.temperature) for s, _ in candidates]
            best = self.rng.choices([t for _, t in candidates], weights=weights)[0]
        prompt = SYSTEM + build_prompt(question, chunks)
        text = best or NOT_FOUND
        return {"answer": text, "input_tokens": count_tokens(prompt), "output_tokens": count_tokens(text)}


class BedrockGenerator:
    def __init__(self, model_id=None, region=None, client=None, temperature: float = 0.0):
        self.model_id = model_id or os.getenv("AGENT_MODEL", "us.anthropic.claude-haiku-4-5-20251001-v1:0")
        self.temperature = temperature
        self.name = f"bedrock:{self.model_id}" + (f" t={temperature}" if temperature else "")
        if client is None:
            import boto3
            from botocore.config import Config
            client = boto3.client("bedrock-runtime", region_name=region or os.getenv("AWS_REGION", "us-east-1"),
                                  config=Config(retries={"max_attempts": 10, "mode": "adaptive"}))
        self.client = client

    def answer(self, question, chunks):
        response = self.client.converse(
            modelId=self.model_id, system=[{"text": SYSTEM}],
            messages=[{"role": "user", "content": [{"text": build_prompt(question, chunks)}]}],
            inferenceConfig={"maxTokens": 400, "temperature": self.temperature})
        text = "".join(b.get("text", "") for b in response["output"]["message"]["content"])
        usage = response.get("usage", {})
        return {"answer": text.strip(), "input_tokens": usage.get("inputTokens", 0),
                "output_tokens": usage.get("outputTokens", 0)}
