"""
Agent definitions for the Autonomous Satellite Mission Planner.

Architecture:
    mission_commander (LlmAgent, coordinator)
        -> orbit_agent          (tools: orbit_tools.py)
        -> weather_agent        (tools: weather_tools.py)
        -> ground_station_agent (tools: ground_station_tools.py)
        -> optimization_agent   (tools: qubo_solver.py)

    replan_pipeline (SequentialAgent) — deterministic re-plan sequence used
    when an anomaly is reported, so the reaction is guaranteed rather than
    left to LLM judgment (critical for demo reliability).
"""
from google.adk.agents import Agent, SequentialAgent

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

MODEL_FAST = "gemini-3.6-flash"
MODEL_REASONING = "gemini-3.6-flash"

# ---------------------------------------------------------------------------
# Domain agents — built via factory functions so mission_commander and
# replan_pipeline can each get their own genuinely separate instances.
# (ADK agent instances can only have ONE parent; model_copy() carries over
# internal parent-tracking state, so a real re-construction is required.)
# ---------------------------------------------------------------------------

def make_orbit_agent(name: str = "orbit_agent") -> Agent:
    return Agent(
        name=name,
        model=MODEL_FAST,
        description="Tracks satellite positions, battery/power state, and predicts imaging windows.",
        instruction=(
            "You are the Orbit Agent for a satellite constellation. "
            "Use your tools to report satellite positions, battery levels, and predicted "
            "imaging windows over requested targets. Always call a tool rather than guessing "
            "orbital data. Flag any satellite with battery_pct below 25 as CRITICAL."
        ),
        tools=[get_satellite_position, predict_imaging_window, apply_battery_drain, list_constellation],
    )


def make_weather_agent(name: str = "weather_agent") -> Agent:
    return Agent(
        name=name,
        model=MODEL_FAST,
        description="Checks cloud cover over imaging targets to confirm line-of-sight viability.",
        instruction=(
            "You are the Weather Agent. Use get_cloud_cover to check whether a target is "
            "viable for imaging (cloud_cover_pct below 40 = viable). Always call the tool; "
            "never estimate cloud cover yourself."
        ),
        tools=[get_cloud_cover],
    )


def make_ground_station_agent(name: str = "ground_station_agent") -> Agent:
    return Agent(
        name=name,
        model=MODEL_FAST,
        description="Manages ground station downlink availability and reservations.",
        instruction=(
            "You are the Ground Station Agent. Use your tools to check downlink capacity "
            "and reserve downlink windows for satellites after they capture imagery. "
            "Never assume capacity — always check first."
        ),
        tools=[list_ground_stations, check_downlink_availability, reserve_downlink],
    )


orbit_agent = make_orbit_agent()
weather_agent = make_weather_agent()
ground_station_agent = make_ground_station_agent()


def run_optimization(requests_json: list[dict], satellite_windows_json: dict) -> dict:
    """Builds and solves the QUBO mission-scheduling problem.

    Args:
        requests_json: List of {"req_id","lat","lon","priority"} imaging requests.
        satellite_windows_json: Map of satellite_id -> req_id -> {"window_found","battery_pct"}.
    """
    Q = build_qubo(requests_json, satellite_windows_json)
    result = solve_qubo(Q, num_reads=200)
    schedule = decode_schedule(result, requests_json)
    return {"schedule": schedule, "solver_energy": result["energy"], "solver": result["solver"]}


def make_optimization_agent(name: str = "optimization_agent") -> Agent:
    return Agent(
        name=name,
        model=MODEL_FAST,
        description="Solves the constellation scheduling problem as a QUBO using simulated annealing.",
        instruction=(
            "You are the Optimization Agent. Given imaging requests and satellite feasibility "
            "windows (gathered from orbit_agent, weather_agent, ground_station_agent), call "
            "run_optimization to compute the mathematically optimal schedule. Always call the "
            "tool — never propose a schedule from reasoning alone; the scheduling problem is "
            "combinatorially hard and requires the solver."
        ),
        tools=[run_optimization],
    )


optimization_agent = make_optimization_agent()

# ---------------------------------------------------------------------------
# Mission Commander — LLM-driven coordinator
# ---------------------------------------------------------------------------

mission_commander = Agent(
    name="mission_commander",
    model=MODEL_REASONING,
    description="Coordinates the satellite constellation: ingests requests, delegates to domain agents, and reports the final schedule.",
    instruction=(
        "You are the Mission Commander for an autonomous satellite constellation. "
        "You receive imaging requests with priorities and coordinate specialist agents:\n"
        "- orbit_agent: satellite position, battery, imaging windows\n"
        "- weather_agent: cloud cover / imaging viability\n"
        "- ground_station_agent: downlink capacity and reservations\n"
        "- optimization_agent: computes the final optimal schedule (QUBO solver)\n\n"
        "Workflow: for each imaging request, ask orbit_agent for imaging windows per "
        "satellite, ask weather_agent to confirm viability, then pass the combined "
        "feasibility data to optimization_agent to compute the schedule. After scheduling, "
        "use ground_station_agent to reserve downlink windows for the satellites involved. "
        "If told a satellite has had an anomaly (e.g. battery drop), immediately re-run this "
        "workflow to produce an updated schedule and explain what changed and why."
    ),
    sub_agents=[orbit_agent, weather_agent, ground_station_agent, optimization_agent],
)

# ---------------------------------------------------------------------------
# Deterministic re-plan pipeline (triggered by anomaly events, not LLM choice)
# ---------------------------------------------------------------------------
# NOTE: an ADK agent instance can only have one parent, and orbit_agent /
# weather_agent / ground_station_agent / optimization_agent are already
# children of mission_commander. So the re-plan pipeline uses freshly built
# instances (same tools, distinct objects) via the factory functions above.

_replan_orbit_agent = make_orbit_agent("replan_orbit_agent")
_replan_weather_agent = make_weather_agent("replan_weather_agent")
_replan_ground_station_agent = make_ground_station_agent("replan_ground_station_agent")
_replan_optimization_agent = make_optimization_agent("replan_optimization_agent")

replan_pipeline = SequentialAgent(
    name="replan_pipeline",
    description="Deterministic anomaly-triggered re-plan: re-check orbit/weather/ground data, then re-optimize.",
    sub_agents=[
        _replan_orbit_agent,
        _replan_weather_agent,
        _replan_ground_station_agent,
        _replan_optimization_agent,
    ],
)

# Root agent ADK's `adk web` / `adk run` look for
root_agent = mission_commander
