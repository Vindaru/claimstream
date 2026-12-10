"""Step 6. The registry: which apps and which models the controller knows about.

An app is anything that takes a claim and returns a CrewOutput. A model is anything with the four
FakeLLM methods. Adding one is one line here; the controller and the checks do not change.
"""
from __future__ import annotations

from collections.abc import Callable

from evalsys.crew import ClaimsCrew
from evalsys.fake_llm import FakeLLM, FakeLLMv2

MODELS: dict[str, Callable[[], object]] = {
    "fake-llm-v1": FakeLLM,      # base model
    "fake-llm-v2": FakeLLMv2,    # new version with planted regressions
    # A real or fine-tuned model plugs in here, e.g. "tuned-v1": lambda: MyTunedModel(endpoint=...).
    # Run it with --model tuned-v1 and compare against the base run: same checks, same report.
}

APPS: dict[str, Callable[[object], ClaimsCrew]] = {
    "claims-crew": lambda llm: ClaimsCrew(llm=llm),
}

DEFAULT_APP, DEFAULT_MODEL = "claims-crew", "fake-llm-v1"


def build(app: str = DEFAULT_APP, model: str = DEFAULT_MODEL) -> ClaimsCrew:
    if app not in APPS:
        raise SystemExit(f"unknown app {app!r}; known: {', '.join(APPS)}")
    if model not in MODELS:
        raise SystemExit(f"unknown model {model!r}; known: {', '.join(MODELS)}")
    return APPS[app](MODELS[model]())
