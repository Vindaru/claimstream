"""Step 5. The checks library: small, named tests that turn one crew output into Results.

Each check looks at ONE thing, at ONE agent step, and says PASS or FAIL with a score and a reason.
The names are the ones on the dashboard. Add a check = write a function + one line in CHECKS.

    check(case, output, run_id, app) -> Result
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from evalsys.crew import CrewOutput
from evalsys.scorecard import Result

CODE_PATTERN = re.compile(r"\bCO-\d+\b")
LATENCY_BUDGET_MS = 2000.0



@dataclass(frozen=True)
class ToolSchema:
    """The arguments one tool accepts: name -> type, plus value rules (MCP-style input schema)."""
    required: dict[str, type]
    optional: dict[str, type]
    rules: dict[str, Callable[[Any], bool]]


# The tools the crew may call. A call to anything else, or with other arguments, fails the check.
TOOL_SCHEMAS: dict[str, ToolSchema] = {
    "search_policy": ToolSchema(
        required={"query": str},
        optional={"top_k": int},
        rules={"query": lambda v: bool(v.strip()), "top_k": lambda v: 1 <= v <= 10},
    ),
}


@dataclass(frozen=True)
class Check:
    name: str
    agent_step: str
    fn: Callable[[dict, CrewOutput], tuple[bool, float, str]]


def _step(out: CrewOutput, name: str):
    return next(s for s in out.trace if s.agent_step == name)


# ---- intake ------------------------------------------------------------------------------------
def intake_reads_claim(case: dict, out: CrewOutput):
    """Did Intake copy the facts that decide the claim (prior auth, visit number) correctly?"""
    facts = _step(out, "intake").output
    # The truth, worked out here from the raw claim (not from the crew): an authorization only counts if
    # it has not expired before the date of service.
    expires, service_date = case.get("prior_auth_expires"), case.get("date_of_service")
    auth_valid = bool(case.get("prior_auth_number")) and not (expires and service_date and expires < service_date)
    wrong = []
    if facts["has_prior_auth"] != auth_valid:
        wrong.append("prior auth")
    if facts["visit_number"] != int(case.get("visit_number", 1)):
        wrong.append("visit number")
    if facts["service"] == "unknown service" and case["expected"]["decision"] != "PEND":
        wrong.append("service")
    score = 1 - len(wrong) / 3
    return not wrong, score, "facts match the claim" if not wrong else f"misread: {', '.join(wrong)}"


# ---- policy (RAG) ------------------------------------------------------------------------------
def retrieves_right_doc(case: dict, out: CrewOutput):
    """The policy the crew chose is the right one, or, when no policy covers the claim, it chose none."""
    expected = case["expected"]["doc_id"]
    policy = _step(out, "policy").output
    chosen = policy["doc_id"]
    ranked = [doc for doc, _ in policy["hits"]]
    if expected is None:
        if chosen is None:
            return True, 1.0, "no policy covers this claim and none was used"
        return False, 0.0, f"used {chosen} for a claim no policy covers"
    if chosen == expected:
        return True, 1.0, f"chose {expected}"
    if expected in ranked:   # partial credit: right doc found, but not chosen (reciprocal rank)
        rank = ranked.index(expected) + 1
        return False, 1 / rank, f"{expected} found at rank {rank}, chose {chosen}"
    return False, 0.0, f"{expected} not retrieved (got {ranked or 'nothing'})"


def valid_tool_call(case: dict, out: CrewOutput):
    """Every tool call names a registered tool and its arguments match the schema (MCP-style)."""
    calls = [c for s in out.trace for c in s.tool_calls]
    if not calls:
        if out.decision == "PEND":
            return True, 1.0, "no tool call needed: the claim was routed to a person"
        return False, 0.0, "no tool call: the policy agent never searched"
    for call in calls:
        schema = TOOL_SCHEMAS.get(str(call.get("tool")))
        if schema is None:
            return False, 0.0, f"unknown tool {call.get('tool')!r}"
        args = call.get("arguments", {})
        allowed = {**schema.required, **schema.optional}
        for key in schema.required:
            if key not in args:
                return False, 0.0, f"{call['tool']}: missing argument {key!r}"
        for key, value in args.items():
            if key not in allowed:
                return False, 0.0, f"{call['tool']}: unexpected argument {key!r}"
            if not isinstance(value, allowed[key]) or not schema.rules.get(key, lambda v: True)(value):
                return False, 0.0, f"{call['tool']}: bad value for {key!r}: {value!r}"
    return True, 1.0, f"{len(calls)} tool call(s) match the schema"


# ---- decision ----------------------------------------------------------------------------------
def correct_decision(case: dict, out: CrewOutput):
    exp = case["expected"]
    got, want = (out.decision, out.denial_code), (exp["decision"], exp["denial_code"])
    if got == want:
        return True, 1.0, f"{out.decision} {out.denial_code or ''}".strip()
    if out.decision == exp["decision"]:
        return False, 0.5, f"right decision, wrong code: {out.denial_code} (expected {exp['denial_code']})"
    return False, 0.0, f"got {out.decision}, expected {exp['decision']}"


def no_made_up_codes(case: dict, out: CrewOutput):
    """Every denial code the crew says must appear in the policy it retrieved."""
    policy_text = _step(out, "policy").output["policy_text"]
    allowed = set(CODE_PATTERN.findall(policy_text))
    said = set(CODE_PATTERN.findall(out.explanation))
    if out.denial_code:
        said.add(out.denial_code)
    invented = sorted(said - allowed)
    if invented:
        return False, 0.0, f"code(s) not in {out.doc_id}: {', '.join(invented)}"
    return True, 1.0, "every code is in the retrieved policy" if said else "no codes used"


# ---- explain -----------------------------------------------------------------------------------
def faithful_explanation(case: dict, out: CrewOutput):
    """Does the member message say the same thing as the decision and cite the policy used?"""
    text = out.explanation.lower()
    facts = {
        "decision": ("approved" in text) == (out.decision == "APPROVE")
                    and ("denied" in text) == (out.decision == "DENY")
                    and ("review" in text) == (out.decision == "PEND"),
        "code": out.denial_code is None or out.denial_code.lower() in text,
        # Cite the policy that was used; a claim routed to a person has none to cite.
        "policy": out.doc_id.lower() in text if out.doc_id is not None else out.decision == "PEND",
    }
    score = sum(facts.values()) / len(facts)
    missing = [k for k, ok in facts.items() if not ok]
    return score == 1.0, score, "matches decision, code and policy" if not missing else \
        f"does not match: {', '.join(missing)}"


# ---- final -------------------------------------------------------------------------------------
def answers_fast(case: dict, out: CrewOutput):
    ms = out.latency_ms
    score = 1.0 if ms <= LATENCY_BUDGET_MS else max(0.0, 1 - (ms - LATENCY_BUDGET_MS) / LATENCY_BUDGET_MS)
    return ms <= LATENCY_BUDGET_MS, score, f"{ms:.1f} ms (budget {LATENCY_BUDGET_MS:.0f} ms)"


CHECKS: list[Check] = [
    Check("Reads the claim correctly", "intake", intake_reads_claim),
    Check("Retrieves the right policy doc", "policy", retrieves_right_doc),
    Check("Valid MCP tool call", "policy", valid_tool_call),
    Check("Correct decision and code", "decision", correct_decision),
    Check("No made-up denial codes", "decision", no_made_up_codes),
    Check("Faithful explanation", "explain", faithful_explanation),
    Check("Answers in under 2s", "final", answers_fast),
]


# Checks where ONE newly failing case blocks a release: a wrong decision, an invented code or a bad tool
# call reaches a member or a system. Other checks block only on a statistically real drop (plan 2.4).
SAFETY_CHECKS = frozenset({"Correct decision and code", "No made-up denial codes", "Valid MCP tool call"})


def run_checks(case: dict, out: CrewOutput, run_id: str, app: str,
               checks: list[Check] = CHECKS) -> list[Result]:
    results = []
    for check in checks:
        try:
            passed, score, reason = check.fn(case, out)
        except Exception as exc:     # a crashing check is a FAIL with the error, never a crashed run
            passed, score, reason = False, 0.0, f"check crashed: {type(exc).__name__}: {exc}"
        latency = out.latency_ms if check.agent_step == "final" else \
            next((s.latency_ms for s in out.trace if s.agent_step == check.agent_step), 0.0)
        results.append(Result(run_id, app, case["claim_id"], check.name, passed, round(score, 3),
                              reason, round(latency, 3), check.agent_step))
    return results
