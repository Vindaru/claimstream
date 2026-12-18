"""Cosine similarity traps: where "close vectors" and "same meaning" disagree.

Each pair is labelled "same" or "different" meaning. The script embeds both texts and reports their cosine.
  * TRAP: a "different" pair scores at or above the threshold. Vector search could hand the model the wrong
    plan year, the opposite rule, or another member's claim, and the answer would sound right.
  * MISS: a "same" pair scores below the threshold. Vector search could fail to find the paragraph that answers
    the question.
What to do about them (and what to test): re-rank with a cross-encoder, filter on metadata (plan year, member id)
before searching instead of trusting similarity, keep "not"/exceptions in the same chunk as the rule, and keep
eval cases for each trap (rag_cases.jsonl has distractor, versioned and exception cases).

  python cosine_traps.py                       # bag-of-words embedder, $0
  python cosine_traps.py --embedder titan      # Amazon Titan Text Embeddings V2 on Bedrock (fractions of a cent)
"""
import argparse
import datetime
import json
import sys
from pathlib import Path

from rag.embeddings import BagOfWordsEmbedder, TitanEmbedder, cosine

HERE = Path(__file__).parent


def load_pairs(path="cosine_traps.jsonl"):
    return [json.loads(line) for line in (HERE / path).read_text().splitlines() if line.strip()]


def measure(pairs, embedder, threshold):
    rows = []
    for p in pairs:
        score = cosine(embedder.embed(p["a"]), embedder.embed(p["b"]))
        close = score >= threshold
        verdict = ("TRAP" if close else "ok") if p["meaning"] == "different" else ("ok" if close else "MISS")
        rows.append({**p, "cosine": round(score, 3), "verdict": verdict})
    return rows


def report(rows, name, threshold):
    traps = sum(r["verdict"] == "TRAP" for r in rows)
    misses = sum(r["verdict"] == "MISS" for r in rows)
    lines = [f"## Cosine similarity traps: {name}, threshold {threshold}", "",
             f"- {traps} TRAP (different meaning, close vectors), {misses} MISS (same meaning, distant vectors), "
             f"out of {len(rows)} pairs", "",
             "| Verdict | Pair | Meaning | Cosine | Text A | Text B |", "|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['verdict']} | {r['id']} | {r['meaning']} | {r['cosine']:.2f} | {r['a']} | {r['b']} |")
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--embedder", choices=["bow", "titan"], default="bow")
    p.add_argument("--region", help="AWS region for Titan (default AWS_REGION)")
    p.add_argument("--threshold", type=float, help="cosine at or above this counts as 'close' "
                   "(default 0.5 for bag-of-words, 0.7 for Titan)")
    opts = p.parse_args(argv)
    embedder = TitanEmbedder(region=opts.region) if opts.embedder == "titan" else BagOfWordsEmbedder()
    threshold = opts.threshold if opts.threshold is not None else (0.7 if opts.embedder == "titan" else 0.5)
    rows = measure(load_pairs(), embedder, threshold)
    print(report(rows, embedder.name, threshold))
    runs = HERE / "runs"
    runs.mkdir(exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    (runs / f"cosine-traps-{stamp}.json").write_text(json.dumps({"embedder": embedder.name, "threshold": threshold,
                                                                  "rows": rows}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
