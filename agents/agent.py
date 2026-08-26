"""
`adk web` / `adk run` discover agents by convention: a package whose
__init__.py does `from . import agent`, and whose agent.py module exposes
a `root_agent`. All real logic lives in agents.py — this file just re-exports
it so both ADK's CLI discovery *and* our own FastAPI backend (which imports
`from agents.agents import mission_commander, replan_pipeline`) work from the
same source of truth.
"""
from .agents import root_agent, mission_commander, replan_pipeline

__all__ = ["root_agent", "mission_commander", "replan_pipeline"]
