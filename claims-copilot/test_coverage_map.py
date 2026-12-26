"""docs/TEST_COVERAGE.md may only claim what exists: all 232 cases are in it, and every test it names is real.

  python -m pytest -q test_coverage_map.py
"""
import re
from collections import Counter
from pathlib import Path

import pytest

HERE = Path(__file__).parent
ROOT = HERE.parent
MAP = ROOT / "docs" / "TEST_COVERAGE.md"
CASES = {"API": 23, "ELG": 14, "DUP": 12, "PRC": 11, "DED": 17, "VIS": 7, "KAF": 11, "BOT": 24, "TOL": 10, "ACC": 19,
         "PHI": 20, "RED": 14, "RAG": 10, "EVL": 13, "PRF": 9, "UI": 9, "OPS": 9}
SETS = {"golden": ("golden_set.jsonl", "golden_holdout.jsonl"), "rag": ("rag_cases.jsonl",),
        "guardrail": ("guardrail_cases.jsonl",)}

pytestmark = pytest.mark.skipif(not MAP.exists(), reason="needs the whole repository, not only the copilot image")


def rows():
    found = re.findall(r"^\| ([A-Z]+-\d+) \| .*? \| (\w[\w ]*) \| (.*) \|$", MAP.read_text(encoding="utf-8"), re.M)
    return [(case, state, re.findall(r"`([^`]+)`", proof)) for case, state, proof in found]


def exists(name):
    kind, _, rest = name.partition(":")
    if kind in SETS:
        return any(f'"id": "{rest}"' in (HERE / file).read_text(encoding="utf-8") for file in SETS[kind])
    if kind == "e2e":
        tests = "".join(f.read_text(encoding="utf-8") for f in (HERE / "e2e" / "tests").glob("*.ts"))
        return f"test('{rest}'" in tests
    if kind == "ci":
        return f"name: {rest}" in (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    if "::" in name:
        file, test = name.split("::")
        return (HERE / file).exists() and f"def {test}(" in (HERE / file).read_text(encoding="utf-8")
    cls, _, method = name.partition(".")
    files = list(ROOT.glob(f"*/src/test/java/**/{cls}.java"))
    return bool(files) and f"void {method}(" in files[0].read_text(encoding="utf-8")


def test_every_case_is_listed_once():
    assert sorted(case for case, _, _ in rows()) == sorted(
        f"{area}-{n:02d}" for area, count in CASES.items() for n in range(1, count + 1))


def test_every_test_named_in_the_map_exists():
    assert not [(case, name) for case, _, names in rows() for name in names if not exists(name)]


def test_the_map_claims_nothing_without_a_test_and_counts_right():
    assert not [case for case, state, names in rows() if state in ("Automated", "Partly", "Live model") and not names]
    counts = Counter(state for _, state, _ in rows())
    summary = dict(re.findall(r"^\| (\w[\w ]*) \| (\d+) \| ", MAP.read_text(encoding="utf-8"), re.M))
    assert summary == {state: str(n) for state, n in counts.items()}
