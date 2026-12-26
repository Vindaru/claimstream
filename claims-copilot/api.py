"""copilot-api: the Claims Copilot as a web service (FastAPI). One container, six doors:

  GET  /           the member chat page (static/index.html)
  POST /chat       {"question": "..."} + a member's login token  ->  {"answer", "tools", "trace_id"}
  POST /feedback   {"trace_id", "rating": "up"|"down", "comment"}  ->  stored for the feedback loop
  GET  /demo-members -> the members the demo page offers, only when DEMO_LOGIN=1
  POST /demo-login {"member_id"} -> {"token"}, for the sample members, only when DEMO_LOGIN=1
  POST /invite-login {"invite"}  -> {"token", "member_id"}, for pilot testers (auth.py makes the links)
  GET  /health     liveness for Docker / ECS

  COPILOT_MODE=fake (default, $0) or live (real Claude, costs money)
  uvicorn api:app --host 127.0.0.1 --port 8765

Who is asking comes from the signed token in "Authorization: Bearer ..." (auth.py; threat model T-01, T-03), never from
the question. It is passed to ask() as the caller, and the tools enforce it in code.
"""
import json
import logging
import math
import os
import threading
import time
from collections import OrderedDict, defaultdict, deque
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import auth
import claims_agent
import claims_source
import tracing
from claimstream_facts import MEMBERS

MAX_BODY = 8_000            # bytes: refuse giant prompts (OWASP LLM10 unbounded consumption)
MAX_QUESTION_CHARS = 1_000
CHATS_PER_MINUTE = int(os.getenv("CHATS_PER_MINUTE", "30"))  # per person (threat model T-11)
CHATS_PER_DAY = int(os.getenv("CHATS_PER_DAY", "1000"))  # everyone together: this is what bounds the LLM bill
HERE = Path(__file__).parent
FEEDBACK_FILE = Path(os.getenv("FEEDBACK_FILE", HERE / "data" / "feedback.jsonl"))

if not os.getenv("LANGFUSE_PUBLIC_KEY"):
    logging.getLogger("langfuse").setLevel(logging.CRITICAL)  # no Langfuse server configured: keep logs clean

auth.secret()  # no signing key, no service: fail now, not on the first request

app = FastAPI(title="ClaimStream Claims Copilot", version=claims_agent.APP_VERSION)


def live() -> bool:
    return os.getenv("COPILOT_MODE", "fake").lower() == "live"


if live():
    claims_agent.warm_up()  # before the first question, not during it


class RateLimiter:
    """At most `limit` calls per key in any `window_s` seconds. Counts live in this process, so N copies of the
    service allow N times the limit; move the counts to Redis before running more than one."""

    def __init__(self, limit, window_s, clock=time.monotonic):
        self.limit, self.window_s, self.clock = limit, window_s, clock
        self.calls = defaultdict(deque)
        self.lock = threading.Lock()  # FastAPI runs these handlers on a thread pool

    def wait_s(self, key):
        """0 if the call may go ahead (and is counted), else the seconds to wait."""
        with self.lock:
            now, calls = self.clock(), self.calls[key]
            while calls and now - calls[0] >= self.window_s:
                calls.popleft()
            if len(calls) >= self.limit:
                return self.window_s - (now - calls[0])
            calls.append(now)
            return 0


class Conversations:
    """The last few turns of each conversation, so "what can I do about it?" makes sense. Kept here and not taken from
    the browser, which could otherwise put words in the copilot's mouth. In memory: a restart starts afresh."""

    def __init__(self, max_turns=6, ttl_s=3600, max_kept=1000, clock=time.monotonic):
        self.max_turns, self.ttl_s, self.max_kept, self.clock = max_turns, ttl_s, max_kept, clock
        self._kept, self._lock = OrderedDict(), threading.Lock()  # key -> (last used, messages), oldest first

    def history(self, key):
        with self._lock:
            used, messages = self._kept.get(key, (0, []))
            return list(messages) if messages and self.clock() - used < self.ttl_s else []

    def add(self, key, question, answer):
        turn = [{"role": "user", "content": question}, {"role": "assistant", "content": answer}]
        messages = (self.history(key) + turn)[-2 * self.max_turns:]
        with self._lock:
            self._kept[key] = (self.clock(), messages)
            self._kept.move_to_end(key)
            while len(self._kept) > self.max_kept:
                self._kept.popitem(last=False)


CONVERSATIONS = Conversations()
LIMITER = RateLimiter(CHATS_PER_MINUTE, 60)
DAILY_LIMITER = RateLimiter(CHATS_PER_DAY, 86_400)


def signed_in_member(authorization: str | None = Header(default=None)) -> dict:
    """The claims of the login token: member_id, and tester for pilot testers. Anything less than a valid member token is a 401."""
    scheme, _, token = (authorization or "").partition(" ")
    try:
        claims = auth.verify(token) if scheme.lower() == "bearer" else {}
    except auth.NotSignedIn:
        claims = {}
    if claims.get("role") != "member" or not claims.get("member_id"):
        raise HTTPException(status_code=401, detail="sign in first", headers={"WWW-Authenticate": "Bearer"})
    return claims


