"""Where the copilot's tools read facts from.

  file (default)  the 5 fixed sample decisions in claimstream_facts.py: offline tests, evals and demos, no services
  http            the live Adjudication Service (ADJUDICATION_URL, e.g. http://localhost:8081): the decisions the
                  rules engine actually saved for claims submitted through the Intake API

Either way the tools get the same shape back, so the agent, the authorization check and the graders don't care
which one is behind them. The copilot only READS decisions; it can never change one.
"""
import os

import httpx

import auth
from claimstream_facts import CLAIMS, MEMBERS, NEXT_STEPS
from tracing import remember_name


class SourceUnavailable(Exception):
    """The claims system didn't answer. Never reported to the user as "not found", which would be a wrong fact."""


class FileSource:
    name = "file"

    def claim(self, claim_id):
        claim = CLAIMS.get(claim_id)
        return claim and self._with_next_step(claim)

    @staticmethod
    def _with_next_step(claim):
        step = NEXT_STEPS.get(claim["reason_code"])
        return {**claim, "next_step": step} if step else claim

    def claims_of(self, member_id):
        """The member's claims, newest first."""
        return [{"claim_id": claim_id, **self._with_next_step(claim)}
                for claim_id, claim in sorted(CLAIMS.items(), reverse=True)
                if claim["member_id"] == member_id]

    def member(self, member_id):
        return MEMBERS.get(member_id)


class HttpSource:
    name = "http"

    def __init__(self, base_url, timeout=5.0, client=None):
        self.base_url = base_url.rstrip("/")
        self.client = client or httpx.Client(timeout=timeout)

    @staticmethod
    def _sign_in():
        """The decisions API only answers signed-in services and staff. A fresh one-minute token per call."""
        return {"Authorization": f"Bearer {auth.issue('service', ttl_s=60)}"}

    def _get(self, path):
        try:
            response = self.client.get(f"{self.base_url}{path}", headers=self._sign_in())
        except httpx.HTTPError as error:
            raise SourceUnavailable(str(error)) from error
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise SourceUnavailable(f"HTTP {response.status_code} from {path}")
        return response.json()

    def claim(self, claim_id):
        d = self._get(f"/api/v1/decisions/{claim_id}")
        return None if d is None else self._shape(d)

    def claims_of(self, member_id):
        """The member's latest claims, newest first."""
        return [self._shape(d) for d in self._get(f"/api/v1/members/{member_id}/decisions") or []]

    @staticmethod
    def _shape(d):
        paid = d["status"] == "PAID"
        explanation = d.get("message") or ""
        if paid:
            explanation = (f"Allowed ${d['allowed']:.2f}: the plan paid ${d['planPays']:.2f} and the member owes "
                           f"${d['memberPays']:.2f}.")
        if d.get("duplicateOf"):
            explanation += f". The original claim is {d['duplicateOf']}, which was paid."
        return {"claim_id": d["claimId"], "member_id": d["memberId"], "status": d["status"],
                "reason_code": d.get("reasonCode") or None, "explanation": explanation,
                "allowed": d.get("allowed"), "plan_paid": d.get("planPays"), "member_owes": d.get("memberPays"),
                "date_of_service": d.get("dateOfService"), "decided_at": d.get("adjudicatedAt"),
                **({"next_step": d["nextStep"]} if d.get("nextStep") else {})}

    def member(self, member_id):
        m = self._get(f"/api/v1/members/{member_id}/benefits")
        if m is None:
            return None
        remember_name(m["name"])  # so traces mask it
        out = {"name": m["name"], "plan": m["plan"], "deductible": m["deductible"],
               "deductible_met": m["deductibleMet"], "deductible_remaining": m["deductibleRemaining"],
               "plan_pays_after_deductible": m["planPaysAfterDeductible"],
               "member_coinsurance": m["memberCoinsurance"]}
        if m.get("planYear"):  # amounts are per calendar year
            out["plan_year"] = m["planYear"]
        if m.get("coverageEnd"):
            out["coverage_end"] = m["coverageEnd"]
        return out


def from_env():
    url = os.getenv("ADJUDICATION_URL")
    if os.getenv("CLAIMS_SOURCE", "http" if url else "file") == "http":
        if not url:
            raise RuntimeError("CLAIMS_SOURCE=http needs ADJUDICATION_URL, e.g. http://localhost:8081")
        return HttpSource(url)
    return FileSource()


SOURCE = from_env()
