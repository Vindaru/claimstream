"""Step 9. The CI gate: fail the build when quality drops.

    python -m evalsys.gate --baseline v1                     # current code vs the saved v1 run
    python -m evalsys.gate --baseline v1 --model fake-llm-v2 # see it fail

Two rules, both must hold:
  1. Floors: every check meets its minimum pass rate (safety checks must be 100%).
  2. No regressions vs the baseline run: a safety check (decision, made-up codes, tool calls) may not
     gain a single new failure; any other check may not drop by more than noise (paired bootstrap,
     95% interval entirely below zero). Smaller drops are reported as warnings.
Exit code 0 = merge allowed, 1 = blocked. On GitHub Actions it also writes a job summary.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

from evalsys import apps
from evalsys.controller import evaluate, headline, print_report, run_apps
from evalsys.crew import load_claims
from evalsys.history import RunStore, compare, print_comparison
from evalsys.scorecard import Scorecard

# Minimum pass rate per check. Made-up codes and bad tool calls are safety issues: zero tolerance.
FLOORS = {
    "Reads the claim correctly": 0.95,
    "Retrieves the right policy doc": 0.95,
    "Valid MCP tool call": 1.0,
    "Correct decision and code": 0.95,
    "No made-up denial codes": 1.0,
    "Faithful explanation": 0.90,
    "Answers in under 2s": 1.0,
}


def gate(card: Scorecard, baseline: Scorecard | None) -> list[str]:
    problems = [f"{check}: {card.pass_rate(check):.0%} is below the {floor:.0%} floor"
                for check, floor in FLOORS.items() if card.pass_rate(check) < floor]
    if baseline is not None:
        cmp = compare(baseline, card)
        problems += [f"{check}: regressed {cmp.checks[check][0]:.0%} -> {cmp.checks[check][1]:.0%} "
                     f"vs {baseline.run_id}" for check in cmp.regressions]
    return problems


def _summary(card: Scorecard, model: str, problems: list[str]) -> str:
    h = headline(card)
    lines = [f"## Eval gate: {'✅ passed' if not problems else '❌ blocked'}",
             f"Model `{model}` · accuracy **{h['accuracy']:.0%}** · faithfulness **{h['faithfulness']:.2f}** · "
             f"latency p95 **{h['latency_p95_ms']:.1f} ms**", "", "| check | pass rate | floor |", "|---|---|---|"]
    lines += [f"| {c} | {card.pass_rate(c):.0%} | {f:.0%} |" for c, f in FLOORS.items()]
    lines += ["", *[f"- ❌ {p}" for p in problems]]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--run-id", default="ci")
    p.add_argument("--model", default=apps.DEFAULT_MODEL)
    p.add_argument("--baseline", help="saved run to compare against, e.g. v1")
    p.add_argument("--save", action="store_true", help="save this run (for the dashboard)")
    args = p.parse_args(argv)

    card = evaluate(args.run_id, run_apps(load_claims(), list(apps.APPS), args.model))
    print_report(card, args.model)
    store = RunStore()
    baseline = store.load(args.baseline)[1] if args.baseline else None
    if baseline is not None:
        print_comparison(compare(baseline, card))
    if args.save:
        store.save(card, args.model, headline(card))

    problems = gate(card, baseline)
    print("\nGATE: " + ("PASSED" if not problems else "BLOCKED"))
    for prob in problems:
        print(f"  - {prob}")
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as f:
            f.write(_summary(card, args.model, problems))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
