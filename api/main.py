from __future__ import annotations

import logging
import sys
import os
from pathlib import Path
from dotenv import load_dotenv

# Load env first
from dotenv import load_dotenv
load_dotenv()   # ✅ MUST BE FIRST

from dotenv import load_dotenv
load_dotenv()

from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.genai import types as genai_types
from agents.agents import mission_commander

APP_NAME = "satellite_mission_planner"
session_service = InMemorySessionService()
commander_runner = Runner(agent=mission_commander, app_name=APP_NAME, session_service=session_service)

async def _session_exists(session_id: str, user_id: str) -> bool:
    try:
        s = await session_service.get_session(app_name=APP_NAME, user_id=user_id, session_id=session_id)
        return s is not None
    except Exception:
        return False

# FastAPI
from fastapi import FastAPI, Depends, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, conlist
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

# Project imports
sys.path.append(str(Path(__file__).resolve().parent.parent))
from api.auth import verify_api_key, verify_session_token, issue_session_token
from tools.orbit_tools import apply_battery_drain, list_constellation, get_satellite_position

import asyncio
import itertools
from datetime import datetime, timezone
from typing import Dict, List

# ---------------- SETUP ----------------

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("mission-planner")

limiter = Limiter(key_func=get_remote_address)

app = FastAPI(title="Autonomous Satellite Mission Planner API", version="1.0.0")
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response

# ---------------- MEMORY ----------------

_message_id_counter = itertools.count(1)
inbox: Dict[str, List[dict]] = {}
active_sessions: set[str] = set()
_alerted_critical: set[str] = set()

def push_message(session_id: str, role: str, text: str):
    inbox.setdefault(session_id, []).append({
        "id": next(_message_id_counter),
        "role": role,
        "text": text,
        "ts": datetime.now(timezone.utc).isoformat(),
    })

# ---------------- SCHEMAS ----------------

class TokenResponse(BaseModel):
    access_token: str
    token_type: str
    expires_at: str

class ChatRequest(BaseModel):
    session_id: str
    message: str

class ChatResponse(BaseModel):
    reply: str

class AnomalyRequest(BaseModel):
    satellite_id: str
    battery_delta_pct: float
    session_id: str

class ConstellationState(BaseModel):
    satellites: conlist(dict, max_length=64)  # type: ignore

class InboxMessage(BaseModel):
    id: int
    role: str
    text: str
    ts: str

class InboxResponse(BaseModel):
    messages: List[InboxMessage]

# ---------------- AUTH ----------------

@app.post("/auth/token", response_model=TokenResponse)
def get_token(request: Request, api_key: str = Depends(verify_api_key)):
    return issue_session_token(client_id=api_key[:8])

# ---------------- CHAT (FIXED) ----------------

@app.post("/chat", response_model=ChatResponse)
@limiter.limit("20/minute")
async def chat(request: Request, body: ChatRequest, client_id: str = Depends(verify_session_token)):
    if not await _session_exists(body.session_id, client_id):
        await session_service.create_session(app_name=APP_NAME, user_id=client_id, session_id=body.session_id)

    content = genai_types.Content(role="user", parts=[genai_types.Part(text=body.message)])
    reply_text = ""
    try:
        async for event in commander_runner.run_async(
            user_id=client_id, session_id=body.session_id, new_message=content
        ):
            if event.is_final_response() and event.content and event.content.parts:
                for part in event.content.parts:
                    if getattr(part, "text", None):
                        reply_text += part.text
    except Exception as e:
        print("ERROR:", str(e))
        return {"reply": f"Error: {str(e)}"}
    return {"reply": reply_text or "(no response)"}
# ---------------- ANOMALY ----------------

@app.post("/anomaly", response_model=ChatResponse)
@limiter.limit("10/minute")
async def trigger_anomaly(request: Request, body: AnomalyRequest, client_id: str = Depends(verify_session_token)):
    drain_result = apply_battery_drain(body.satellite_id, body.battery_delta_pct)

    prompt = (
        f"{body.satellite_id} battery dropped from "
        f"{drain_result['previous_battery_pct']}% to {drain_result['new_battery_pct']}%. "
        "Re-plan satellite schedule."
    )

    if not await _session_exists(body.session_id, client_id):
        await session_service.create_session(app_name=APP_NAME, user_id=client_id, session_id=body.session_id)

    content = genai_types.Content(role="user", parts=[genai_types.Part(text=prompt)])
    reply_text = ""
    try:
        async for event in commander_runner.run_async(
            user_id=client_id, session_id=body.session_id, new_message=content
        ):
            if event.is_final_response() and event.content and event.content.parts:
                for part in event.content.parts:
                    if getattr(part, "text", None):
                        reply_text += part.text
    except Exception as e:
        print("ERROR:", str(e))
        return {"reply": f"Error: {str(e)}"}
    return {"reply": reply_text or "(no response)"}

# ---------------- OTHER ----------------

@app.get("/state", response_model=ConstellationState)
@limiter.limit("30/minute")
def get_state(request: Request, client_id: str = Depends(verify_session_token)):
    sats = list_constellation()["satellites"]
    return {"satellites": [get_satellite_position(sid) for sid in sats]}

@app.get("/inbox", response_model=InboxResponse)
@limiter.limit("60/minute")
def get_inbox(request: Request, session_id: str, since: int = 0, client_id: str = Depends(verify_session_token)):
    active_sessions.add(session_id)
    msgs = [m for m in inbox.get(session_id, []) if m["id"] > since]
    return {"messages": msgs}

@app.get("/healthz")
def health():
    return {"status": "ok"}

@app.on_event("startup")
async def start_background_monitor():
    asyncio.create_task(_monitor_constellation())

async def _monitor_constellation():
    while True:
        try:
            sats = list_constellation()["satellites"]
            for sid in sats:
                pos = get_satellite_position(sid)
                if pos["battery_pct"] < 20 and sid not in _alerted_critical:
                    _alerted_critical.add(sid)
                    alert = f"⚠️ {sid} battery critical at {pos['battery_pct']}%"
                    for sess in list(active_sessions):
                        push_message(sess, "agent", alert)
        except Exception:
            logger.exception("monitor failed")

        await asyncio.sleep(20)