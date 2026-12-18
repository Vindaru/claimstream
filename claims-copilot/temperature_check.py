"""Temperature: how much the same question gets different answers, and what that does to an eval.

A model picks each next token by sampling from a probability distribution. Temperature reshapes that distribution:
  * 0      always (or almost always) the most likely token: the same question gives the same answer. Use it for
           factual answers, extraction, and when you test.
  * ~0.7-1 more variety: good for drafting text, bad for "what is my copay".
Even at temperature 0 a hosted model is not guaranteed to be identical every run (batching, hardware), which is
why the golden-set harness repeats each case 3 times and reports flaky cases.

This check asks each question N times at each temperature and reports:
  * distinct answers per question (1.0 = fully repeatable)
  * consistency: share of runs that gave the question's most common answer
  * pass rate (same scoring as rag_eval.py) and flaky questions (passed some runs, failed others)

  python temperature_check.py                                   # fake sampler, $0 (shows the effect, not Claude)
  python temperature_check.py --generator bedrock --repeats 5   # Claude on Bedrock: 6 questions x 5 x 2 temps
"""
import argparse
import datetime
import json
import sys
from collections import Counter
from pathlib import Path

from rag.chunking import chunk_all
from rag.generation import BedrockGenerator, FakeGenerator
from rag.retrieval import BM25Retriever
from rag_eval import load_cases, score_answer

HERE = Path(__file__).parent
DEFAULT_CASES = ["lookup-02", "table-01", "version-01", "exception-01", "multi-01", "notfound-01"]


def check(cases, retriever, make_generator, temps, repeats, k=3):
    results = []
    for t in temps:
        generator = make_generator(t)
        per_case = []
        for case in cases:
            chunks = retriever.retrieve(case["question"], k)
            answers = [generator.answer(case["question"], chunks)["answer"] for _ in range(repeats)]
            passed = [score_answer(case, chunks, a)["correct"] for a in answers]
            top_count = Counter(answers).most_common(1)[0][1]
            per_case.append({"id": case["id"], "distinct": len(set(answers)), "consistency": top_count / repeats,
                             "passes": sum(passed), "flaky": 0 < sum(passed) < repeats, "answers": answers})
        n = len(per_case)
        results.append({"temperature": t, "generator": generator.name, "repeats": repeats,
                        "avg_distinct": round(sum(c["distinct"] for c in per_case) / n, 2),
                        "consistency": round(sum(c["consistency"] for c in per_case) / n, 2),
                        "pass_rate": round(sum(c["passes"] for c in per_case) / (n * repeats), 2),
                        "flaky": [c["id"] for c in per_case if c["flaky"]], "cases": per_case})
    return results


def report(results):
    lines = ["| Temperature | Generator | Distinct answers per question | Consistency | Pass rate | Flaky questions |",
             "|---|---|---|---|---|---|"]
    for r in results:
        lines.append(f"| {r['temperature']} | {r['generator']} | {r['avg_distinct']} | {r['consistency']:.0%} | "
                     f"{r['pass_rate']:.0%} | {', '.join(r['flaky']) or 'none'} |")
    if any("fake" in r["generator"] for r in results):
        lines += ["", "_Fake sampler: shows what temperature does to an eval, not Claude's behaviour._"]
    return "\n".join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--generator", choices=["fake", "bedrock"], default="fake")
    p.add_argument("--model", help="Bedrock model or inference profile id (default AGENT_MODEL)")
    p.add_argument("--region", help="AWS region (default AWS_REGION)")
    p.add_argument("--temps", default="0,1", help="comma-separated temperatures (Claude accepts 0 to 1)")
    p.add_argument("--repeats", type=int, default=5)
    p.add_argument("--cases", default=",".join(DEFAULT_CASES), help="comma-separated rag_cases ids")
    p.add_argument("--seed", type=int, default=7, help="fake sampler seed, so the offline run is reproducible")
    opts = p.parse_args(argv)

    wanted = opts.cases.split(",")
    cases = [c for c in load_cases() if c["id"] in wanted]
    if len(cases) != len(wanted):
        p.error(f"unknown case ids: {sorted(set(wanted) - {c['id'] for c in cases})}")
    retriever = BM25Retriever(chunk_all("heading", 400, 0))
    if opts.generator == "bedrock":
        make = lambda t: BedrockGenerator(model_id=opts.model, region=opts.region, temperature=t)  # noqa: E731
    else:
        make = lambda t: FakeGenerator(temperature=t, seed=opts.seed)  # noqa: E731
    results = check(cases, retriever, make, [float(t) for t in opts.temps.split(",")], opts.repeats)
    print(f"## Temperature check: {len(cases)} questions x {opts.repeats} runs per temperature\n\n" + report(results))
    runs = HERE / "runs"
    runs.mkdir(exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    (runs / f"temperature-{stamp}.json").write_text(json.dumps(results, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
