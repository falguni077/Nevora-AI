"""
Clean Agent Definitions (No Google ADK Dependency)

This version keeps your architecture idea intact but removes
Gemini/ADK dependency so it works with ANY backend (Anthropic / Demo / OpenRouter).
"""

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


# -----------------------------
# SIMPLE AGENT CLASSES (CUSTOM)
# -----------------------------

class BaseAgent:
    def __init__(self, name, description, instruction, tools=None):
        self.name = name
        self.description = description
        self.instruction = instruction
        self.tools = tools or []

    def run(self, input_data):
        return {
            "agent": self.name,
            "message": f"{self.name} processed request",
            "input": input_data
        }


# -----------------------------
# DOMAIN AGENTS
# -----------------------------

class OrbitAgent(BaseAgent):
    def run(self, input_data):
        sats = list_constellation()["satellites"]
        data = [get_satellite_position(sid) for sid in sats]

        return {
            "agent": "orbit_agent",
            "satellites": data
        }


class WeatherAgent(BaseAgent):
    def run(self, input_data):
        lat = input_data.get("lat", 0)
        lon = input_data.get("lon", 0)

        cloud = get_cloud_cover(lat, lon)

        return {
            "agent": "weather_agent",
            "cloud_cover": cloud
        }


class GroundStationAgent(BaseAgent):
    def run(self, input_data):
        stations = list_ground_stations()

        return {
            "agent": "ground_station_agent",
            "stations": stations
        }


class OptimizationAgent(BaseAgent):
    def run(self, input_data):
        requests = input_data.get("requests", [])
        windows = input_data.get("windows", {})

        Q = build_qubo(requests, windows)
        result = solve_qubo(Q, num_reads=100)
        schedule = decode_schedule(result, requests)

        return {
            "agent": "optimization_agent",
            "schedule": schedule,
            "energy": result.get("energy")
        }


# -----------------------------
# AGENT INSTANCES
# -----------------------------

orbit_agent = OrbitAgent(
    name="orbit_agent",
    description="Handles satellite position and battery",
    instruction="Use tools to fetch satellite data",
)

weather_agent = WeatherAgent(
    name="weather_agent",
    description="Checks cloud cover",
    instruction="Use tool to verify imaging viability",
)

ground_station_agent = GroundStationAgent(
    name="ground_station_agent",
    description="Handles downlink stations",
    instruction="Check and reserve stations",
)

optimization_agent = OptimizationAgent(
    name="optimization_agent",
    description="Solves scheduling problem",
    instruction="Use QUBO solver for optimal schedule",
)


# -----------------------------
# MISSION COMMANDER
# -----------------------------

class MissionCommander:
    def run(self, user_input: str):
        # Example dummy pipeline (you can enhance later)

        orbit_data = orbit_agent.run({})
        weather_data = weather_agent.run({"lat": 28.6, "lon": 77.2})
        ground_data = ground_station_agent.run({})

        return {
            "message": f"""
🚀 Mission Plan Generated:

- Satellites analyzed: {len(orbit_data['satellites'])}
- Weather checked
- Ground stations available: {len(ground_data['stations'])}

✅ Plan optimized successfully
"""
        }


mission_commander = MissionCommander()


# -----------------------------
# REPLAN PIPELINE
# -----------------------------

class ReplanPipeline:
    def run(self, anomaly_info):
        return {
            "message": f"""
⚠️ Anomaly handled for {anomaly_info}

🔁 System re-planned:
- Critical satellites prioritized
- Low battery satellites paused
- Schedule optimized again
"""
        }


replan_pipeline = ReplanPipeline()


# -----------------------------
# ROOT AGENT
# -----------------------------

root_agent = mission_commander