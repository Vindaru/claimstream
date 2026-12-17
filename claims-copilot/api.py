"""copilot-api: the Claims Copilot as a web service (FastAPI). One container, three doors:

  GET  /           the member chat page (static/index.html)
  POST /chat       {"question": "..."} + header X-Member-Id  ->  {"answer", "tools", "trace_id"}
  POST /feedback   {"trace_id", "rating": "up"|"down", "comment"}  ->  stored for the feedback loop
  GET  /health     liveness for Docker / ECS

  COPILOT_MODE=fake (default, $0) or live (real Claude, costs money)
  uvicorn api:app --host 127.0.0.1 --port 8765

X-Member-Id stands in for the identity a real login token would carry (see security/THREAT_MODEL.md T-01, T-03):
it is passed to ask() as the caller, and the tools enforce it in code.
"""
import json
import logging
import os
import time
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

import claims_agent

MAX_BODY = 8_000            # bytes: refuse giant prompts (OWASP LLM10 unbounded consumption)
MAX_QUESTION_CHARS = 1_000
HERE = Path(__file__).parent
FEEDBACK_FILE = Path(os.getenv("FEEDBACK_FILE", HERE / "data" / "feedback.jsonl"))

if not os.getenv("LANGFUSE_PUBLIC_KEY"):
    logging.getLogger("langfuse").setLevel(logging.CRITICAL)  # no Langfuse server configured: keep logs clean

app = FastAPI(title="ClaimStream Claims Copilot", version=claims_agent.APP_VERSION)


def live() -> bool:
    return os.getenv("COPILOT_MODE", "fake").lower() == "live"


class ChatIn(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS)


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


@app.post("/chat")
def chat(body: ChatIn, x_member_id: str | None = Header(default=None)):
    if not x_member_id:
        raise HTTPException(status_code=401, detail="missing X-Member-Id")  # members must be identified
    started = time.perf_counter()
    out = claims_agent.ask(body.question, member_id=x_member_id, channel="member-portal", fake=not live())
    return {"answer": out["answer"], "tools": out["tools"], "trace_id": out.get("trace_id"),
            "latency_ms": round((time.perf_counter() - started) * 1000, 1)}


@app.post("/feedback")
def feedback(body: FeedbackIn, x_member_id: str | None = Header(default=None)):
    """Thumbs up/down. Stored without the member id (PHI); the trace id links it to the masked Langfuse trace."""
    FEEDBACK_FILE.parent.mkdir(parents=True, exist_ok=True)
    row = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "app_version": claims_agent.APP_VERSION,
           **body.model_dump()}
    with FEEDBACK_FILE.open("a") as f:
        f.write(json.dumps(row) + "\n")
    return {"stored": True}
