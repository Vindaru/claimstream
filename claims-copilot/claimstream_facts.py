"""All data here is synthetic: invented people, IDs and dates. No real PHI.

The source of truth: what ClaimStream's rules engine (M2) decided. No AI here, just facts.

The copilot may only explain these facts. The golden set is built from them too, so every expected answer
comes from the real engine, never from an LLM's guess.

The data is in sample_facts.json: the answer key for offline tests and evals. The running stack reads its own database
instead (claims_source.py), and the lifecycle tests check that the two agree.
"""
import json
from pathlib import Path

_FACTS = json.loads(Path(__file__).with_name("sample_facts.json").read_text(encoding="utf-8"))
CLAIMS, NEXT_STEPS, MEMBERS = _FACTS["claims"], _FACTS["next_steps"], _FACTS["members"]
