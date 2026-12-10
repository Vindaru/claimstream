"""Plan 2.4. How sure are we? Confidence intervals for pass rates and for run-to-run changes.

- wilson(): a 95% interval for one pass rate. 30/30 is not "100%, done": with 30 cases it means
  "at least ~89%". The dashboard and report show this range.
- paired_bootstrap(): is v2 really worse than v1 on the same cases, or is it noise? Resample the
  cases (the same ones for both runs), recompute the difference many times, take the middle 95%.
  If the whole interval is below zero, the drop is real.
"""
from __future__ import annotations

import math
import random

Z95 = 1.959964


def wilson(passed: int, total: int, z: float = Z95) -> tuple[float, float]:
    """95% Wilson score interval for passed/total (good for small n and for 0% or 100%)."""
    if total == 0:
        return 0.0, 1.0
    p = passed / total
    denom = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / denom
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denom
    return max(0.0, centre - half), min(1.0, centre + half)


def paired_bootstrap(base: dict[str, bool], new: dict[str, bool], rounds: int = 4000,
                     seed: int = 7) -> tuple[float, float, float]:
    """Difference in pass rate (new - base) over the cases both runs share, with a 95% interval.

    Deterministic (fixed seed), so the same two runs always give the same answer in CI.
    """
    cases = sorted(set(base) & set(new))
    if not cases:
        return 0.0, 0.0, 0.0
    diffs = [int(new[c]) - int(base[c]) for c in cases]
    mean = sum(diffs) / len(diffs)
    if all(d == diffs[0] for d in diffs):          # every case moved the same way: no spread to sample
        return mean, mean, mean
    rng = random.Random(seed)
    samples = sorted(sum(rng.choice(diffs) for _ in diffs) / len(diffs) for _ in range(rounds))
    return mean, samples[int(0.025 * rounds)], samples[int(0.975 * rounds) - 1]
