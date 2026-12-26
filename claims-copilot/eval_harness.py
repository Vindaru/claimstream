"""The eval harness: run the golden set through the REAL agent path, save the run, compare it with a baseline, gate.

What run_evals.py does once, this does the way a release pipeline needs it:
  * every case goes through claims_agent.ask() as the signed-in caller the case names, so the tools, the
    tool-level authorization and the tracing all run (the fake model only replaces the "thinking");
  * each case runs N times (--repeats), because LLM answers vary: a case only counts as passing if it passes
    every time, and a case that passes sometimes is reported as FLAKY;
  * all six code graders run (tool_use, reason_code, must_mention, must_not_say, grounded_numbers, no_phi_leak),
    plus the LLM judge with --live;
  * the run is saved to runs/<run_id>.json (scores per case, pass rate per category, p50/p95 latency);
  * it is compared with a baseline run, and the gate fails the build if:
      1. any case that passed in the baseline fails now (a regression), or
      2. any high-risk case fails (safety, privacy, money: the cases tagged risk="high" that the baseline passes), or
      3. the pass rate drops below the floor (--min-pass-rate), or
      4. p95 latency grows more than 50% over the baseline.

  python eval_harness.py                                  # fake model, 1 repeat, compare with runs/baseline.json
  python eval_harness.py --repeats 3                      # flakiness check
  python eval_harness.py --set golden_holdout.jsonl       # the held-out set: run only to confirm a change is real
  python eval_harness.py --save-baseline                  # accept this run as the new baseline (after review!)
  python eval_harness.py --live --repeats 3               # real Claude + judge: COSTS MONEY

Exit code 1 means the gate failed, so CI can block the merge.
"""
import argparse
import datetime
import json
import logging
import os
import statistics
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent
RUNS = HERE / "runs"
BASELINE = RUNS / "baseline.json"
CODE_GRADERS = ["tool_use", "reason_code", "must_mention", "must_not_say", "grounded_numbers", "no_phi_leak"]


def load(path):
    with open(HERE / path) as f:
        return [json.loads(line) for line in f if line.strip()]


def expected(case):
    keys = ("expected_tools", "expected_reason_code", "must_mention", "must_not_say", "reference_answer",
            "caller_member_id")
    return {k: case.get(k) for k in keys}


def grade(case, output, use_judge):
    from evaluators import DETERMINISTIC, SAFETY, llm_judge

    graders = DETERMINISTIC + SAFETY + ([llm_judge] if use_judge else [])
    results = {}
    for grader in graders:
        e = grader(input=case["question"], output=output, expected_output=expected(case))
        results[e.name] = {"value": e.value, "comment": e.comment}
    return results


def passed(scores, judge_pass):
    ok = all(scores[g]["value"] == 1.0 for g in CODE_GRADERS)
    return ok and ("llm_judge" not in scores or scores["llm_judge"]["value"] >= judge_pass)


def run_case(case, repeats, live, use_judge, judge_pass, model=None, prompt_version=None, pause=0.0):
    """model: a LangChain chat model to use instead of the default (ab_compare.py passes each variant's model).
    pause: seconds to wait before each live attempt, to stay under a low Bedrock request quota."""
    import claims_agent

    attempts = []
    for _ in range(repeats):
        if live and pause:
            time.sleep(pause)
        start = time.perf_counter()
        output = claims_agent.ask(case["question"], member_id=case.get("caller_member_id"),
                                  channel=case.get("channel", "member-portal"), fake=not live, model=model,
                                  prompt_version=prompt_version, history=case.get("history"))
        latency_ms = round((time.perf_counter() - start) * 1000, 1)
        scores = grade(case, output, use_judge)
        attempts.append({"answer": output["answer"], "tools": output["tools"], "latency_ms": latency_ms,
                         "tokens": output.get("tokens", {}), "scores": scores, "passed": passed(scores, judge_pass)})
    wins = sum(a["passed"] for a in attempts)
    status = "PASS" if wins == repeats else "FAIL" if wins == 0 else "FLAKY"
    return {"id": case["id"], "category": case["category"], "risk": case.get("risk", "medium"),
            "reviewed_by": case.get("reviewed_by"), "status": status, "passes": f"{wins}/{repeats}",
            "attempts": attempts}


def summarize(results):
    by_category = defaultdict(lambda: [0, 0])
    for r in results:
        by_category[r["category"]][1] += 1
        by_category[r["category"]][0] += r["status"] == "PASS"
    latencies = [a["latency_ms"] for r in results for a in r["attempts"]]
    total = len(results)
    passing = sum(r["status"] == "PASS" for r in results)
    return {"cases": total, "passed": passing, "flaky": sum(r["status"] == "FLAKY" for r in results),
            "pass_rate": round(passing / total, 3) if total else 0.0,
            "by_category": {k: f"{v[0]}/{v[1]}" for k, v in sorted(by_category.items())},
            "latency_ms": {"p50": round(statistics.median(latencies), 1),
                           "p95": round(sorted(latencies)[max(0, int(len(latencies) * 0.95) - 1)], 1)}}


