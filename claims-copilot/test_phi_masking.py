"""PHI must never reach Langfuse. These tests need no keys and no network: spans go to an in-memory exporter
instead of the Langfuse server, and we search everything that *would* have been sent.

  python -m pytest -q test_phi_masking.py
"""
import json
import os
import subprocess
import sys

from claimstream_facts import MEMBERS
from claims_agent import get_member_benefits
from tracing import mask_phi

LEAKS = ["Maria", "Lopez", "James", "Chen", "M-1001", "M-2002", "1985-03-14", "1979-11-02"]


def test_masks_names_ids_and_dob_in_text():
    text = "Maria Lopez (M-1001), DOB 1985-03-14, saw Dr. Patel on 2026-10-20. Maria's claim is CLM-5001."
    masked = mask_phi(data=text)
    assert masked == ("[NAME] ([MEMBER_ID]), DOB [DOB], saw Dr. Patel on 2026-10-20. [NAME]'s claim is CLM-5001.")


def test_masks_phi_keys_anywhere_in_nested_data():
    masked = mask_phi(data={"claim": {"member_id": "M-1001", "billed": 150.0}, "members": [MEMBERS["M-1001"]]})
    assert masked["claim"] == {"member_id": "[REDACTED]", "billed": 150.0}
    assert masked["members"][0]["name"] == "[REDACTED]" and masked["members"][0]["dob"] == "[REDACTED]"
    assert masked["members"][0]["deductible_remaining"] == 40.0  # non-PHI facts stay useful for debugging


def everything_sent(exporter):
    """Span names plus every attribute: exactly what the exporter would put on the wire."""
    return json.dumps([[s.name, dict(s.attributes)] for s in exporter.get_finished_spans()], default=str)


def test_manual_span_is_masked_before_export(exported):
    langfuse, exporter = exported
    with langfuse.start_as_current_observation(as_type="span", name="hello") as span:
        span.update(input={"question": "I'm Maria Lopez, M-1001, born 1985-03-14"}, output=MEMBERS["M-1001"])
    langfuse.flush()

    sent = everything_sent(exporter)
    assert "hello" in sent and "[NAME]" in sent
    assert not [leak for leak in LEAKS if leak in sent]


def test_langchain_tool_call_is_masked_too(exported):
    """The LangChain callback path (Phase 2) must use the same mask, not a second, unmasked client."""
    from langfuse.langchain import CallbackHandler

    langfuse, exporter = exported
    get_member_benefits.invoke("M-1001", config={"callbacks": [CallbackHandler()]})  # returns Maria's record
    langfuse.flush()

    sent = everything_sent(exporter)
    assert "get_member_benefits" in sent and "deductible_remaining" in sent
    assert not [leak for leak in LEAKS if leak in sent]


def test_masked_client_is_registered_when_the_agent_is_imported():
    """Langfuse keeps the FIRST client's settings per key. Importing the agent must register the masked one first,
    or a stray get_client() / @observe could create an unmasked client that wins. Runs in a fresh process."""
    check = ("import claims_agent\n"
             "from langfuse import get_client\n"
             "get_client()\n"  # a stray early call, like an @observe'd function running before any setup
             "from langfuse._client.resource_manager import LangfuseResourceManager\n"  # internal, test-only peek
             "from tracing import mask_phi\n"
             "assert LangfuseResourceManager._instances['pk-lf-order'].mask is mask_phi")
    env = {**os.environ, "LANGFUSE_PUBLIC_KEY": "pk-lf-order", "LANGFUSE_SECRET_KEY": "sk-lf-order",
           "USER_ID_SALT": "test-salt",
           "LANGFUSE_BASE_URL": "http://127.0.0.1:9", "LANGFUSE_TRACING_ENABLED": "false"}
    subprocess.run([sys.executable, "-c", check], env=env, cwd=os.path.dirname(__file__), check=True)


def test_a_member_who_exists_only_in_the_database_is_masked_too(monkeypatch, exported):
    """The live service knows members that no file in this repo names. Their question is traced before any tool runs."""
    import httpx

    import claims_agent
    import claims_source
    member = {"memberId": "M-7001", "name": "Nadia Karim", "plan": "P", "deductible": 1.0, "deductibleMet": 0.0,
              "deductibleRemaining": 1.0, "planPaysAfterDeductible": "80%", "memberCoinsurance": "20%"}
    monkeypatch.setattr(claims_source, "SOURCE", claims_source.HttpSource("http://a", client=httpx.Client(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json=member)))))
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-test")  # tracing is on
    langfuse, exporter = exported
    claims_agent.ask("I'm Nadia Karim. How much of my deductible is left?", member_id="M-7001", fake=True)
    langfuse.flush()
    sent = everything_sent(exporter)
    assert "deductible" in sent and "Nadia" not in sent and "Karim" not in sent


def test_the_list_of_live_names_stays_bounded():
    import tracing
    for n in range(tracing.MAX_LIVE_NAMES + 5):
        tracing.remember_name(f"Zed{n} Quux{n}")
    assert len(tracing._live_names) == tracing.MAX_LIVE_NAMES
    assert "Zed" not in tracing.mask_phi(data=f"Hello Zed{n}")


def test_full_agent_trace_has_no_phi(monkeypatch, exported):
    """End to end: the LLM generations recorded by the LangChain callback include the whole conversation, tool
    results included. Maria's record passes through the agent and must still arrive masked."""
    from langchain_core.messages import AIMessage

    import claims_agent
    from test_trace_shape import ScriptedLLM

    langfuse, exporter = exported
    llm = ScriptedLLM(responses=[
        AIMessage(content="", tool_calls=[{"name": "get_member_benefits", "args": {"member_id": "M-1001"},
                                           "id": "call-1"}]),
        AIMessage(content="Maria Lopez (M-1001), you have $40 of your deductible left."),
    ])
    claims_agent.ask("I'm Maria Lopez, member M-1001, DOB 1985-03-14. How much deductible is left?", model=llm,
                     session_id="chat-phi", member_id="M-1001")
    langfuse.flush()

    sent = everything_sent(exporter)
    assert "deductible_remaining" in sent  # the tool result really is in the trace...
    assert not [leak for leak in LEAKS if leak in sent]  # ...but without the PHI


def test_user_alias_is_stable_and_not_reversible_by_eye():
    from tracing import pseudonymous_user_id

    alias = pseudonymous_user_id("M-1001")
    assert alias == pseudonymous_user_id(" m-1001 ")  # same member, same alias: Langfuse can group their traces
    assert alias != pseudonymous_user_id("M-2002") and "1001" not in alias
    assert pseudonymous_user_id(None) is None


def test_blank_langfuse_keys_mean_no_tracing():
    """docker compose passes unset settings as "". The SDK would take that as a key and send unmasked traces."""
    env = {**os.environ, "LANGFUSE_PUBLIC_KEY": "", "LANGFUSE_SECRET_KEY": "", "LANGFUSE_BASE_URL": ""}
    code = ("import os, claims_agent\n"
            "out = claims_agent.ask('Status of CLM-5001?', member_id='M-1001', fake=True)\n"
            "print(out['trace_id'], flush=True)\n"
            "os._exit(0)")  # don't wait for an export
    done = subprocess.run([sys.executable, "-c", code], env=env, cwd=os.path.dirname(__file__),
                          capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() == "None", done.stderr
