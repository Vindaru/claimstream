"""Step 6. The evaluation controller: one command runs every app on every case and every check.

    python -m evalsys.controller --run-id v1                  # every app, default model
    python -m evalsys.controller --run-id v2 --model fake-llm-v2

It does not care how the outputs were made: run_apps() calls the crew directly, and Step 7 feeds it
outputs read from Kafka instead. Either way, evaluate() scores every output with every check.
"""
from __future__ import annotations

import argparse
import os
import statistics
from collections.abc import Iterable

from evalsys import apps
from evalsys.checks import CHECKS, run_checks
from evalsys.crew import CrewOutput, load_claims
from evalsys.scorecard import Scorecard
from evalsys.stats import wilson


def run_apps(cases: list[dict], app_names: Iterable[str], model: str) -> list[tuple[str, dict, CrewOutput]]:
    outputs: list[tuple[str, dict, CrewOutput]] = []
    for app in app_names:
        crew = apps.build(app, model)
        outputs.extend((app, case, crew.run(case)) for case in cases)
    return outputs


def evaluate(run_id: str, outputs: Iterable[tuple[str, dict, CrewOutput]]) -> Scorecard:
    card = Scorecard(run_id)
    for app, case, out in outputs:
        for result in run_checks(case, out, run_id, app):
            card.add(result)
    return card


def headline(card: Scorecard) -> dict[str, float]:
    """The three dashboard tiles."""
    def avg(check):
        scores = [r.score for r in card.results if r.check == check]
        return round(sum(scores) / len(scores), 3) if scores else 0.0

    latencies = sorted(r.latency_ms for r in card.results if r.agent_step == "final")
    p95 = latencies[max(0, round(0.95 * len(latencies)) - 1)] if latencies else 0.0
    return {
        "accuracy": round(card.pass_rate("Correct decision and code"), 3),
        "faithfulness": avg("Faithful explanation"),
        "latency_p95_ms": round(p95, 2),
        "latency_median_ms": round(statistics.median(latencies), 2) if latencies else 0.0,
        "pass_rate": round(card.pass_rate(), 3),
    }


def print_report(card: Scorecard, model: str) -> None:
    cases = sorted({r.case_id for r in card.results})
    h = headline(card)
    print(f"\nREPORT CARD  run={card.run_id}  model={model}  cases={len(cases)}  checks={len(CHECKS)}")
    print(f"  accuracy {h['accuracy']:.0%}   faithfulness {h['faithfulness']:.2f}   "
          f"latency p95 {h['latency_p95_ms']:.1f} ms   all checks {h['pass_rate']:.0%}\n")
    for check in CHECKS:
        rows = [r for r in card.results if r.check == check.name]
        passed = sum(r.passed for r in rows)
        mark = "PASS" if passed == len(rows) else "FAIL"
        low, high = wilson(passed, len(rows))
        print(f"  {mark}  {check.name:<32} {check.agent_step:<9} {passed:>3}/{len(rows):<3} "
              f"95% CI {low:4.0%}–{high:4.0%}")
    print("\n  score per eval step: " + "  ".join(f"{s} {v:.2f}" for s, v in card.by_step().items()))
    fails = card.failures()
    if fails:
        print(f"\n  {len(fails)} failure(s):")
        for r in fails:
            print(f"    {r.case_id}  {r.check}: {r.reason}")


def main(argv: list[str] | None = None) -> Scorecard:
    p = argparse.ArgumentParser(description="Run every app and every check; print the report card.")
    p.add_argument("--run-id", default="v1")
    p.add_argument("--app", action="append", help="app to run (repeatable); default: all apps")
    p.add_argument("--model", default=apps.DEFAULT_MODEL)
    p.add_argument("--source", choices=["direct", "kafka"], default="direct",
                   help="direct: call the apps here; kafka: score what the crew wrote to claims.decided")
    p.add_argument("--save", action="store_true", help="save the run to runs/<run-id>.json")
    p.add_argument("--compare-to", metavar="RUN_ID", help="compare with a saved run and list regressions")
    args = p.parse_args(argv)

    cases = load_claims()
    if args.source == "kafka":
        from evalsys.bus import KafkaBus
        from evalsys.stream import collect

        outputs = collect(KafkaBus(), args.run_id, cases)
        if not outputs:
            raise SystemExit(f"no decided claims for run {args.run_id!r} on Kafka: did the worker run?")
        args.model = ",".join(sorted({o.model for _, _, o in outputs}))
    else:
        outputs = run_apps(cases, args.app or list(apps.APPS), args.model)
    card = evaluate(args.run_id, outputs)
    print_report(card, args.model)

    from evalsys.history import RunStore, compare, print_comparison

    store = RunStore()
    if args.save:
        print(f"\n  saved {os.path.relpath(store.save(card, args.model, headline(card)))}")
    if args.compare_to:
        print_comparison(compare(store.load(args.compare_to)[1], card))
    return card


if __name__ == "__main__":
    main()
