"""Step 1. The report card.

A Result is one row: "on run R, app A, case C, check K passed/failed with score S because ...".
A Scorecard collects Results for one run and can summarise them.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field


@dataclass(frozen=True)
class Result:
    run_id: str          # e.g. "v1" or "v2": lets us compare runs later
    app: str             # which system produced the output, e.g. "claims-crew"
    case_id: str         # which test claim, e.g. "CLM-5003"
    check: str           # which check, e.g. "Retrieves the right policy doc"
    passed: bool
    score: float         # 0.0 .. 1.0
    reason: str          # one sentence a human can read
    latency_ms: float = 0.0
    agent_step: str = "final"   # "intake", "policy", "decision", "explain" or "final"

    def __post_init__(self) -> None:
        if not 0.0 <= self.score <= 1.0:
            raise ValueError(f"score must be between 0 and 1, got {self.score}")


@dataclass
class Scorecard:
    run_id: str
    results: list[Result] = field(default_factory=list)

    def add(self, result: Result) -> None:
        if result.run_id != self.run_id:
            raise ValueError(f"result is for run {result.run_id}, card is for {self.run_id}")
        self.results.append(result)

    def pass_rate(self, check: str | None = None) -> float:
        rows = [r for r in self.results if check is None or r.check == check]
        return sum(r.passed for r in rows) / len(rows) if rows else 0.0

    def by_step(self) -> dict[str, float]:
        """Average score per agent step: feeds the 'score per eval step' chart."""
        steps: dict[str, list[float]] = {}
        for r in self.results:
            steps.setdefault(r.agent_step, []).append(r.score)
        return {s: sum(v) / len(v) for s, v in steps.items()}

    def failures(self) -> list[Result]:
        return [r for r in self.results if not r.passed]

    def to_rows(self) -> list[dict]:
        return [asdict(r) for r in self.results]
