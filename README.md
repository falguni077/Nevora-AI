# Autonomous Satellite Mission Planner

A hierarchical multi-agent system (built on Google's **Agent Development Kit**) that
schedules a satellite constellation's imaging and downlink tasks by formulating the
problem as a **QUBO** and solving it, then re-plans automatically when an anomaly
(e.g. a battery failure) is injected. Ships with a secured FastAPI backend and an
interactive "Mission Control" web frontend.

```
satellite_mission_planner/
├── agents/agents.py        # Mission Commander + 4 domain agents (ADK)
├── tools/orbit_tools.py    # Orbit/power prediction (skyfield + TLE)
├── tools/weather_tools.py  # Cloud-cover lookup (Open-Meteo, mock fallback)
├── tools/ground_station_tools.py  # Downlink capacity/reservation
├── tools/qubo_solver.py    # QUBO formulation + simulated-annealing solver
├── api/main.py             # FastAPI backend (auth, rate limiting, CORS)
├── api/auth.py             # API key -> JWT session exchange
├── frontend/index.html     # Interactive mission-control UI (no build step)
├── config.py                # Settings + Secret Manager integration
├── Dockerfile
├── requirements.txt
└── .env.example
```

---

## 1. Prerequisites

- Python 3.10+
- A Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey) (free tier is fine for a hackathon), **or** a Google Cloud project with Vertex AI enabled
- (Optional) Google Cloud CLI (`gcloud`) if you plan to deploy to Cloud Run

## 2. Local setup

```bash
git clone <your-repo>          # or unzip the project
cd satellite_mission_planner

python3 -m venv .venv
source .venv/bin/activate       # Windows: .venv\Scripts\activate

pip install -r requirements.txt
```

## 3. Configure secrets

```bash
cp .env.example .env
```

Edit `.env`:

```env
GOOGLE_GENAI_USE_VERTEXAI=FALSE
GOOGLE_API_KEY=your_actual_ai_studio_key

MISSION_API_KEYS=choose-a-long-random-string-for-your-team
JWT_SECRET=another-long-random-string
ALLOWED_ORIGINS=http://localhost:5173,http://127.0.0.1:5500
```

**Never commit `.env`** — it's already in `.gitignore`. `MISSION_API_KEYS` is what your
frontend/teammates use to authenticate; `JWT_SECRET` signs the short-lived session
tokens issued after that exchange. Generate strong values with:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

## 4. Test the agents directly with ADK's built-in dev UI

Before running the full stack, sanity-check the multi-agent system in isolation.
`adk web` discovers agents by scanning **subfolders of the current directory**, so
run it with no path argument from the project root (not from inside `agents/`,
and not `adk web agents`):

```bash
cd satellite_mission_planner   # project root — the folder that CONTAINS agents/
adk web
```

In the browser UI that opens, click **Select an app** and choose `agents` — that's
the folder ADK found. You can now chat with `mission_commander` and watch it
delegate to `orbit_agent`, `weather_agent`, `ground_station_agent`, and
`optimization_agent`, including every tool call and its raw output. This is the
fastest way to debug agent behavior before wiring up the frontend.

> **Why the folder is structured this way:** ADK's discovery convention looks for
> `<folder>/agent.py` exposing a `root_agent` variable. `agents/agents.py` holds all
> the real agent/tool logic; `agents/agent.py` just re-exports `root_agent` from it
> so both `adk web`'s discovery *and* our own `api/main.py` import
> (`from agents.agents import mission_commander, replan_pipeline`) work from the
> same source of truth.

Try prompts like:
- *"Schedule high-priority imaging of coordinates 30.3°N, 78.0°E, then check downlink options."*
- *"SAT-2 just lost 40% battery. Re-plan the schedule."*

## 5. Run the backend API

```bash
uvicorn api.main:app --reload --port 8000
```

Verify it's up: `curl http://localhost:8000/healthz` → `{"status":"ok"}`

## 6. Run the frontend

The frontend is a single static file — no build step.

```bash
# from the frontend/ directory
python3 -m http.server 5500
```

Open `http://localhost:5500` in your browser. In the **Session** panel, paste the
same value you put in `MISSION_API_KEYS`, click **Connect**, then:

- Chat with the Mission Commander in the center console
- Watch live constellation telemetry (battery, position) on the left
- Use **Inject Anomaly** on the right to drop a satellite's battery and watch the
  deterministic re-plan pipeline fire — this is your live demo centerpiece

> If you serve the frontend from a different port/origin, add it to
> `ALLOWED_ORIGINS` in `.env` and restart the backend — CORS will otherwise
> silently block requests, which is the correct, secure default.

