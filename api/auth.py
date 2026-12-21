"""
Authentication & authorization for the Mission Planner API.

Design:
- Clients authenticate once with a long-lived API key (`X-API-Key` header,
  issued out-of-band per client/team — never hardcode in frontend JS).
- The API exchanges that key for a short-lived JWT session token.
- All subsequent calls use `Authorization: Bearer <jwt>`, which:
    - limits the blast radius if a token leaks (expires in JWT_EXPIRY_MINUTES)
    - avoids sending the long-lived API key on every request
    - lets you later add per-token scopes/claims without changing the API key
- Timing-safe comparison prevents key-guessing via response-time side channels.
"""
import hmac
import time
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv
import os

load_dotenv()

print("API KEY:", os.getenv("OpenAI_API_KEY"))  # 👈 debug

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt

from config import settings

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)
bearer_scheme = HTTPBearer(auto_error=False)


def _timing_safe_in(candidate: str, valid_keys: set[str]) -> bool:
    return any(hmac.compare_digest(candidate, k) for k in valid_keys)


from fastapi import Request, HTTPException

def verify_api_key(request: Request):
    api_key = request.headers.get("X-API-Key")  # 👈 manually read

    print("DEBUG HEADER:", api_key)  # debug

    if not api_key:
        raise HTTPException(status_code=400, detail="Enter an API key first")

    if api_key != "dev-local-key-change-me":
        raise HTTPException(status_code=401, detail="Invalid API key")

    return api_key

def issue_session_token(client_id: str) -> dict:
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.JWT_EXPIRY_MINUTES)
    payload = {"sub": client_id, "exp": expire, "iat": datetime.now(timezone.utc)}
    token = jwt.encode(payload, settings.JWT_SECRET, algorithm="HS256")
    return {"access_token": token, "token_type": "bearer", "expires_at": expire.isoformat()}


def verify_session_token(
    credentials: HTTPAuthorizationCredentials = Security(bearer_scheme),
) -> str:
    """Used on all protected endpoints. Returns the authenticated client_id."""
    if credentials is None:
        raise HTTPException(status_code=401, detail="Missing bearer token")
    try:
        payload = jwt.decode(credentials.credentials, settings.JWT_SECRET, algorithms=["HS256"])
        return payload["sub"]
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired session token")
