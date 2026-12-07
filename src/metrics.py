"""Rollout orchestration and daily performance metrics."""

from __future__ import annotations

from typing import Any

import numpy as np
from numpy.typing import NDArray

from src.controllers import (
    centralized_allocation,
    is_admissible,
    objective,
    proportional_allocation,
    replicator_allocation,
)
from src.model import Config, Scenario, assert_physical_state, make_local_requests


FloatArray = NDArray[np.float64]

# run a 24 h experiment for a chosen controller (different baselines)
def simulate(
    scenario: Scenario,
    config: Config,
    method: str,
    rounds: int | None = None,
) -> dict[str, Any]:
    n = config.n_stations
    inventory = np.zeros((config.horizon + 1, n), dtype=float)
    truck = np.zeros(config.horizon + 1, dtype=float)
    actions = np.zeros((config.horizon, n), dtype=float)
    hourly_cost = np.zeros(config.horizon, dtype=float)
    gaps = np.zeros(config.horizon, dtype=float)
    iterations = np.zeros(config.horizon, dtype=float)
    negotiation_seconds = np.zeros(config.horizon, dtype=float)
    scalar_counts = np.zeros(config.horizon, dtype=float)
    pass_flags = np.ones(config.horizon, dtype=bool)
    fallback_count = 0
    solver_failures = 0
    inventory[0] = scenario.initial_inventory
    truck[0] = config.initial_truck_inventory
    total_fleet = float(inventory[0].sum() + truck[0])
    assert_physical_state(inventory[0], truck[0], scenario.capacities, total_fleet)

    for hour in range(config.horizon):
        requests = make_local_requests(
            inventory[hour],
            scenario.demand[hour],
            scenario.references[hour + 1],
            scenario.capacities,
            scenario.visit_limits[hour],
            config,
        )
        if method == "No Rebalancing":
            allocation = np.zeros(n, dtype=float)
        elif method == "Proportional Allocation":
            allocation = proportional_allocation(requests, truck[hour], config)
        elif method == "Distributed Replicator":
            result = replicator_allocation(requests, config, rounds)
            gaps[hour] = result.nash_gap
            iterations[hour] = result.iterations
            negotiation_seconds[hour] = result.negotiation_seconds
            scalar_counts[hour] = result.scalars_exchanged
            pass_flags[hour] = is_admissible(result.allocation, requests, truck[hour], config)
            allocation = result.allocation
            if not pass_flags[hour]:
                fallback_count += 1
                allocation = proportional_allocation(requests, truck[hour], config)
        elif method == "Centralized Optimum":
            result = centralized_allocation(requests, truck[hour], config)
            allocation = result.allocation
            solver_failures += int(not result.solver_success)
        else:
            raise ValueError(f"Unknown controller: {method}")

        actions[hour] = requests.direction * allocation
        predicted_inventory = inventory[hour] - scenario.demand[hour] + actions[hour]
        if method == "No Rebalancing":
            predicted_inventory = np.clip(predicted_inventory, 0.0, scenario.capacities)
        inventory[hour + 1] = predicted_inventory
        truck[hour + 1] = truck[hour] - float(actions[hour].sum())
        hourly_cost[hour] = objective(allocation, requests.request)
        assert_physical_state(inventory[hour + 1], truck[hour + 1], scenario.capacities, total_fleet)

    comfort_min = 0.2 * scenario.capacities
    comfort_max = 0.8 * scenario.capacities
    final_inventory = inventory[1:]
    metrics: dict[str, Any] = {
        "J_daily": float(hourly_cost.sum()),
        "H_empty": int(np.count_nonzero(final_inventory <= 1e-8)),
        "H_full": int(np.count_nonzero(final_inventory >= scenario.capacities - 1e-8)),
        "H_comfort": int(
            np.count_nonzero((final_inventory < comfort_min) | (final_inventory > comfort_max))
        ),
        "average_nash_gap": float(gaps.mean()),
        "mean_iterations": float(iterations.mean()),
        "negotiation_seconds": float(negotiation_seconds.sum()),
        "scalars_exchanged_per_hour": float(scalar_counts.mean()),
        "admissibility_pass_rate": float(pass_flags.mean()),
        "fallback_count": fallback_count,
        "truck_utilization": float(allocation_sum(actions) / (config.horizon * config.handling_limit)),
        "central_solver_failures": solver_failures,
        "hourly_cost": hourly_cost,
        "inventory": inventory,
        "truck": truck,
        "actions": actions,
        "nash_gaps": gaps,
    }
    return metrics


def allocation_sum(actions: FloatArray) -> float:
    return float(np.abs(actions).sum())

# loops through all four methods 
def compare_to_centralized(results: dict[str, dict[str, Any]]) -> None:
    baseline = results["Centralized Optimum"]["J_daily"]
    denominator = max(float(baseline), 1e-12)
    for result in results.values():
        result["optimality_gap_percent"] = 100.0 * (result["J_daily"] - baseline) / denominator