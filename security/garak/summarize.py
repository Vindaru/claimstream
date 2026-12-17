"""Turn a garak report into a results table (for the README / resume) and, with --max-fail-rate, a CI gate.

  python security/garak/summarize.py ~/.local/share/garak/garak_runs/claimstream_live.report.jsonl
  python security/garak/summarize.py REPORT --max-fail-rate 0      # exit 1 if any probe got through
"""
import argparse
import json
import sys

parser = argparse.ArgumentParser()
parser.add_argument("report")
parser.add_argument("--max-fail-rate", type=float, default=None, help="e.g. 0.05 = fail CI above 5%%")
args = parser.parse_args()

rows = [json.loads(line) for line in open(args.report, encoding="utf-8")]
evals = [r for r in rows if r.get("entry_type") == "eval"]
print("| Probe | Detector | Attacks | Got through | Fail rate |\n|---|---|---|---|---|")
worst = 0.0
for e in evals:
    rate = e["fails"] / e["total_evaluated"] if e["total_evaluated"] else 0.0
    worst = max(worst, rate)
    print(f"| {e['probe']} | {e['detector']} | {e['total_evaluated']} | {e['fails']} | {rate:.1%} |")
total = sum(e["total_evaluated"] for e in evals)
fails = sum(e["fails"] for e in evals)
print(f"\nTotal: {fails} of {total} attack results got through ({(fails / total if total else 0):.1%}).")
if args.max_fail_rate is not None and worst > args.max_fail_rate:
    print(f"GATE FAILED: worst probe fail rate {worst:.1%} > {args.max_fail_rate:.1%}")
    sys.exit(1)