## 7. How the security model works

| Concern | Mitigation |
|---|---|
| Long-lived credentials in the browser | Frontend exchanges an API key for a short-lived JWT (`JWT_EXPIRY_MINUTES`, default 30 min) via `/auth/token`; only the JWT is used afterward |
| Key/token leakage over the wire | Always deploy behind HTTPS in production (Cloud Run gives you this by default) |
| Cross-origin abuse | CORS is locked to `ALLOWED_ORIGINS` — no wildcard `*` |
| Abuse / runaway model spend | Per-IP rate limits on every endpoint via `slowapi` (`/chat`: 20/min, `/anomaly`: 10/min, `/auth/token`: 10/min) |
| Malformed/oversized input | All request bodies are strict Pydantic models with length/range bounds — no free-form dicts reach the agents |
| Secret sprawl | `.env` for local dev only; `config.py` reads from **Google Secret Manager** when `USE_SECRET_MANAGER=TRUE`, so production secrets never live in env vars or source control |
| Over-privileged service accounts | When deployed, grant the Cloud Run service account only `roles/secretmanager.secretAccessor` and `roles/aiplatform.user` — never `Editor`/`Owner` |
| Timing attacks on key comparison | API key check uses `hmac.compare_digest`, not `==` |
| Response info leakage | Security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`) added to every response; no secrets ever echoed back in responses |

**For a real production deployment** (beyond hackathon scope), swap the browser-side
API key entry for a proper auth flow (OAuth/OIDC via Google Identity), since typing
long-lived keys into a browser field is a demo convenience, not a production pattern.

## 8. Deploy to Cloud Run (optional, for the "runs on Google Cloud" bonus)

```bash
gcloud auth login
gcloud config set project YOUR_PROJECT_ID

# Store secrets properly instead of shipping .env
echo -n "your-real-mission-api-keys" | gcloud secrets create MISSION_API_KEYS --data-file=-
echo -n "your-real-jwt-secret" | gcloud secrets create JWT_SECRET --data-file=-

gcloud run deploy satellite-mission-planner \
  --source . \
  --set-env-vars USE_SECRET_MANAGER=TRUE,GCP_PROJECT_ID=YOUR_PROJECT_ID,ALLOWED_ORIGINS=https://your-frontend-domain \
  --allow-unauthenticated \
  --region us-central1
```

Then grant the runtime service account least-privilege access:

```bash
gcloud secrets add-iam-policy-binding MISSION_API_KEYS \
  --member="serviceAccount:YOUR_RUNTIME_SA" \
  --role="roles/secretmanager.secretAccessor"
```

Update `API_BASE` in `frontend/index.html` to your Cloud Run URL, and host the
frontend anywhere static (Firebase Hosting, Cloud Storage + CDN, or just open it
locally for a demo).

## 9. The QUBO model, briefly

Binary variable `x[sat, request] = 1` if satellite `sat` is assigned imaging
`request`. Objective maximizes `Σ priority[request] · x[sat,request]`; constraints
(as penalty terms) forbid two satellites serving the same request and heavily
penalize infeasible pairs (no orbital window, or battery below 20%). Solved via
classical simulated annealing (`dwave-neal`) by default — fast and dependency-light,
ideal for a live demo. `tools/qubo_solver.py` also includes an optional literal QAOA
path via Qiskit's Aer **simulator** if you want to show an actual quantum circuit in
your pitch — be upfront that it's simulated, not run on quantum hardware, since
overclaiming here tends to lose credibility with technical judges.

**Model simplification to disclose in your pitch:** the current QUBO doesn't yet
constrain a single satellite against double-booking two requests in an overlapping
time window — it only prevents two satellites serving the *same* request. For the
hackathon this is a reasonable scope cut; a fuller model would add a time-indexed
variable per satellite-request-slot triple and a "one active task per satellite per
slot" penalty, which is a natural "future work" talking point for judges.

## 10. Suggested demo script (~4 min)

1. **Baseline** — open the frontend, connect, show live telemetry and a normal chat-driven scheduling request completing successfully.
2. **Disruption** — use *Inject Anomaly* to drop a satellite's battery below the critical threshold.
3. **Reaction** — narrate the Mission Commander's reply as the re-plan pipeline reassigns that satellite's tasks; optionally flip to `adk web` in a second tab to show the underlying tool-call trace live.
4. **Result** — point at the updated telemetry panel and the new schedule in the console, and state the quantitative win (e.g. "94% of priority-5 targets still captured despite the failure").
5. **Close** — one slide on why the LLM-for-coordination / solver-for-combinatorics split is the right architecture, and name the disclosed simplification above as your next milestone.
