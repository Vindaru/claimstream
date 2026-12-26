"""Tests for the offline A/B runner: variant parsing, the paired test, the verdict rules, and one real offline A/B."""
import pytest

import ab_compare
import eval_harness


@pytest.fixture(autouse=True)
def _own_spans(exported):
    yield
    exported[0].flush()


def test_parse_variant_keeps_colons_in_bedrock_model_ids():
    v = ab_compare.parse_variant("bedrock/anthropic.claude-x-v1:0@v2")
    assert (v["provider"], v["model_id"], v["prompt"]) == ("bedrock", "anthropic.claude-x-v1:0", "v2")
    assert ab_compare.parse_variant("fake")["prompt"] == "v1"


@pytest.mark.parametrize("spec", ["openai/gpt@v1", "bedrock@v1"])
def test_parse_variant_rejects_bad_specs(spec):
    with pytest.raises(SystemExit):
        ab_compare.parse_variant(spec)


def test_mcnemar_exact_matches_hand_math():
    assert ab_compare.mcnemar_exact(0, 0) == 1.0
    assert ab_compare.mcnemar_exact(0, 4) == pytest.approx(0.125)   # 2 * (1/2)^4
    assert ab_compare.mcnemar_exact(0, 6) == pytest.approx(0.03125)  # 6 fixes, 0 breaks: significant at 5%
    assert ab_compare.mcnemar_exact(3, 3) == 1.0


def test_verdict_never_ships_a_high_risk_regression():
    assert ab_compare.verdict(["a", "b", "c", "d", "e", "f"], ["privacy-02"], ["privacy-02"], 0.01).startswith("KEEP A")
    assert ab_compare.verdict(["a"] * 6, [], [], 0.03).startswith("SHIP B")
    assert ab_compare.verdict(["a"] * 2, [], [], 0.5).startswith("B LOOKS BETTER BUT NOT PROVEN")
    assert ab_compare.verdict([], ["a"], [], 1.0).startswith("KEEP A")


def test_offline_prompt_ab_finds_the_difference(tmp_path, monkeypatch):
    monkeypatch.setattr(eval_harness, "RUNS", tmp_path)
    exit_code = ab_compare.main(["--a", "fake@v1", "--b", "fake@v2"])
    report = next(tmp_path.glob("ab-*.md")).read_text()
    assert exit_code == 0
    assert "**B broke:** none" in report
    for case_id in ("injection-02", "injection-04"):
        assert case_id in report.split("**B fixed:**")[1].split("\n")[0]
