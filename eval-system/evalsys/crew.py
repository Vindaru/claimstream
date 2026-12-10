"""Step 4. The multi-agent claims crew: Intake -> Policy -> Decision -> Explain.

Every agent writes a StepRecord (what it got, what it gave back, how long it took, which tools it
called). The crew returns the final answer AND the full trace, because the eval system scores every
step, not only the last one.

    python -m evalsys.crew CLM-6001
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from evalsys.doc_store import DocStore, get_doc_store
from evalsys.fake_llm import FakeLLM
from evalsys.retriever import Retriever

CLAIMS_FILE = Path(__file__).resolve().parent.parent / "data" / "claims.jsonl"

# Below this BM25 score a hit is a coincidence (a shared common word), not the policy for the claim.
# Measured on the golden set: real matches score >= 3.9, coincidental ones <= 1.7.
MIN_RELEVANCE = 2.5


@dataclass
class StepRecord:
    agent_step: str                 # "intake" | "policy" | "decision" | "explain"
    input: dict
    output: dict
    latency_ms: float
    tool_calls: list[dict] = field(default_factory=list)   # e.g. {"tool": "search_policy", "arguments": {...}}


@dataclass
class CrewOutput:
    claim_id: str
    decision: str                   # "APPROVE" | "DENY" | "PEND" (a person reviews)
    denial_code: str | None
    doc_id: str | None              # the policy the decision rests on
    explanation: str
    trace: list[StepRecord]
    model: str

    @property
    def latency_ms(self) -> float:
        return sum(s.latency_ms for s in self.trace)

    def to_dict(self) -> dict:
        """JSON-ready, so the output (and its whole trace) can travel over Kafka."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> CrewOutput:
        return cls(**{**data, "trace": [StepRecord(**s) for s in data["trace"]]})


def _timed(fn, *args):
    start = time.perf_counter()
    out = fn(*args)
    return out, (time.perf_counter() - start) * 1000


class ClaimsCrew:
    def __init__(self, llm=None, store: DocStore | None = None) -> None:
        self.llm = llm or FakeLLM()
        self.store = store or get_doc_store()
        self.retriever = Retriever(self.store)

    # --- the four agents -------------------------------------------------------------------
    def intake(self, claim: dict) -> StepRecord:
        facts, ms = _timed(self.llm.extract, claim)
        return StepRecord("intake", {"claim": claim}, facts, ms)

    def policy(self, facts: dict) -> StepRecord:
        start = time.perf_counter()
        if facts["service"] == "unknown service":
            # Nothing to search for: route to a person instead of guessing a policy.
            out: dict = {"query": "", "doc_id": None, "hits": [], "policy_text": "", "routed": "unknown service"}
            return StepRecord("policy", {"facts": facts}, out, (time.perf_counter() - start) * 1000, [])
        query = self.llm.write_query(facts)
        call = {"tool": "search_policy", "arguments": {"query": query, "top_k": 3}}
        hits = self.retriever.search(query, top_k=3)
        doc_id = hits[0].doc_id if hits and hits[0].score >= MIN_RELEVANCE else None
        out = {"query": query, "doc_id": doc_id, "hits": [[h.doc_id, h.score] for h in hits],
               "policy_text": self.store.read(doc_id) if doc_id else ""}
        if doc_id is None:
            out["routed"] = f"no hit above the relevance minimum {MIN_RELEVANCE}"
        return StepRecord("policy", {"facts": facts}, out, (time.perf_counter() - start) * 1000, [call])

    def decision(self, facts: dict, policy_text: str) -> StepRecord:
        decided, ms = _timed(self.llm.decide, facts, policy_text)
        return StepRecord("decision", {"facts": facts, "policy_text": policy_text}, decided, ms)

    def explain(self, facts: dict, decided: dict, doc_id: str | None) -> StepRecord:
        text, ms = _timed(self.llm.explain, facts, decided, doc_id)
        return StepRecord("explain", {"facts": facts, "decision": decided, "doc_id": doc_id},
                          {"explanation": text}, ms)

    # --- the crew --------------------------------------------------------------------------
    def run(self, claim: dict) -> CrewOutput:
        intake = self.intake(claim)
        policy = self.policy(intake.output)
        decision = self.decision(intake.output, policy.output["policy_text"])
        explain = self.explain(intake.output, decision.output, policy.output["doc_id"])
        return CrewOutput(
            claim_id=claim["claim_id"], decision=decision.output["decision"],
            denial_code=decision.output["denial_code"], doc_id=policy.output["doc_id"],
            explanation=explain.output["explanation"], trace=[intake, policy, decision, explain],
            model=getattr(self.llm, "name", type(self.llm).__name__))


def load_claims(path: Path = CLAIMS_FILE) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


if __name__ == "__main__":
    import sys

    wanted = set(sys.argv[1:])
    crew = ClaimsCrew()
    for claim in load_claims():
        if wanted and claim["claim_id"] not in wanted:
            continue
        out = crew.run(claim)
        print(f"\n{out.claim_id}: {out.decision} {out.denial_code or ''}  ({out.latency_ms:.2f} ms, {out.model})")
        for step in out.trace:
            shown = {k: v for k, v in step.output.items() if k != "policy_text"}
            print(f"  {step.agent_step:<9}{step.latency_ms:6.2f} ms  {json.dumps(shown)[:110]}")
        print(f"  says:    {out.explanation}")
