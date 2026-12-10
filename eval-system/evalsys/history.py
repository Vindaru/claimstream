"""Step 8. Run history: every run is saved, and any two runs can be compared.

    runs/v1.json, runs/v2.json, ...   (one file per run: meta, headline tiles, every Result)

compare(base, new) answers the release question: "is v2 at least as good as v1, check by check?"
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from evalsys.checks import SAFETY_CHECKS
from evalsys.scorecard import Result, Scorecard
from evalsys.stats import paired_bootstrap

RUNS_DIR = Path(__file__).resolve().parent.parent / "runs"


def _git_sha() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
    except Exception:
        return "unknown"


class RunStore:
    def __init__(self, folder: Path | str = RUNS_DIR) -> None:
        self.folder = Path(folder)

    def save(self, card: Scorecard, model: str, headline: dict) -> Path:
        self.folder.mkdir(parents=True, exist_ok=True)
        path = self.folder / f"{card.run_id}.json"
        record = {"run_id": card.run_id, "model": model, "git_sha": _git_sha(),
                  "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
                  "headline": headline, "results": card.to_rows()}
        path.write_text(json.dumps(record, indent=1) + "\n")
        return path

    def load(self, run_id: str) -> tuple[dict, Scorecard]:
        path = self.folder / f"{run_id}.json"
        if not path.exists():
            raise SystemExit(f"no saved run {run_id!r} in {self.folder} (save one with --save)")
        record = json.loads(path.read_text())
        card = Scorecard(run_id, [Result(**row) for row in record["results"]])
        return record, card

    def list_runs(self) -> list[dict]:
        runs = [json.loads(p.read_text()) for p in sorted(self.folder.glob("*.json"))]
        for r in runs:
            r.pop("results", None)
        return sorted(runs, key=lambda r: r["created_at"])


@dataclass
class Comparison:
    base: str
    new: str
    checks: dict[str, tuple[float, float]] = field(default_factory=dict)   # check -> (base, new) pass rate
    steps: dict[str, tuple[float, float]] = field(default_factory=dict)    # step -> (base, new) avg score
    newly_failing: list[Result] = field(default_factory=list)              # passed in base, fails in new
    fixed: list[Result] = field(default_factory=list)                      # failed in base, passes in new
    change: dict[str, tuple[float, float, float]] = field(default_factory=dict)  # check -> (diff, low, high)

    def _safety_hit(self, check: str) -> bool:
        return check in SAFETY_CHECKS and any(r.check == check for r in self.newly_failing)

    @property
    def regressions(self) -> list[str]:
        """Blocking: a safety check with any new failure, or a drop whose whole 95% interval is below 0."""
        return [c for c, (b, n) in self.checks.items()
                if n < b and (self._safety_hit(c) or self.change.get(c, (0, 0, 0))[2] < 0)]

    @property
    def warnings(self) -> list[str]:
        """Lower than before, but within noise: shown, not blocking."""
        return [c for c, (b, n) in self.checks.items() if n < b and c not in self.regressions]

    @property
    def ok(self) -> bool:
        return not self.regressions


def compare(base: Scorecard, new: Scorecard) -> Comparison:
    cmp = Comparison(base.run_id, new.run_id)
    for check in dict.fromkeys(r.check for r in base.results + new.results):
        cmp.checks[check] = (round(base.pass_rate(check), 3), round(new.pass_rate(check), 3))
    b_steps, n_steps = base.by_step(), new.by_step()
    for step in dict.fromkeys([*b_steps, *n_steps]):
        cmp.steps[step] = (round(b_steps.get(step, 0.0), 3), round(n_steps.get(step, 0.0), 3))
    for check in cmp.checks:
        b = {f"{r.app}/{r.case_id}": r.passed for r in base.results if r.check == check}
        n = {f"{r.app}/{r.case_id}": r.passed for r in new.results if r.check == check}
        cmp.change[check] = tuple(round(x, 3) for x in paired_bootstrap(b, n))  # type: ignore[assignment]
    before = {(r.app, r.case_id, r.check): r.passed for r in base.results}
    for r in new.results:
        was = before.get((r.app, r.case_id, r.check))
        if was is True and not r.passed:
            cmp.newly_failing.append(r)
        elif was is False and r.passed:
            cmp.fixed.append(r)
    return cmp


def print_comparison(cmp: Comparison) -> None:
    print(f"\nCOMPARE  {cmp.base} -> {cmp.new}")
    for check, (b, n) in cmp.checks.items():
        diff, low, high = cmp.change.get(check, (0.0, 0.0, 0.0))
        flag = ("REGRESSED" if check in cmp.regressions else "lower, within noise" if check in cmp.warnings
                else "improved" if n > b else "")
        ci = f"change {diff:+.0%} [{low:+.0%}, {high:+.0%}]" if n != b else ""
        print(f"  {check:<32} {b:5.0%} -> {n:5.0%}  {ci:<28} {flag}")
    print("  score per eval step: " + "  ".join(f"{s} {b:.2f}->{n:.2f}" for s, (b, n) in cmp.steps.items()))
    for r in cmp.newly_failing:
        print(f"  NEW FAIL  {r.case_id} [{r.agent_step}] {r.check}: {r.reason}")
    for r in cmp.fixed:
        print(f"  FIXED     {r.case_id} [{r.agent_step}] {r.check}")
    verdict = "OK, no regressions" if cmp.ok else f"{len(cmp.regressions)} check(s) regressed"
    if cmp.warnings:
        verdict += f"; {len(cmp.warnings)} lower but within noise (not blocking)"
    print(f"  verdict: {verdict}")
