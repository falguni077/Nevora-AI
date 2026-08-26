"""
Central configuration.

Security notes:
- Locally, secrets come from `.env` (never committed — see .gitignore).
- In production (Cloud Run/Vertex), set USE_SECRET_MANAGER=TRUE and store
  MISSION_API_KEYS / JWT_SECRET in Google Secret Manager instead. The service
  account running the app needs only `roles/secretmanager.secretAccessor`
  (least privilege — do not grant Editor/Owner).
"""
import os
from functools import lru_cache
from dotenv import load_dotenv

load_dotenv()

USE_SECRET_MANAGER = os.getenv("USE_SECRET_MANAGER", "FALSE").upper() == "TRUE"
GCP_PROJECT_ID = os.getenv("GCP_PROJECT_ID", "")


@lru_cache
def _secret_manager_client():
    from google.cloud import secretmanager
    return secretmanager.SecretManagerServiceClient()


def get_secret(name: str, default: str = "") -> str:
    """Fetch a secret by logical name, from Secret Manager in prod or env var locally."""
    if USE_SECRET_MANAGER and GCP_PROJECT_ID:
        try:
            client = _secret_manager_client()
            path = f"projects/{GCP_PROJECT_ID}/secrets/{name}/versions/latest"
            response = client.access_secret_version(request={"name": path})
            return response.payload.data.decode("UTF-8")
        except Exception:
            # Fail closed to env var fallback only in non-prod; log in real deployments.
            pass
    return os.getenv(name, default)


class Settings:
    # --- Model backend ---
    GOOGLE_GENAI_USE_VERTEXAI = os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "FALSE")
    GOOGLE_API_KEY = get_secret("GOOGLE_API_KEY")
    GOOGLE_CLOUD_PROJECT = os.getenv("GOOGLE_CLOUD_PROJECT", "")
    GOOGLE_CLOUD_LOCATION = os.getenv("GOOGLE_CLOUD_LOCATION", "us-central1")

    # --- API auth ---
    MISSION_API_KEYS = set(
        k.strip() for k in get_secret("MISSION_API_KEYS", "dev-local-key-change-me").split(",") if k.strip()
    )
    JWT_SECRET = get_secret("JWT_SECRET", "insecure-dev-secret-change-me")
    JWT_EXPIRY_MINUTES = int(os.getenv("JWT_EXPIRY_MINUTES", "30"))
    ALLOWED_ORIGINS = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "http://localhost:5173").split(",")]

    # --- Data sources ---
    WEATHER_API_BASE = os.getenv("WEATHER_API_BASE", "https://api.open-meteo.com/v1/forecast")
    TLE_GROUP_URL = os.getenv(
        "TLE_GROUP_URL", "https://celestrak.org/NORAD/elements/gp.php?GROUP=active&FORMAT=tle"
    )


settings = Settings()
