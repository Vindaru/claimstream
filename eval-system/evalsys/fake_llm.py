"""Step 4. A fake LLM: same answer every time, no network, no bill.

Each method is one "prompt" an agent would send to a real model. A real model (Claude, a fine-tuned
model) can replace this class later as long as it has the same methods: the agents and the eval
system do not change. That swap is what Step 8 compares (base vs tuned).
"""
from __future__ import annotations

import re

# CPT code -> what the service is. A real LLM would read the claim; the fake one looks it up.
CPT_SERVICES = {"73721": "MRI of a joint", "70553": "MRI of the brain", "99283": "emergency room visit",
                "99284": "emergency room visit", "97110": "physical therapy visit"}
EMERGENCY_SIGNS = ("chest pain", "fracture", "stroke", "bleeding", "shortness of breath")


class FakeLLM:
    name = "fake-llm-v1"

    def extract(self, claim: dict) -> dict:
        """Intake prompt: 'Turn this raw claim into clean facts.'"""
        diagnosis = claim.get("diagnosis", "").lower()
        return {
            "claim_id": claim["claim_id"],
            "service": CPT_SERVICES.get(claim["cpt"], "unknown service"),
            "has_prior_auth": bool(claim.get("prior_auth_number")),
            "visit_number": int(claim.get("visit_number", 1)),
            "is_emergency": any(sign in diagnosis for sign in EMERGENCY_SIGNS),
            "diagnosis": diagnosis,
        }

    def write_query(self, facts: dict) -> str:
        """Policy prompt: 'What should we search the policy docs for?'"""
        words = [facts["service"]]
        if facts["service"].startswith("MRI"):
            words.append("prior authorization" if not facts["has_prior_auth"] else "authorization on file")
        if "physical therapy" in facts["service"]:
            words.append(f"visit {facts['visit_number']} limit")
        if "emergency" in facts["service"]:
            words.append(facts["diagnosis"])
        return ", ".join(words)

    def decide(self, facts: dict, policy_text: str) -> dict:
        """Decision prompt: 'Given these facts and this policy, approve or deny? Which code?'"""
        code_match = re.search(r"\*\*(CO-\d+)\*\*", policy_text)
        code = code_match.group(1) if code_match else None
        text = policy_text.lower()
        if "prior authorization" in text and not facts["has_prior_auth"]:
            return {"decision": "DENY", "denial_code": code, "rule": "prior authorization is missing"}
        limit = re.search(r"maximum of (\d+) visits", text)
        if limit and facts["visit_number"] > int(limit.group(1)):
            return {"decision": "DENY", "denial_code": code,
                    "rule": f"visit {facts['visit_number']} is over the {limit.group(1)}-visit limit"}
        if "non-emergency" in text and not facts["is_emergency"]:
            return {"decision": "DENY", "denial_code": code, "rule": "the visit was not an emergency"}
        return {"decision": "APPROVE", "denial_code": None, "rule": "policy conditions met"}

    def explain(self, facts: dict, decision: dict, doc_id: str) -> str:
        """Explain prompt: 'Tell the member, in plain English, what happened and why.'"""
        if decision["decision"] == "APPROVE":
            return (f"Claim {facts['claim_id']} for your {facts['service']} is approved: "
                    f"{decision['rule']} under policy {doc_id}.")
        return (f"Claim {facts['claim_id']} for your {facts['service']} is denied with code "
                f"{decision['denial_code']} because {decision['rule']} (policy {doc_id}).")
