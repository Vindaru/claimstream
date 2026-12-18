"""Tokens and prompt caching: what a request really costs.

1. count: our offline estimate (characters / 4) against the model's real tokenizer, through the Bedrock CountTokens
   API (free). Also shows tokenizer cost bias: the same sentence in Spanish or Hindi costs more tokens than in
   English, and ids, dates and dollar amounts cost more than plain words. Cost and context limits are in tokens,
   so a budget built on the estimate can be off.

2. cache: prompt caching. If every request starts with the same long prefix (system prompt, all plan documents,
   tool definitions), Bedrock can cache that prefix: the first call writes it (cacheWriteInputTokens, billed a bit
   above the normal input rate), later calls within the TTL read it (cacheReadInputTokens, billed at a steep
   discount) and run faster. The prefix must be at least the model's minimum per checkpoint (4,096 tokens on
   Claude Haiku 4.5, per the Bedrock prompt caching docs); below it, nothing is cached and the usage fields stay 0.
   This compares "put all the documents in every prompt, cached" with RAG's ~300 context tokens per question.

  python token_cost_check.py count                      # needs Bedrock (CountTokens is free)
  python token_cost_check.py cache --calls 3             # 3 Converse calls with a cache point (cents)
  python token_cost_check.py cache --calls 3 --copies 2  # prefix big enough for Haiku 4.5 to cache it
"""
import argparse
import os
import re
import sys
import time

from rag.chunking import chunk_all, count_tokens, load_docs
from rag.generation import SYSTEM, build_prompt
from rag.retrieval import BM25Retriever

SAMPLES = {
    "plain English": "Your specialist visit copay is fifty dollars, and your deductible does not apply to it.",
    "same in Spanish": "El copago de su visita al especialista es de cincuenta dólares y su deducible no se aplica.",
    "same in Hindi": "आपकी विशेषज्ञ विज़िट का कोपे पचास डॉलर है, और आपकी कटौती योग्य राशि इस पर लागू नहीं होती।",
    "ids, dates, amounts": "CLM-5001 M-1001 2026-03-14 $1,234.56 PRIOR_AUTH_REQUIRED 1-800-555-0142 P.O. Box 4100",
}


def base_model_id(model_id):
    """CountTokens takes a model id; cross-region inference profiles add a 'us.' / 'global.' prefix."""
    return re.sub(r"^(us|eu|apac|global)\.", "", model_id)


def make_client(region):
    import boto3
    from botocore.config import Config
    return boto3.client("bedrock-runtime", region_name=region or os.getenv("AWS_REGION", "us-east-1"),
                        config=Config(retries={"max_attempts": 10, "mode": "adaptive"}))


def real_tokens(client, model_id, text):
    """Real input tokens for one user message. CountTokens first (free); if the model or region does not offer it,
    fall back to a Converse call with maxTokens=1 and read usage.inputTokens (costs a fraction of a cent)."""
    converse = {"messages": [{"role": "user", "content": [{"text": text}]}]}
    try:
        return client.count_tokens(modelId=base_model_id(model_id), input={"converse": converse})["inputTokens"], \
            "CountTokens"
    except Exception as e:  # noqa: BLE001 - any refusal means "use the fallback"
        reason = type(e).__name__
    response = client.converse(modelId=model_id, inferenceConfig={"maxTokens": 1}, **converse)
    return response["usage"]["inputTokens"], f"Converse usage ({reason} on CountTokens)"


