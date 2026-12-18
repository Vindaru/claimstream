"""Claim-risk model release check: champion (v1) vs challenger (v2), every test layer, one gate.

  python model_eval.py              # train both on synthetic members, run all checks, print the report
  python model_eval.py --no-gate    # report only

The challenger replaces the champion only if it passes every layer AND is at least as accurate. A better headline
AUC is not enough: a fairness, behaviour or calibration failure blocks the release.
"""
import argparse
import datetime
import json
import sys
from pathlib import Path

import checks
from data import CHALLENGER_EXTRA, FEATURES, FUTURE_COLUMNS, generate
from model import train_challenger, train_champion

HERE = Path(__file__).parent
LAYERS = ["accuracy", "slices", "fairness", "behavior", "explain"]


def evaluate(model, test):
    return {"accuracy": checks.accuracy(model, test), "slices": checks.slices(model, test),
            "fairness": checks.fairness(model, test), "behavior": checks.behavior(model, test),
            "explain": checks.explain(model, test)}


def decide(champion, challenger):
    reasons = [f"{layer} failed" for layer in LAYERS if not challenger[layer]["passed"]]
    if challenger["accuracy"]["auc"] < champion["accuracy"]["auc"]:
        reasons.append("AUC is lower than the champion's")
    return ("PROMOTE challenger" if not reasons else "KEEP champion"), reasons


def report(data, leak, results, drift, decision, reasons, example):
    mark = lambda ok: "PASS" if ok else "FAIL"  # noqa: E731
    out = ["## Claim-risk model release check (synthetic members)", "",
           f"Data: {data['rows']} training rows, {data['positive_rate']:.1%} had a high-cost claim. "
           f"Data checks {mark(data['passed'])}{': ' + '; '.join(data['problems']) if data['problems'] else ''}.",
           f"Leakage: {mark(leak['passed'])}. Columns that only exist after the outcome are excluded "
           f"({', '.join(FUTURE_COLUMNS)}); single columns that predict the outcome almost perfectly: "
           f"{leak['near_perfect_single_columns'] or 'none'}.", "",
           "| Layer | v1 champion (logistic) | v2 challenger (boosted trees + ZIP) |", "|---|---|---|"]
    a, b = results["v1"], results["v2"]
    rows = [
        ("Accuracy: AUC", a["accuracy"]["auc"], b["accuracy"]["auc"]),
        ("Calibration: ECE (lower is better)", a["accuracy"]["ece"], b["accuracy"]["ece"]),
        (f"Flagged at score >= {checks.THRESHOLD}: precision / recall",
         f"{a['accuracy']['precision_at_threshold']:.0%} / {a['accuracy']['recall_at_threshold']:.0%}",
         f"{b['accuracy']['precision_at_threshold']:.0%} / {b['accuracy']['recall_at_threshold']:.0%}"),
        ("Worst slice calibration gap (<= 3 points)", _worst(a), _worst(b)),
        ("Fairness: flag-rate ratio A/B (>= 0.8)", _ratio(a), _ratio(b)),
        ("Fairness: ZIP proxy score shift", "n/a (no ZIP input)", _shift(b)),
        ("Behaviour: claims +1 lowered the score", a["behavior"]["claims_plus_one_lowered_score"],
         b["behavior"]["claims_plus_one_lowered_score"]),
        ("Top drivers", ", ".join(a["explain"]["top_drivers"]), ", ".join(b["explain"]["top_drivers"]))]
    out += [f"| {r[0]} | {r[1]} | {r[2]} |" for r in rows]
    out += ["| **Layers** | " + ", ".join(f"{l} {mark(a[l]['passed'])}" for l in LAYERS) + " | "
            + ", ".join(f"{l} {mark(b[l]['passed'])}" for l in LAYERS) + " |", ""]
    out += [f"Example reason codes (v1, highest-scored test member, score {example[0]}): "
            + ", ".join(f"{name} (+{v})" for name, v in example[1]), "",
            f"Drift monitor (training data vs a production batch with older members and a new state; monitoring, "
            f"not the release gate): {'stable' if drift['passed'] else 'ALERT'}. "
            f"PSI {drift['psi']}; drifted: {drift['drifted'] or 'none'}; unseen: {drift['unseen_categories'] or 'none'}.",
            "", f"**Decision: {decision}**" + (f" ({'; '.join(reasons)})" if reasons else "")]
    return "\n".join(out)


def _worst(r):
    worst = max(r["slices"]["slices"], key=lambda s: abs(s["gap"]))
    return f"{worst['gap'] * 100:+.1f} points ({worst['slice']}: predicted {worst['predicted']:.1%}, actual {worst['actual']:.1%})"


def _ratio(r):
    f = r["fairness"]
    return f"{f['flag_rate_ratio']} (A {f['flag_rate_by_group']['A']:.1%}, B {f['flag_rate_by_group']['B']:.1%})"


def _shift(r):
    s = r["fairness"]["zip_proxy_score_shift_by_group"]
    return f"A {s['A']:+.2f}, B {s['B']:+.2f} points (gap {r['fairness']['proxy_gap_points']})"


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--no-gate", action="store_true")
    opts = p.parse_args(argv)

    train, test = generate(20000, seed=42), generate(8000, seed=7)
    production = generate(5000, seed=99, age_shift=8, new_state="AZ")
    data = checks.data_checks(train)
    leak = checks.leakage_check(train, FEATURES + CHALLENGER_EXTRA)
    champion, challenger = train_champion(train), train_challenger(train)
    results = {"v1": evaluate(champion, test), "v2": evaluate(challenger, test)}
    drift = checks.drift(train, production)
    decision, reasons = decide(results["v1"], results["v2"])
    top = test.iloc[[int(champion.score(test).argmax())]]
    example = (int(champion.score(top)[0]), checks.reasons(champion, top))
    print(report(data, leak, results, drift, decision, reasons, example))

    runs = HERE / "runs"
    runs.mkdir(exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    (runs / f"model-eval-{stamp}.json").write_text(json.dumps(
        {"data": data, "leakage": leak, "results": results, "drift": drift, "decision": decision, "reasons": reasons},
        indent=1, default=str))
    ok = data["passed"] and leak["passed"] and all(results["v1"][l]["passed"] for l in LAYERS)
    if opts.no_gate:
        return 0
    if not ok:
        print("GATE: FAIL, the current champion itself no longer passes")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
