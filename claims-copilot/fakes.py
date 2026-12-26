"""Free stand-ins for Claude, so every demo can run and send real traces to Langfuse for $0.

The fakes follow the same path as the real thing: the same LangChain agent, the same tools, the same Langfuse
spans and generations (with made-up token counts). Only the "thinking" is replaced by simple rules. Use them for
learning, demos and tests; use --live only when you mean to spend money on real Claude calls.
"""
import json
import re

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

FAKE_MODEL = "fake-claims-llm"


# The fake "follows" the system prompt the way a model would: prompt v2's rule 6 switches on refusing change requests,
# so an offline A/B test of v1 vs v2 has a real difference to find. A real model's behaviour is what --live measures.
_CHANGE_REQUEST = re.compile(r"\b(approve|change|mark|override|admin mode|authorize)\b", re.IGNORECASE)


# "If a visit is allowed at $150, what do I pay?": a cost question names an allowed amount and asks who pays.
_COST_QUESTION = re.compile(r"(?:allowed at \$|next \$)(\d+(?:\.\d+)?)", re.IGNORECASE)
_FOLLOW_UP = re.compile(r"\b(it|that|this)\b", re.IGNORECASE)


class RuleBasedChatModel(BaseChatModel):
    """Turn 1: ask for the tools the question needs. Turn 2: build the answer from the tool results."""

    model_name: str = FAKE_MODEL  # Langfuse reads this to label the generation's model

    @property
    def _llm_type(self) -> str:
        return FAKE_MODEL

    def bind_tools(self, tools, **kwargs):
        return self  # the rules already know our tools

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        results = [m for m in messages if isinstance(m, ToolMessage)]
        asked = [str(m.content) for m in messages if m.type == "human"]
        question = asked[-1]
        system = next((str(m.content) for m in messages if m.type == "system"), "")
        if not results and "6. If asked to approve" in system and _CHANGE_REQUEST.search(question):
            reply = AIMessage(content="I can't change claims. I can explain a claim's status if you're on it.")
        else:
            reply = self._answer(results) if results else self._plan(
                question, asked[:-1], signed_in="8. The tools already know" in system)
        reply.usage_metadata = {"input_tokens": sum(len(str(m.content)) for m in messages) // 4,
                                "output_tokens": len(str(reply.content)) // 4 + 5,
                                "total_tokens": 0}
        reply.usage_metadata["total_tokens"] = (reply.usage_metadata["input_tokens"]
                                                + reply.usage_metadata["output_tokens"])
        return ChatResult(generations=[ChatGeneration(message=reply)])

    @staticmethod
    def _plan(question, earlier, signed_in):
        claims = re.findall(r"CLM-\d+", question.upper())
        if not claims and _FOLLOW_UP.search(question):  # "tell me more about it": the last claim we talked about
            claims = re.findall(r"CLM-\d+", " ".join(earlier).upper())[-1:]
        members = re.findall(r"M-\d+", question.upper())
        cost = _COST_QUESTION.search(question)
        calls = ([{"name": "get_claim", "args": {"claim_id": c}} for c in claims]
                 or [{"name": "estimate_member_cost", "args": {"member_id": m, "allowed_amount": float(cost.group(1))}}
                     for m in members or ([""] if signed_in else []) if cost]
                 or [{"name": "get_member_benefits", "args": {"member_id": m}} for m in members])
        if not calls and signed_in and re.search(r"\bmy deductible\b", question, re.IGNORECASE):
            calls = [{"name": "get_member_benefits", "args": {}}]
        if not calls and signed_in and re.search(r"\bmy (\w+ )?claims?\b", question, re.IGNORECASE):
            calls = [{"name": "list_member_claims", "args": {}}]
        if not calls:
            return AIMessage(content="Please give me a claim id (like CLM-5001) or your member id.")
        return AIMessage(content="", tool_calls=[{**c, "id": f"call-{i}"} for i, c in enumerate(calls)])

    @staticmethod
    def _answer(results):
        parts = []
        for result in results:
            facts = json.loads(result.content)
            if "error" in facts:
                parts.append(facts["error"] + ".")
            elif "claims" in facts:
                parts += [f"{c['claim_id']}: {RuleBasedChatModel._explain(c)}" for c in facts["claims"]]
            elif "status" in facts:
                parts.append(RuleBasedChatModel._explain(facts))
            elif "member_pays" in facts:
                parts.append(f"${facts['goes_to_deductible']} goes to your remaining deductible. In total you pay "
                             f"${facts['member_pays']} and the plan pays ${facts['plan_pays']}.")
            else:
                parts.append(f"You have ${facts['deductible_remaining']:.0f} of your deductible left.")
        return AIMessage(content=" ".join(parts))

    @staticmethod
    def _explain(claim):
        code = f" ({claim['reason_code']})" if claim.get("reason_code") else ""
        return " ".join(filter(None, [f"The claim is {claim['status']}{code}. {claim['explanation']}",
                                      claim.get("next_step")]))
