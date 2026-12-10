import pytest

from evalsys.stats import paired_bootstrap, wilson


def test_wilson_is_honest_about_small_samples():
    low, high = wilson(30, 30)
    assert high == 1.0 and 0.88 < low < 0.90          # 30/30 means "at least ~89%", not "100%"
    low6, _ = wilson(6, 6)
    assert low6 < 0.65                                 # 6/6 tells you very little
    assert wilson(0, 0) == (0.0, 1.0)


def test_one_flip_in_thirty_is_not_significant():
    base = {f"c{i}": True for i in range(30)}
    new = {**base, "c0": False}
    mean, low, high = paired_bootstrap(base, new)
    assert mean == pytest.approx(-1 / 30) and low < 0 <= high


def test_many_flips_are_significant_and_deterministic():
    base = {f"c{i}": True for i in range(30)}
    new = {**base, **{f"c{i}": False for i in range(6)}}
    first = paired_bootstrap(base, new)
    assert first[2] < 0                                # whole interval below zero: a real drop
    assert paired_bootstrap(base, new) == first        # same seed, same answer


def test_identical_runs_have_zero_difference():
    runs = {f"c{i}": i % 2 == 0 for i in range(10)}
    assert paired_bootstrap(runs, runs) == (0.0, 0.0, 0.0)