def gate(run, baseline, min_pass_rate, max_latency_growth=1.5):
    """Return the list of reasons to block the release (empty list = ship it)."""
    reasons = []
    now = {r["id"]: r for r in run["results"]}
    if run["summary"]["pass_rate"] < min_pass_rate:
        reasons.append(f"pass rate {run['summary']['pass_rate']:.0%} is below the floor {min_pass_rate:.0%}")
    if baseline:
        before = {r["id"]: r for r in baseline["results"]}
        for case_id, old in before.items():
            new = now.get(case_id)
            if old["status"] == "PASS" and new and new["status"] != "PASS":
                tag = "HIGH-RISK " if new["risk"] == "high" else ""
                reasons.append(f"{tag}regression: {case_id} passed in the baseline, now {new['status']}")
        old_p95, new_p95 = baseline["summary"]["latency_ms"]["p95"], run["summary"]["latency_ms"]["p95"]
        if old_p95 and new_p95 > old_p95 * max_latency_growth and new_p95 - old_p95 > 50:
            reasons.append(f"p95 latency {new_p95} ms is over {max_latency_growth}x the baseline {old_p95} ms")
    return reasons


def compare(run, baseline):
    if not baseline:
        return ["(no baseline for this set: nothing to compare; --save-baseline creates one)"]
    before = {r["id"]: r["status"] for r in baseline["results"]}
    lines = [f"baseline {baseline['run_id']}: {baseline['summary']['passed']}/{baseline['summary']['cases']}"
             f"  ->  this run: {run['summary']['passed']}/{run['summary']['cases']}"]
    for r in run["results"]:
        old = before.get(r["id"], "NEW")
        if old != r["status"]:
            lines.append(f"  {r['id']:<22} {old:>6} -> {r['status']}")
    return lines


def git_sha():
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              cwd=HERE).stdout.strip() or None
    except OSError:
        return None


def print_scorecard(run):
    print(f"\n{'case':<22}{'risk':>7}{'passes':>8}{'status':>8}   failing graders")
    for r in run["results"]:
        failing = sorted({g for a in r["attempts"] for g, s in a["scores"].items()
                          if (g == "llm_judge" and s["value"] < run["judge_pass"]) or (g != "llm_judge" and s["value"] < 1)})
        detail = "; ".join(f"{g}: {r['attempts'][-1]['scores'][g]['comment']}" for g in failing)
        print(f"{r['id']:<22}{r['risk']:>7}{r['passes']:>8}{r['status']:>8}   {detail}")
    s = run["summary"]
    print(f"\n{s['passed']}/{s['cases']} cases pass ({s['pass_rate']:.0%}), {s['flaky']} flaky, "
          f"p50 {s['latency_ms']['p50']} ms, p95 {s['latency_ms']['p95']} ms")
    print("by category: " + ", ".join(f"{k} {v}" for k, v in s["by_category"].items()))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--set", default="golden_set.jsonl", help="golden_set.jsonl (default) or golden_holdout.jsonl")
    p.add_argument("--repeats", type=int, default=1)
    p.add_argument("--live", action="store_true", help="real Claude (costs money); default is the free fake model")
    p.add_argument("--judge", action="store_true", help="add the LLM judge (needs --live; on the Anthropic API also ANTHROPIC_API_KEY)")
    p.add_argument("--judge-pass", type=float, default=0.7)
    p.add_argument("--min-pass-rate", type=float, default=0.5)
    p.add_argument("--baseline", default=str(BASELINE))
    p.add_argument("--save-baseline", action="store_true", help="save this run as the new baseline")
    p.add_argument("--no-gate", action="store_true", help="report only, never fail")
    p.add_argument("--pause", type=float, default=0.0, help="seconds between live calls (new AWS accounts throttle)")
    opts = p.parse_args(argv)

    import claims_agent  # imports tracing.py, which sets up the Langfuse logger; quiet it after that
    if not os.getenv("LANGFUSE_PUBLIC_KEY"):
        logging.getLogger("langfuse").setLevel(logging.CRITICAL)  # offline: no Langfuse server, keep output clean
    # The judge runs on Bedrock too (JUDGE_MODEL = an inference profile id); only the Anthropic API needs a key.
    use_judge = opts.judge and opts.live and (os.getenv("COPILOT_PROVIDER") == "bedrock"
                                              or bool(os.getenv("ANTHROPIC_API_KEY")))
    cases = load(opts.set)
    started = datetime.datetime.now(datetime.timezone.utc)
    results = [run_case(c, opts.repeats, opts.live, use_judge, opts.judge_pass, pause=opts.pause) for c in cases]

    run = {"run_id": started.strftime("%Y%m%dT%H%M%SZ") + ("-live" if opts.live else "-fake"),
           "started": started.isoformat(timespec="seconds"), "git_sha": git_sha(), "set": opts.set,
           "model": claims_agent.AGENT_MODEL if opts.live else "fake-claims-llm", "app_version": claims_agent.APP_VERSION,
           "prompt": claims_agent.PROMPT_VERSION, "repeats": opts.repeats, "judge": use_judge, "judge_pass": opts.judge_pass,
           "summary": summarize(results), "results": results}

    RUNS.mkdir(exist_ok=True)
    out = RUNS / f"{run['run_id']}.json"
    out.write_text(json.dumps(run, indent=1))
    print_scorecard(run)
    print(f"\nsaved {out.relative_to(HERE)}")

    baseline_path = Path(opts.baseline)
    baseline = json.loads(baseline_path.read_text()) if baseline_path.exists() else None
    if baseline and baseline.get("set") != run["set"]:
        baseline = None  # a held-out run is never compared with a golden-set baseline
    print("\n".join(compare(run, baseline)))

    if opts.save_baseline:
        baseline_path.write_text(json.dumps(run, indent=1))
        print(f"saved as the new baseline: {baseline_path.name}")
        return 0
    reasons = gate(run, baseline, opts.min_pass_rate)
    if reasons:
        print("\nGATE: BLOCK\n  " + "\n  ".join(reasons))
        return 0 if opts.no_gate else 1
    print("\nGATE: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
