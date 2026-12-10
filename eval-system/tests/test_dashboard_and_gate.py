from evalsys import dashboard
from evalsys.controller import evaluate, headline, run_apps
from evalsys.crew import load_claims
from evalsys.gate import gate
from evalsys.gate import main as gate_main
from evalsys.history import RunStore

CASES = load_claims()


def run(run_id, model):
    return evaluate(run_id, run_apps(CASES, ["claims-crew"], model))


def test_gate_passes_v1_and_blocks_v2():
    v1, v2 = run("v1", "fake-llm-v1"), run("v2", "fake-llm-v2")
    assert gate(v1, v1) == []
    problems = gate(v2, v1)
    assert any("No made-up denial codes" in p and "floor" in p for p in problems)
    assert any("regressed" in p for p in problems)


def test_gate_exit_codes_and_github_summary(tmp_path, monkeypatch):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert gate_main(["--model", "fake-llm-v1"]) == 0
    assert gate_main(["--model", "fake-llm-v2"]) == 1
    assert "✅ passed" in summary.read_text() and "❌ blocked" in summary.read_text()


def test_dashboard_renders_tiles_chart_and_checks(tmp_path, monkeypatch):
    store = RunStore(tmp_path / "runs")
    for run_id, model in (("v1", "fake-llm-v1"), ("v2", "fake-llm-v2")):
        card = run(run_id, model)
        store.save(card, model, headline(card))
    monkeypatch.setattr(dashboard, "RunStore", lambda: store)
    page = dashboard.main(["--runs", "v1", "v2", "--out", str(tmp_path / "d.html")]).read_text()
    for text in ("Accuracy", "Faithfulness", "Latency p95", "Score per eval step, v1 vs v2",
                 "No made-up denial codes", "code(s) not in POL-001: CO-4", "<svg"):
        assert text in page
    assert page.count('class="bar"') == 10           # 5 steps x 2 runs