class InviteIn(BaseModel):
    invite: str = Field(max_length=2_000)


class LoginIn(BaseModel):
    member_id: str = Field(max_length=20)


class ChatIn(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)
    conversation_id: str | None = Field(default=None, max_length=64, pattern="^[A-Za-z0-9-]+$")


class FeedbackIn(BaseModel):
    trace_id: str | None = None
    question: str = Field(default="", max_length=MAX_QUESTION_CHARS)
    answer: str = Field(default="", max_length=4_000)
    rating: str = Field(pattern="^(up|down)$")
    comment: str = Field(default="", max_length=1_000)


@app.middleware("http")
async def limit_body(request: Request, call_next):
    if int(request.headers.get("content-length") or 0) > MAX_BODY:
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": "request too large"}, status_code=413)
    return await call_next(request)


@app.get("/health")
def health():
    return {"status": "ok", "mode": "live" if live() else "fake", "version": claims_agent.APP_VERSION}


@app.get("/")
def chat_page():
    return FileResponse(HERE / "static" / "index.html")


def _demo_members():
    """Who the open demo page may sign in as: DEMO_MEMBERS, or the sample members. Nobody without DEMO_LOGIN=1."""
    if os.getenv("DEMO_LOGIN") != "1":
        return []
    return [m.strip() for m in (os.getenv("DEMO_MEMBERS") or ",".join(MEMBERS)).split(",") if m.strip()]


@app.get("/demo-members")
def demo_members():
    """Fills the member list of the demo page, with first names from the claims system."""
    members = _demo_members()
    if not members:
        raise HTTPException(status_code=404)
    found = []
    for member_id in members:
        try:
            name = (claims_source.SOURCE.member(member_id) or {}).get("name", "")
        except claims_source.SourceUnavailable:
            name = ""
        found.append({"member_id": member_id, "first_name": name.split(" ")[0]})
    return found


@app.post("/demo-login")
def demo_login(body: LoginIn):
    """Signs anyone in as a sample member, no password: for the local demo page only, off unless DEMO_LOGIN=1."""
    if body.member_id not in _demo_members():
        raise HTTPException(status_code=404)
    return {"token": auth.issue("member", member_id=body.member_id)}


@app.post("/invite-login")
def invite_login(body: InviteIn):
    """Trades a pilot tester's invite for a one-hour login. REVOKED_INVITES (t-01,t-02) turns testers away."""
    revoked = {t.strip() for t in os.getenv("REVOKED_INVITES", "").split(",")}
    try:
        claims = auth.verify(body.invite)
    except auth.NotSignedIn:
        claims = {}
    if (claims.get("role") != "invite" or not claims.get("member_id") or not claims.get("tester")
            or claims["tester"] in revoked):
        raise HTTPException(status_code=401, detail="this invite has expired or is not valid")
    token = auth.issue("member", member_id=claims["member_id"], tester=claims["tester"])
    return {"token": token, "member_id": claims["member_id"]}


def limit(limiter, key, message):
    if wait := limiter.wait_s(key):
        raise HTTPException(status_code=429, detail=message, headers={"Retry-After": str(math.ceil(wait))})


@app.post("/chat")
def chat(body: ChatIn, caller: dict = Depends(signed_in_member)):
    member_id = caller["member_id"]
    # Pilot testers share the sample members, so each tester is counted on their own.
    limit(LIMITER, caller.get("tester") or member_id, "Too many questions. Please wait a minute and try again.")
    limit(DAILY_LIMITER, "everyone", "The demo has reached its question limit for today. Please try again tomorrow.")
    started = time.perf_counter()
    question = tracing.remove_identifiers(body.question)  # an SSN or phone number typed here goes no further
    # The key starts with who is signed in, so knowing someone's conversation id gives nothing.
    talk = (member_id, caller.get("tester"), body.conversation_id) if body.conversation_id else None
    out = claims_agent.ask(question, member_id=member_id, channel="member-portal", fake=not live(),
                           session_id=body.conversation_id, history=CONVERSATIONS.history(talk) if talk else None)
    if talk and out["answer"]:
        CONVERSATIONS.add(talk, question, out["answer"])
    return {"answer": out["answer"], "tools": out["tools"], "trace_id": out.get("trace_id"),
            "latency_ms": round((time.perf_counter() - started) * 1000, 1)}


@app.post("/feedback")
def feedback(body: FeedbackIn, caller: dict = Depends(signed_in_member)):
    """Thumbs up/down. Stored without names, ids or anything else that says who it was; the trace id links it to the
    masked Langfuse trace."""
    claims_agent.learn_name(caller["member_id"])  # so the mask below knows it
    said = body.model_dump()
    said |= {field: tracing.mask_phi(data=said[field]) for field in ("question", "answer", "comment")}
    FEEDBACK_FILE.parent.mkdir(parents=True, exist_ok=True)
    row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "app_version": claims_agent.APP_VERSION,
           "tester": caller.get("tester"), **said}
    with FEEDBACK_FILE.open("a") as f:
        f.write(json.dumps(row) + "\n")
    return {"stored": True}
