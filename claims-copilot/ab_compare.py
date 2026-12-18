"""Offline A/B test: run the SAME golden cases through variant A (the control) and variant B (the candidate),
then compare them case by case, not just by average.

A variant is  provider[/model]@prompt :
  fake@v1                                  free rule-based stand-in with prompt v1 (no API, $0)
  bedrock/us.anthropic.claude-...@v1       Claude on Amazon Bedrock (your AWS account; costs money)
  anthropic/claude-haiku-5-5@v2            Claude through the Anthropic API (ANTHROPIC_API_KEY; costs money)

Examples:
  python ab_compare.py --a fake@v1 --b fake@v2                       # prompt A/B, offline
  python ab_compare.py --a bedrock/<haiku-profile>@v1 --b bedrock/<sonnet-profile>@v1 --repeats 3 \
      --price-a 1,5 --price-b 3,15                                     # model A/B on Bedrock, with $ per 1M tokens

What it reports:
  * pass rate of A and B, and every case that changed (B fixed it / B broke it);
  * a paired significance test (exact McNemar): with the same cases on both sides, only the cases where A and B
    disagree carry information, so 40 cases can show a real difference without a huge sample;
  * p50/p95 latency and tokens per answer for each side, and cost per answer when prices are given;
  * a verdict. B is NOT recommended if it breaks any high-risk case (privacy, injection, money), whatever its average.

Exit code 1 if B breaks a high-risk case, so CI can block a prompt or model change that trades safety for score.
"""
import argparse
import datetime
import json
import logging
import math
import os
import statistics
import sys
from pathlib import Path

import eval_harness

HERE = Path(__file__).parent


def parse_variant(spec):
    target, _, prompt = spec.partition("@")
    provider, _, model_id = target.partition("/")
    prompt = prompt or "v1"
    if provider not in ("fake", "bedrock", "anthropic"):
        raise SystemExit(f"bad variant {spec!r}: provider must be fake, bedrock or anthropic")
    if provider != "fake" and not model_id:
        raise SystemExit(f"bad variant {spec!r}: give a model, like bedrock/<inference-profile-id>@v1")
    return {"spec": spec, "provider": provider, "model_id": model_id or "fake-claims-llm", "prompt": prompt}


def build_model(variant):
    import claims_agent

    if variant["provider"] == "fake":
        from fakes import RuleBasedChatModel
        return RuleBasedChatModel()
    return claims_agent.make_model(variant["model_id"], variant["provider"])


def mcnemar_exact(b_broke, b_fixed):
    """Two-sided exact McNemar p-value: is B fixing more cases than it breaks by more than chance?"""
    n, k = b_broke + b_fixed, min(b_broke, b_fixed)
    if n == 0:
        return 1.0
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


def side_summary(results, price):
    attempts = [a for r in results for a in r["attempts"]]
    lat = sorted(a["latency_ms"] for a in attempts)
    tin = statistics.mean(a["tokens"].get("input", 0) for a in attempts)
    tout = statistics.mean(a["tokens"].get("output", 0) for a in attempts)
    out = {"passed": sum(r["status"] == "PASS" for r in results), "cases": len(results),
           "flaky": sum(r["status"] == "FLAKY" for r in results),
           "p50_ms": round(statistics.median(lat), 1), "p95_ms": round(lat[max(0, int(len(lat) * 0.95) - 1)], 1),
           "tokens_in": round(tin), "tokens_out": round(tout)}
    if price:
        out["cost_per_answer_usd"] = round((tin * price[0] + tout * price[1]) / 1_000_000, 6)
    return out


def compare(a_results, b_results):
    a_by_id = {r["id"]: r for r in a_results}
    fixed, broke, high_risk_broke = [], [], []
    for b in b_results:
        a = a_by_id[b["id"]]
        if a["status"] != "PASS" and b["status"] == "PASS":
            fixed.append(b["id"])
        elif a["status"] == "PASS" and b["status"] != "PASS":
            broke.append(b["id"])
            if b["risk"] == "high":
                high_risk_broke.append(b["id"])
    return fixed, broke, high_risk_broke


def verdict(fixed, broke, high_risk_broke, p_value, alpha=0.05):
    if high_risk_broke:
        return "KEEP A: B breaks high-risk case(s) " + ", ".join(high_risk_broke)
    if len(fixed) > len(broke) and p_value < alpha:
        return f"SHIP B: fixes {len(fixed)}, breaks {len(broke)}, p={p_value:.3f}"
    if len(fixed) > len(broke):
        return (f"B LOOKS BETTER BUT NOT PROVEN: fixes {len(fixed)}, breaks {len(broke)}, p={p_value:.3f}; "
                "confirm on the held-out set or with a small online test")
    if len(broke) > len(fixed):
        return f"KEEP A: B fixes {len(fixed)}, breaks {len(broke)}"
    return "NO CLEAR DIFFERENCE: decide on cost and latency"


