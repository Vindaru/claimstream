"""COPILOT_PROMPT picks the system prompt, and the evals test the same one that is served."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import claims_agent
import eval_harness

HERE = Path(__file__).parent


def served_prompt(monkeypatch, **kwargs):
    seen = []
    monkeypatch.setattr(claims_agent, "_run_agent",
                        lambda q, m, c, t, prompt, history: seen.append(prompt) or ("ok", {"messages": []}))
    claims_agent.ask("Status of CLM-5001?", member_id="M-1001", fake=True, **kwargs)
    return seen[0]


def test_ask_uses_the_configured_prompt(monkeypatch):
    monkeypatch.setattr(claims_agent, "PROMPT_VERSION", "v2")
    assert served_prompt(monkeypatch) == claims_agent.SYSTEM_PROMPT_V2
    assert served_prompt(monkeypatch, prompt_version="v1") == claims_agent.SYSTEM_PROMPT


def test_the_eval_harness_tests_the_configured_prompt(monkeypatch):
    seen = []
    monkeypatch.setattr(claims_agent, "PROMPT_VERSION", "v2")
    monkeypatch.setattr(claims_agent, "_run_agent",
                        lambda q, m, c, t, prompt, history: seen.append(prompt) or ("ok", {"messages": []}))
    case = json.loads((HERE / "golden_set.jsonl").read_text().splitlines()[0])
    eval_harness.run_case(case, 1, False, False, 0.7)
    assert seen == [claims_agent.SYSTEM_PROMPT_V2]


@pytest.mark.parametrize("value, ok", [("v2", True), ("", True), ("v9", False)])
def test_a_misspelled_prompt_stops_the_server_at_startup(value, ok):
    done = subprocess.run([sys.executable, "-c", "import claims_agent; print(claims_agent.PROMPT_VERSION)"], cwd=HERE,
                          env={**os.environ, "COPILOT_PROMPT": value}, capture_output=True, text=True)
    assert (done.returncode == 0) is ok
    assert done.stdout.strip() == ({"v2": "v2", "": "v3"}.get(value, ""))