def count(client, model_id):
    texts = dict(SAMPLES)
    retriever = BM25Retriever(chunk_all("heading", 400, 0))
    question = "What is my specialist copay?"
    texts["RAG prompt (k=3)"] = SYSTEM + build_prompt(question, retriever.retrieve(question, 3))
    texts["all 6 plan documents"] = "\n\n".join(load_docs().values())
    rows, empty = [], None
    if client is not None:
        empty, _ = real_tokens(client, model_id, ".")  # message framing overhead, subtracted below
    for name, text in texts.items():
        est = count_tokens(text)
        if client is None:
            rows.append((name, len(text), est, None, None, ""))
            continue
        real, how = real_tokens(client, model_id, text)
        real = max(1, real - empty + 1)
        rows.append((name, len(text), est, real, (est - real) / real, how))
    lines = ["| Text | Characters | Estimate (chars/4) | Real tokens | Estimate error | Counted with |",
             "|---|---|---|---|---|---|"]
    for name, chars, est, real, err, how in rows:
        lines.append(f"| {name} | {chars} | {est} | {real if real is not None else 'n/a'} | "
                     f"{f'{err:+.0%}' if err is not None else 'n/a'} | {how or 'offline: estimate only'} |")
    return "\n".join(lines)


def cache(client, model_id, calls, pause, copies=1):
    docs = "\n\n".join(load_docs().values())
    if copies > 1:  # stands in for a bigger document set, so the prefix passes the model's caching minimum
        docs = "\n\n".join(f"(Copy {i + 1} of the plan documents)\n\n{docs}" for i in range(copies))
    system = [{"text": SYSTEM + "\n\nPlan documents (cite them by file name):\n\n" + docs}, {"cachePoint": {"type": "default"}}]
    questions = ["What is my specialist copay?", "How many days do I have to file an appeal?",
                 "Is acupuncture covered in 2027?", "What is the Tier 3 drug copay?"]
    lines = [f"Cached prefix: system prompt + all plan documents, about {count_tokens(system[0]['text'])} tokens "
             f"(estimate). Claude Haiku 4.5 caches only a prefix of 4,096 tokens or more.", "",
             "| Call | Question | Input (uncached) | Cache write | Cache read | Output | Latency |", "|---|---|---|---|---|---|---|"]
    for i in range(calls):
        q = questions[i % len(questions)]
        start = time.perf_counter()
        r = client.converse(modelId=model_id, system=system, messages=[{"role": "user", "content": [{"text": q}]}],
                            inferenceConfig={"maxTokens": 200, "temperature": 0})
        ms = round((time.perf_counter() - start) * 1000)
        u = r.get("usage", {})
        lines.append(f"| {i + 1} | {q} | {u.get('inputTokens', 0)} | {u.get('cacheWriteInputTokens', 0)} | "
                     f"{u.get('cacheReadInputTokens', 0)} | {u.get('outputTokens', 0)} | {ms} ms |")
        if pause and i + 1 < calls:
            time.sleep(pause)
    lines += ["", "Compare: RAG sends about 300 context tokens per question (rag_eval.py). Full documents + cache "
              "pays the write once and a discounted read after that; without the cache every call pays full price."]
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("mode", choices=["count", "cache"])
    p.add_argument("--model", default=os.getenv("AGENT_MODEL", "us.anthropic.claude-haiku-4-5-20251001-v1:0"))
    p.add_argument("--region", help="AWS region (default AWS_REGION)")
    p.add_argument("--offline", action="store_true", help="count: show the estimates only, no AWS call")
    p.add_argument("--calls", type=int, default=3, help="cache: number of Converse calls")
    p.add_argument("--pause", type=float, default=1.0, help="cache: seconds between calls")
    p.add_argument("--copies", type=int, default=1, help="cache: repeat the documents N times to pass the "
                   "4,096-token minimum (our 6 documents are about 2,200 tokens)")
    opts = p.parse_args(argv)
    if opts.mode == "count":
        client = None if opts.offline else make_client(opts.region)
        print(f"## Token counts: estimate vs {opts.model}\n\n" + count(client, opts.model))
    else:
        print(f"## Prompt caching on {opts.model}\n\n" + cache(make_client(opts.region), opts.model, opts.calls,
                                                                opts.pause, opts.copies))
    return 0


if __name__ == "__main__":
    sys.exit(main())
