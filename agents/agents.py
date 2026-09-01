"""
ADK-native Agent Definitions.

root_agent must be a real google.adk.agents.BaseAgent (or subclass) instance
for `adk web` / `adk run` to drive it through /run_sse. Plain functions with
type hints + docstrings are auto-wrapped as tools by ADK when passed in the
`tools=[...]` list — no manual tool-wrapping needed.
"""

from google.adk.agents import Agent
from google.adk.tools.agent_tool import AgentTool

# -----------------------------
# TOOL IMPORTS (UNCHANGED)
# -----------------------------
from tools.orbit_tools import (
    get_satellite_position,
    predict_imaging_window,
    apply_battery_drain,
    list_constellation,
)
from tools.weather_tools import get_cloud_cover
from tools.ground_station_tools import (
    list_ground_stations,
    check_downlink_availability,
    reserve_downlink,
)
from tools.qubo_solver import build_qubo, solve_qubo, decode_schedule

# Model used by every agent below. Swap this one constant if you move
# providers later (e.g. to a LiteLlm(model="openrouter/...") wrapper).
MODEL = "gemini-3.6-flash"


# -----------------------------
# Deterministic optimizer, exposed as a single ADK tool
# (QUBO solving isn't something an LLM should attempt itself — it just
# calls this and reports the result).
# -----------------------------

def run_optimizer(requests: list, windows: dict) -> dict:
    """Solves the imaging-schedule optimization problem via QUBO.

    Args:
        requests: list of pending imaging requests to schedule.
        windows: mapping of satellite_id -> available imaging/downlink windows.

    Returns:
        dict with the decoded schedule and the solver's reported energy.
    """
    Q = build_qubo(requests, windows)
    result = solve_qubo(Q, num_reads=100)
    schedule = decode_schedule(result, requests)
    return {"schedule": schedule, "energy": result.get("energy")}


# -----------------------------
# DOMAIN AGENTS (real ADK LlmAgents, each with real tools)
# -----------------------------

orbit_agent = Agent(
    name="orbit_agent",
    model=MODEL,
    description="Handles satellite position, battery, and imaging-window predictions.",
    instruction=(
        "You track the satellite constellation. Use your tools to fetch live "
        "positions/battery for satellites and to predict imaging windows. "
        "Report findings concisely."
    ),
    tools=[get_satellite_position, predict_imaging_window, apply_battery_drain, list_constellation],
)

weather_agent = Agent(
    name="weather_agent",
    model=MODEL,
    description="Checks cloud cover over imaging targets.",
    instruction=(
        "Given a latitude/longitude, use your tool to check cloud cover and "
        "state plainly whether the target is clear enough to image."
    ),
    tools=[get_cloud_cover],
)

ground_station_agent = Agent(
    name="ground_station_agent",
    model=MODEL,
    description="Handles ground-station downlink availability and reservations.",
    instruction=(
        "Use your tools to list ground stations, check downlink availability, "
        "and reserve downlink windows when asked."
    ),
    tools=[list_ground_stations, check_downlink_availability, reserve_downlink],
)

optimization_agent = Agent(
    name="optimization_agent",
    model=MODEL,
    description="Solves the imaging/downlink scheduling problem.",
    instruction=(
        "Use the run_optimizer tool to compute the optimal schedule given "
        "pending requests and available windows. Report the resulting "
        "schedule and its energy score."
    ),
    tools=[run_optimizer],
)


# -----------------------------
# MISSION COMMANDER (root agent)
# Delegates to the domain agents via AgentTool, and can also re-plan
# directly when told about an anomaly.
# -----------------------------

mission_commander = Agent(
    name="mission_commander",
    model=MODEL,
    description="Central coordinator for the autonomous satellite constellation.",
    instruction=(
        "You are Mission Commander for an autonomous satellite constellation. "
        "For imaging requests: consult orbit_agent for satellite state, "
        "weather_agent for cloud cover over the target, ground_station_agent "
        "for downlink availability, then optimization_agent to produce the "
        "final schedule. Summarize the resulting plan clearly for the operator.\n\n"
        "If told about an anomaly (e.g. a battery drop on a satellite), "
        "immediately re-check orbit_agent for the affected satellite's new "
        "state, then re-run optimization_agent to reassign any of its pending "
        "tasks to healthy satellites, and report what changed."
    ),
    tools=[
        AgentTool(agent=orbit_agent),
        AgentTool(agent=weather_agent),
        AgentTool(agent=ground_station_agent),
        AgentTool(agent=optimization_agent),
    ],
)


# -----------------------------
# REPLAN PIPELINE
# Kept as a separate handle (used by main.py's /anomaly route today) —
# it's just the same mission_commander, since re-planning is one of its
# built-in behaviors per the instruction above.
# -----------------------------

replan_pipeline = mission_commander


# -----------------------------
# ROOT AGENT — required by `adk web` / `adk run`
# -----------------------------

root_agent = mission_commander
