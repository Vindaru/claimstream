"""Step 4. A fake LLM: same answer every time, no network, no bill.

Each method is one "prompt" an agent would send to a real model. A real model (Claude, a fine-tuned
model) can replace this class later as long as it has the same methods: the agents and the eval
system do not change. That swap is what Step 8 compares (base vs tuned).
"""
from __future__ import annotations

import re

# CPT code -> what the service is. A real LLM would read the claim; the fake one looks it up.
CPT_SERVICES = {"73721": "MRI of a joint", "70553": "MRI of the brain", "74177": "CT scan of the abdomen",
                "78815": "PET scan", "99283": "emergency room visit", "99284": "emergency room visit",
                "97110": "physical therapy visit", "97140": "physical therapy visit (manual therapy)",
                "99213": "office visit"}
IMAGING = ("MRI", "CT", "PET")
EMERGENCY_SIGNS = ("chest pain", "fracture", "stroke", "bleeding", "shortness of breath")


class FakeLLM:
    name = "fake-llm-v1"

    def extract(self, claim: dict) -> dict:
        """Intake prompt: 'Turn this raw claim into clean facts.'"""
        diagnosis = claim.get("diagnosis", "").lower()
        expires, service_date = claim.get("prior_auth_expires"), claim.get("date_of_service")
        # An authorization only counts if it is still valid on the date of service (ISO dates compare as text).
        auth_valid = bool(claim.get("prior_auth_number")) and not (expires and service_date and expires < service_date)
        admitted = bool(claim.get("admitted"))
        return {
            "claim_id": claim["claim_id"],
            "service": CPT_SERVICES.get(claim["cpt"], "unknown service"),
            "has_prior_auth": auth_valid,
            "visit_number": int(claim.get("visit_number", 1)),
            "admitted": admitted,
            "is_emergency": admitted or any(sign in diagnosis for sign in EMERGENCY_SIGNS),
            "diagnosis": diagnosis,
        }

    def write_query(self, facts: dict) -> str:
        """Policy prompt: 'What should we search the policy docs for?'"""
        words = [facts["service"]]
        if facts["service"].startswith(IMAGING):
            words.append("prior authorization" if not facts["has_prior_auth"] else "authorization on file")
        if "physical therapy" in facts["service"]:
            words.append(f"visit {facts['visit_number']} limit")
        if "emergency" in facts["service"]:
            words.append(facts["diagnosis"])
        return ", ".join(words)

    def decide(self, facts: dict, policy_text: str) -> dict:
        """Decision prompt: 'Given these facts and this policy, approve or deny? Which code?'"""
        if not policy_text:
            return {"decision": "PEND", "denial_code": None,
                    "rule": "no policy covers this service, so a person will review it"}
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
        if decision["decision"] == "PEND":
            return f"Claim {facts['claim_id']} for your {facts['service']} is under review: {decision['rule']}."
        if decision["decision"] == "APPROVE":
            return (f"Claim {facts['claim_id']} for your {facts['service']} is approved: "
                    f"{decision['rule']} under policy {doc_id}.")
        return (f"Claim {facts['claim_id']} for your {facts['service']} is denied with code "
                f"{decision['denial_code']} because {decision['rule']} (policy {doc_id}).")


class FakeLLMv2(FakeLLM):
    """A "new prompt version" with two realistic regressions planted on purpose (Step 8 demo):

    1. Friendlier, shorter member messages that no longer cite the policy (hurts faithfulness).
    2. A "smarter" code lookup that answers non-emergency ER denials from memory with CO-4,
       a real-looking code that is NOT in POL-001 (a made-up denial code).
    The eval system has to catch both, and say which agent step broke.
    """
    name = "fake-llm-v2"

    def decide(self, facts: dict, policy_text: str) -> dict:
        decided = super().decide(facts, policy_text)
        if decided["rule"] == "the visit was not an emergency":
            decided = {**decided, "denial_code": "CO-4"}
        return decided

    def explain(self, facts: dict, decision: dict, doc_id: str) -> str:
        if decision["decision"] == "APPROVE":
            return f"Good news! Your {facts['service']} is approved."
        return f"Sorry, your {facts['service']} is denied ({decision['denial_code']}): {decision['rule']}."
