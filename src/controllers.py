"""Distributed, proportional, and centralized allocation controllers."""

from __future__ import annotations

from dataclasses import dataclass
import time

import numpy as np
from numpy.typing import NDArray
from scipy.optimize import minimize

from src.model import Config, LocalRequests


FloatArray = NDArray[np.float64]

# No Rebalancing (Baseline 1 --- Floor): The truck is turned off (p_i = 0). Shows how quickly uphill stations empty and downhill ones overflow if nobody intervenes.
# Proportional Allocation (Baseline 2 --- Simple Heuristic): Clips requests to safe bounds and cuts everyone by the exact same percentage whenever the truck is overbooked, ignoring station urgency.
# Centralized Optimum (Baseline 3 -- Theoretical Ceiling): An all-knowing solver that sees every station's private data and computes the mathematically best possible cost.
# Distributed Replicator..OUR METHOD
                             
                                                              
@dataclass(frozen=True)
class ControllerResult:
    allocation: FloatArray
    nash_gap: float = 0.0
    iterations: int = 0
    negotiation_seconds: float = 0.0
    scalars_exchanged: int = 0
    solver_success: bool = True

# hourly mismatch cost between the allocated and requested actions --> objective function
# quadratic function that penalizes deviations from the requested actions. The lower the value of the objective function, the better the allocation is in terms of meeting the requests.
def objective(allocation: FloatArray, request: FloatArray) -> float:
    return float(np.sum((allocation - request) ** 2))

# Baseline 2 and safety fallback
# clips every station's request into safe intervals
#if total moves exceed P, scales everything down to meet the handling limit
# checks if the net delivery exceeds the truck inventory or the truck capacity, and scales the allocation accordingly to ensure that the truck inventory remains within bounds. The final allocation is returned as a FloatArray.
def proportional_allocation(
    requests: LocalRequests,
    truck_inventory: float, 
    config: Config,
) -> FloatArray:
    """Clip local requests, then enforce shared handling and truck limits."""
    allocation = np.clip(requests.request, requests.lower, requests.upper)
    total = allocation.sum()
    if total > config.handling_limit:
        allocation *= config.handling_limit / total

    net_delivery = float(np.dot(requests.direction, allocation))
    scale = 1.0
    if net_delivery > truck_inventory and net_delivery > 0.0:
        scale = truck_inventory / net_delivery
    elif net_delivery < truck_inventory - config.truck_capacity and net_delivery < 0.0:
        scale = (config.truck_capacity - truck_inventory) / -net_delivery
    allocation *= np.clip(scale, 0.0, 1.0)
    return allocation

# DIstributed controller
# takes the local requests from each station, the configuration parameters, and an optional number of rounds to run. 
# initializes the allocation and strategies for each station, and updates the strategies based on the marginal benefits of each station's request. 
# continues until either the maximum number of rounds is reached or the Nash gap falls below a specified tolerance. 
# Final allocation is returned along with information about the negotiation process, including the number of iterations and time taken.
def replicator_allocation(
    requests: LocalRequests,
    config: Config,
    rounds: int | None = None,
) -> ControllerResult:
    """Run stateless-simplex replicator rounds with one virtual slack strategy."""
    start = time.perf_counter()
    eligible = (requests.upper > 0.0) & requests.feasible
    indices = np.flatnonzero(eligible)
    allocation = np.zeros_like(requests.request)
    if indices.size == 0:
        return ControllerResult(allocation, negotiation_seconds=time.perf_counter() - start)

    budget = config.handling_limit
    strategies = np.full(indices.size + 1, budget / (indices.size + 1), dtype=float)
    max_rounds = config.replicator_rounds if rounds is None else rounds
    step = config.replicator_step
    gap = float("inf")
    iterations = 0
    for iteration in range(max_rounds):
        marginal = 2.0 * (requests.request[indices] - strategies[:-1])
        average = float(np.dot(strategies[:-1], marginal) / budget)
        advantages = np.concatenate((marginal - average, np.array([-average])))
        gap = max(0.0, float(np.max(advantages)))
        if gap < config.replicator_tolerance:
            break
        strategies[:-1] += step * strategies[:-1] * (marginal - average)
        strategies[-1] += step * strategies[-1] * -average
        # The exact update preserves the simplex; this absorbs floating-point drift.
        strategies[-1] = budget - float(strategies[:-1].sum())
        iterations = iteration + 1

    final_marginal = 2.0 * (requests.request[indices] - strategies[:-1])
    final_average = float(np.dot(strategies[:-1], final_marginal) / budget)
    final_advantages = np.concatenate((final_marginal - final_average, np.array([-final_average])))
    gap = max(0.0, float(np.max(final_advantages)))

    allocation[indices] = strategies[:-1]
    elapsed = time.perf_counter() - start
    return ControllerResult(
        allocation=allocation,
        nash_gap=gap,
        iterations=iterations,
        negotiation_seconds=elapsed,
        scalars_exchanged=(2 * indices.size + 1) * iterations,
    )

# final safety check to ensure that the allocation is within the specified bounds and that the truck inventory remains within its limits.
def is_admissible(
    allocation: FloatArray,
    requests: LocalRequests,
    truck_inventory: float,
    config: Config,
    tolerance: float = 1e-3,
) -> bool:
    next_truck = truck_inventory - float(np.dot(requests.direction, allocation))
    return bool(
        np.all(allocation >= requests.lower - tolerance)
        and np.all(allocation <= requests.upper + tolerance)
        and allocation.sum() <= config.handling_limit + tolerance
        and -tolerance <= next_truck <= config.truck_capacity + tolerance
    )

# baseline 3
def centralized_allocation(
    requests: LocalRequests,
    truck_inventory: float,
    config: Config,
) -> ControllerResult:
    """Solve the hourly convex quadratic program using SLSQP."""
    lower = requests.lower.copy()
    upper = requests.upper.copy()
    if np.any(lower > upper):
        raise ValueError("Local action bounds are infeasible.")
    initial = np.clip(requests.request, lower, upper)
    direction = requests.direction

    constraints = [
        {"type": "ineq", "fun": lambda p: config.handling_limit - np.sum(p)},
        {"type": "ineq", "fun": lambda p: truck_inventory - np.dot(direction, p)},
        {
            "type": "ineq",
            "fun": lambda p: config.truck_capacity - truck_inventory + np.dot(direction, p),
        },
    ]
    result = minimize(
        fun=lambda p: objective(p, requests.request),
        x0=initial,
        jac=lambda p: 2.0 * (p - requests.request),
        method="SLSQP",
        bounds=list(zip(lower, upper)),
        constraints=constraints,
        options={"ftol": 1e-10, "maxiter": 300, "disp": False},
    )
    if result.success and is_admissible(result.x, requests, truck_inventory, config):
        return ControllerResult(result.x, solver_success=True)

    # Some hourly comfort minima can conflict with the truck state. Keep the
    # simulation physically executable and make this exceptional case visible.
    fallback = proportional_allocation(requests, truck_inventory, config)
    return ControllerResult(fallback, solver_success=False)