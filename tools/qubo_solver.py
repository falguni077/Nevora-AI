"""
Optimization Agent tool: formulates the imaging-scheduling problem as a QUBO
(Quadratic Unconstrained Binary Optimization) and solves it.

Solver: dwave-neal (classical simulated annealing) is used by default because
it is fast, dependency-light, and runs anywhere — ideal for a live demo.
A genuine QAOA path via Qiskit's Aer simulator is included behind a flag for
when you want to show an actual quantum circuit; be upfront in your pitch
that this runs on a simulator, not quantum hardware, to avoid overclaiming.
"""
from __future__ import annotations
import itertools
from typing import Optional

import dimod
import neal

# ---- Problem model -------------------------------------------------------

class ImagingRequest:
    def __init__(self, req_id: str, lat: float, lon: float, priority: int):
        self.req_id = req_id
        self.lat = lat
        self.lon = lon
        self.priority = priority  # 1 (low) - 5 (critical)


def build_qubo(
    requests: list[dict],
    satellite_windows: dict,  # {sat_id: {req_id: {"window_found": bool, "battery_pct": float}}}
    penalty_conflict: float = 50.0,
    penalty_infeasible: float = 100.0,
) -> dict[tuple, float]:
    """
    Builds a QUBO dict: variable x_{sat,req} = 1 if satellite `sat` serves request `req`.

    Objective (to MAXIMIZE, so we negate for minimization):
        reward = sum(priority[req] * x[sat,req])
    Constraints (as penalties):
        - each request served by at most one satellite (conflict penalty)
        - infeasible pairs (no window, or battery too low) are heavily penalized
    """
    Q: dict[tuple, float] = {}
    var_ids = []
    for sat_id, windows in satellite_windows.items():
        for req in requests:
            req_id = req["req_id"]
            info = windows.get(req_id, {})
            feasible = info.get("window_found", False) and info.get("battery_pct", 0) > 20
            var = (sat_id, req_id)
            var_ids.append(var)
            # Linear term: negative reward (since neal MINIMIZES energy)
            reward = -float(req["priority"]) if feasible else penalty_infeasible
            Q[(var, var)] = Q.get((var, var), 0.0) + reward

    # Conflict penalty: two different satellites assigned to the same request
    by_request: dict[str, list] = {}
    for sat_id, req_id in var_ids:
        by_request.setdefault(req_id, []).append((sat_id, req_id))

    for req_id, vars_for_req in by_request.items():
        for v1, v2 in itertools.combinations(vars_for_req, 2):
            key = (v1, v2)
            Q[key] = Q.get(key, 0.0) + penalty_conflict

    return Q


def solve_qubo(Q: dict[tuple, float], num_reads: int = 200) -> dict:
    """Solves the QUBO with classical simulated annealing (stand-in for QAOA)."""
    bqm = dimod.BinaryQuadraticModel.from_qubo(Q)
    sampler = neal.SimulatedAnnealingSampler()
    sampleset = sampler.sample(bqm, num_reads=num_reads)
    best = sampleset.first
    assignment = {var: val for var, val in best.sample.items() if val == 1}
    return {
        "assignment": assignment,  # {(sat_id, req_id): 1, ...}
        "energy": best.energy,
        "num_reads": num_reads,
        "solver": "simulated_annealing (neal)",
    }


def solve_qubo_qaoa_simulated(Q: dict[tuple, float], reps: int = 2) -> Optional[dict]:
    """
    Optional literal QAOA path using Qiskit's Aer simulator, for demos that
    want to show an actual quantum circuit. Requires `pip install qiskit qiskit-aer qiskit-optimization`.
    Falls back to None if qiskit isn't installed — caller should use solve_qubo() instead.
    """
    try:
        from qiskit_optimization import QuadraticProgram
        from qiskit_optimization.algorithms import MinimumEigenOptimizer
        from qiskit_algorithms import QAOA
        from qiskit_algorithms.optimizers import COBYLA
        from qiskit.primitives import Sampler
    except ImportError:
        return None

    qp = QuadraticProgram()
    variables = sorted({v for pair in Q for v in pair})
    for v in variables:
        qp.binary_var(name=str(v))

    linear, quadratic = {}, {}
    for (v1, v2), coeff in Q.items():
        if v1 == v2:
            linear[str(v1)] = linear.get(str(v1), 0) + coeff
        else:
            quadratic[(str(v1), str(v2))] = quadratic.get((str(v1), str(v2)), 0) + coeff
    qp.minimize(linear=linear, quadratic=quadratic)

    qaoa = QAOA(sampler=Sampler(), optimizer=COBYLA(), reps=reps)
    optimizer = MinimumEigenOptimizer(qaoa)
    result = optimizer.solve(qp)

    assignment = {
        eval(name): 1 for name, val in zip([v.name for v in qp.variables], result.x) if val == 1
    }
    return {
        "assignment": assignment,
        "energy": result.fval,
        "solver": "QAOA (Qiskit Aer simulator)",
    }


def decode_schedule(solver_result: dict, requests: list[dict]) -> list[dict]:
    """Turns the raw QUBO assignment into a human-readable mission schedule."""
    req_by_id = {r["req_id"]: r for r in requests}
    schedule = []
    for (sat_id, req_id), val in solver_result["assignment"].items():
        req = req_by_id.get(req_id, {})
        schedule.append(
            {
                "satellite_id": sat_id,
                "request_id": req_id,
                "target_lat": req.get("lat"),
                "target_lon": req.get("lon"),
                "priority": req.get("priority"),
            }
        )
    schedule.sort(key=lambda s: -s.get("priority", 0))
    return schedule