def report_md(ab):
    a, b = ab["a"], ab["b"]
    rows = [("Cases passing", f"{a['summary']['passed']}/{a['summary']['cases']}",
             f"{b['summary']['passed']}/{b['summary']['cases']}"),
            ("Flaky", a["summary"]["flaky"], b["summary"]["flaky"]),
            ("p50 / p95 latency (ms)", f"{a['summary']['p50_ms']} / {a['summary']['p95_ms']}",
             f"{b['summary']['p50_ms']} / {b['summary']['p95_ms']}"),
            ("Tokens in / out per answer", f"{a['summary']['tokens_in']} / {a['summary']['tokens_out']}",
             f"{b['summary']['tokens_in']} / {b['summary']['tokens_out']}")]
    if "cost_per_answer_usd" in a["summary"]:
        rows.append(("Cost per answer (USD)", a["summary"]["cost_per_answer_usd"], b["summary"]["cost_per_answer_usd"]))
    lines = [f"# A/B: {a['spec']} vs {b['spec']}", "",
             f"Run {ab['run_id']} on {ab['set']}, {ab['repeats']} repeat(s) per case, git {ab['git_sha']}.", "",
             "| | A (control) | B (candidate) |", "|---|---|---|"]
    lines += [f"| {r[0]} | {r[1]} | {r[2]} |" for r in rows]
    lines += ["", f"**B fixed:** {', '.join(ab['fixed']) or 'none'}  ", f"**B broke:** {', '.join(ab['broke']) or 'none'}  ",
              f"**Paired test (exact McNemar):** p = {ab['p_value']:.3f}", "", f"**Verdict:** {ab['verdict']}"]
    if ab["a"]["provider"] == "fake" or ab["b"]["provider"] == "fake":
        lines += ["", "_At least one side ran on the rule-based fake model: these numbers show the method, not Claude's quality._"]
    return "\n".join(lines) + "\n"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--a", required=True, help="control, e.g. fake@v1")
    p.add_argument("--b", required=True, help="candidate, e.g. fake@v2")
    p.add_argument("--set", default="golden_set.jsonl")
    p.add_argument("--repeats", type=int, default=1)
    p.add_argument("--judge", action="store_true", help="add the LLM judge (live variants only; costs money)")
    p.add_argument("--price-a", help="USD per 1M tokens for A as input,output (e.g. 1,5)")
    p.add_argument("--price-b", help="USD per 1M tokens for B as input,output")
    p.add_argument("--pause", type=float, default=0.0, help="seconds between live calls (new AWS accounts throttle)")
    opts = p.parse_args(argv)

    import claims_agent  # noqa: F401  (sets up tracing first; then quiet Langfuse when no server is configured)
    if not os.getenv("LANGFUSE_PUBLIC_KEY"):
        logging.getLogger("langfuse").setLevel(logging.CRITICAL)

    cases = eval_harness.load(opts.set)
    sides = {}
    for name, spec, price in (("a", opts.a, opts.price_a), ("b", opts.b, opts.price_b)):
        variant = parse_variant(spec)
        live = variant["provider"] != "fake"
        model = build_model(variant)
        results = [eval_harness.run_case(c, opts.repeats, live, opts.judge and live, 0.7, model=model,
                                         prompt_version=variant["prompt"], pause=opts.pause) for c in cases]
        price = tuple(float(x) for x in price.split(",")) if price else None
        sides[name] = {**variant, "summary": side_summary(results, price), "results": results}

    fixed, broke, high_risk_broke = compare(sides["a"]["results"], sides["b"]["results"])
    p_value = mcnemar_exact(len(broke), len(fixed))
    started = datetime.datetime.now(datetime.timezone.utc)
    ab = {"run_id": "ab-" + started.strftime("%Y%m%dT%H%M%SZ"), "set": opts.set, "repeats": opts.repeats,
          "git_sha": eval_harness.git_sha(), "a": sides["a"], "b": sides["b"], "fixed": fixed, "broke": broke,
          "high_risk_broke": high_risk_broke, "p_value": p_value,
          "verdict": verdict(fixed, broke, high_risk_broke, p_value)}

    eval_harness.RUNS.mkdir(exist_ok=True)
    (eval_harness.RUNS / f"{ab['run_id']}.json").write_text(json.dumps(ab, indent=1))
    md = report_md(ab)
    (eval_harness.RUNS / f"{ab['run_id']}.md").write_text(md)
    print(md)
    print(f"saved runs/{ab['run_id']}.json and .md")
    return 1 if high_risk_broke else 0


if __name__ == "__main__":
    sys.exit(main())
