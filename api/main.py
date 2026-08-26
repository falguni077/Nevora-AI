"""
Mission Planner backend API.

Security measures in this file:
- API key -> short-lived JWT exchange (see api/auth.py)
- All mission endpoints require a valid bearer session token
- CORS locked to explicit allowed origins (no wildcard "*")
- Per-client rate limiting (slowapi) to prevent abuse / runaway model spend
- Strict Pydantic request validation (no free-form dict bodies)
- Security response headers on every response
- No secrets ever returned in responses or logs
"""
from __future__ import annotations
import logging
import sys
from pathlib import Path

from fastapi import FastAPI, Depends, Request, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, confloat, conint, conlist
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types as genai_types

sys.path.append(str(Path(__file__).resolve().parent.parent))
from config import settings
from api.auth import verify_api_key, verify_session_token, issue_session_token
from agents.agents import mission_commander, replan_pipeline
from tools.orbit_tools import apply_battery_drain, list_constellation, get_satellite_position

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("mission-planner")

limiter = Limiter(key_func=get_remote_address)
app = FastAPI(title="Autonomous Satellite Mission Planner API", version="1.0.0")
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,   # never "*"
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


APP_NAME = "satellite_mission_planner"
session_service = InMemorySessionService()  # swap for DatabaseSessionService in production
commander_runner = Runner(agent=mission_commander, app_name=APP_NAME, session_service=session_service)
replan_runner = Runner(agent=replan_pipeline, app_name=APP_NAME, session_service=session_service)


# ---------------------------------------------------------------------------
# Schemas — strict validation, bounded sizes to control model cost/abuse
# ---------------------------------------------------------------------------

class TokenResponse(BaseModel):
    access_token: str
    token_type: str
    expires_at: str


class ChatRequest(BaseModel):
    session_id: str = Field(..., min_length=1, max_length=128)
    message: str = Field(..., min_length=1, max_length=2000)


class ChatResponse(BaseModel):
    reply: str


class AnomalyRequest(BaseModel):
    satellite_id: str = Field(..., min_length=1, max_length=32)
    battery_delta_pct: confloat(ge=-100, le=100)
    session_id: str = Field(..., min_length=1, max_length=128)


class ConstellationState(BaseModel):
    satellites: conlist(dict, max_length=64)


# ---------------------------------------------------------------------------
# Auth endpoint
# ---------------------------------------------------------------------------

@app.post("/auth/token", response_model=TokenResponse)
@limiter.limit("10/minute")
def get_token(request: Request, api_key: str = Depends(verify_api_key)):
    """Exchange a long-lived API key for a short-lived session JWT."""
    return issue_session_token(client_id=api_key[:8])  # only a key prefix is used as subject


# ---------------------------------------------------------------------------
# Mission endpoints (all require bearer session token)
# ---------------------------------------------------------------------------

@app.get("/state", response_model=ConstellationState)
@limiter.limit("30/minute")
def get_state(request: Request, client_id: str = Depends(verify_session_token)):
    """Returns live position/battery for every satellite (for the frontend globe)."""
    sats = list_constellation()["satellites"]
    return {"satellites": [get_satellite_position(sid) for sid in sats]}


@app.post("/chat", response_model=ChatResponse)
@limiter.limit("20/minute")
async def chat(request: Request, body: ChatRequest, client_id: str = Depends(verify_session_token)):
    """Send a message to the Mission Commander agent and get its reply."""
    await session_service.create_session(
        app_name=APP_NAME, user_id=client_id, session_id=body.session_id
    ) if not await _session_exists(body.session_id, client_id) else None

    content = genai_types.Content(role="user", parts=[genai_types.Part(text=body.message)])
    reply_text = ""
    async for event in commander_runner.run_async(
        user_id=client_id, session_id=body.session_id, new_message=content
    ):
        if event.content and event.content.parts:
            for part in event.content.parts:
                if getattr(part, "text", None):
                    reply_text += part.text
    return {"reply": reply_text or "(no response)"}


@app.post("/anomaly", response_model=ChatResponse)
@limiter.limit("10/minute")
async def trigger_anomaly(
    request: Request, body: AnomalyRequest, client_id: str = Depends(verify_session_token)
):
    """
    Simulates an anomaly (e.g. battery drop) and deterministically triggers the
    re-plan pipeline — this is the 'disruption -> reaction' beat of the demo.
    """
    drain_result = apply_battery_drain(body.satellite_id, body.battery_delta_pct)

    prompt = (
        f"ANOMALY DETECTED: {body.satellite_id} battery changed from "
        f"{drain_result['previous_battery_pct']}% to {drain_result['new_battery_pct']}%. "
        f"{'This is CRITICAL — ' if drain_result['critical'] else ''}"
        "Re-evaluate all pending imaging requests and produce an updated schedule, "
        "reassigning tasks away from this satellite if necessary."
    )
    await session_service.create_session(
        app_name=APP_NAME, user_id=client_id, session_id=body.session_id
    ) if not await _session_exists(body.session_id, client_id) else None

    content = genai_types.Content(role="user", parts=[genai_types.Part(text=prompt)])
    reply_text = ""
    async for event in replan_runner.run_async(
        user_id=client_id, session_id=body.session_id, new_message=content
    ):
        if event.content and event.content.parts:
            for part in event.content.parts:
                if getattr(part, "text", None):
                    reply_text += part.text
    return {"reply": reply_text or "(no response)"}


async def _session_exists(session_id: str, user_id: str) -> bool:
    try:
        s = await session_service.get_session(app_name=APP_NAME, user_id=user_id, session_id=session_id)
        return s is not None
    except Exception:
        return False


@app.get("/healthz")
def health():
    return {"status": "ok"}
