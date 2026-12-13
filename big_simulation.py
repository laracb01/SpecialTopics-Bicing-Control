"""Small, readable Bicing rebalancing simulation.

The physical model and replicator equations follow the supplied project PDF.
Physical bike counts (demand, inventory, reference, movement) are integers.
Replicator payoffs and intermediate iterates are numerical optimization variables.
"""
from __future__ import annotations

import argparse
import colorsys
import csv
import itertools
import math
import time
from pathlib import Path
from typing import Dict, List, Tuple

import matplotlib.colors as mcolors
import matplotlib.pyplot as plt
from matplotlib.ticker import MaxNLocator

import big_config as cfg


def round_int(value: float) -> int:
    """Round nonnegative/positive physical quantities to nearest integer, half up."""
    return int(math.floor(value + 0.5)) if value >= 0 else int(math.ceil(value - 0.5))


def demand_at_hour(hour: int) -> List[int]:
    """Build a balanced demand vector across the three station groups."""
    up = int(cfg.UPHILL_DEMAND_PROFILE.get(hour, 0))
    middle = int(cfg.MIDDLE_DEMAND_PROFILE.get(hour, 0))
    down = int(cfg.DOWNHILL_DEMAND_PROFILE.get(hour, 0))
    demand = (
        [up] * len(cfg.UPHILL_STATIONS)
        + [middle] * len(cfg.MIDDLE_STATIONS)
        + [down] * len(cfg.DOWNHILL_STATIONS)
    )
    assert sum(demand) == 0, f"Demand must balance at hour {hour}: {demand}"
    return demand


def redistribute_outage_demand(
    demand: List[int], unavailable_stations: List[int]
) -> List[int]:
    """Move each affected group's demand evenly across its remaining stations."""
    groups = (
        cfg.UPHILL_STATIONS,
        cfg.MIDDLE_STATIONS,
        cfg.DOWNHILL_STATIONS,
    )
    unavailable = set(unavailable_stations)
    if any(i < 0 or i >= cfg.N_STATIONS for i in unavailable):
        raise ValueError("Unavailable station indexes must be within the network.")

    redistributed = demand[:]
    for group in groups:
        affected = unavailable.intersection(group)
        if not affected:
            continue
        active = [i for i in group if i not in unavailable]
        if not active:
            raise ValueError("An outage cannot disable every station in a group.")

        unavailable_demand = sum(demand[i] for i in affected)
        sign = 1 if unavailable_demand >= 0 else -1
        base, remainder = divmod(abs(unavailable_demand), len(active))
        for i in affected:
            redistributed[i] = 0
        for offset, i in enumerate(active):
            redistributed[i] += sign * (base + int(offset < remainder))

    assert sum(redistributed) == sum(demand)
    assert sum(redistributed) == 0, "Redistributed demand must remain balanced."
    return redistributed


def reference_at_hour(hour: int) -> List[int]:
    """Return the configured desired inventory for each station at this hour."""
    return [int(v) for v in cfg.REFERENCE_INVENTORY_BY_HOUR[hour]]


def cap_demand_to_feasible_trips(
    inventory: List[int], demand: List[int]
) -> Tuple[List[int], List[int]]:
    """Cap trips by aggregate origin stock and destination docks, preserving balance."""
    if len(inventory) != cfg.N_STATIONS or len(demand) != cfg.N_STATIONS:
        raise ValueError("Inventory and demand must contain one entry per station.")

    origins = [i for i in range(cfg.N_STATIONS) if demand[i] > 0]
    destinations = [i for i in range(cfg.N_STATIONS) if demand[i] < 0]
    requested_out = sum(demand[i] for i in origins)
    requested_in = sum(-demand[i] for i in destinations)
    available = [max(0, inventory[i]) for i in origins]
    free_docks = [
        max(0, cfg.STATION_CAPACITY[i] - inventory[i]) for i in destinations
    ]
    origin_limits = [
        min(demand[i], available[k]) for k, i in enumerate(origins)
    ]
    destination_limits = [
        min(-demand[i], free_docks[k]) for k, i in enumerate(destinations)
    ]
    total_trips = min(
        requested_out,
        sum(available),
        requested_in,
        sum(free_docks),
        sum(origin_limits),
        sum(destination_limits),
    )

    def distribute(total: int, limits: List[int]) -> List[int]:
        """Allocate integer trips proportionally without exceeding station limits."""
        allocation = [0] * len(limits)
        remaining = total
        while remaining:
            active = [i for i, limit in enumerate(limits) if allocation[i] < limit]
            if not active:
                raise AssertionError("Trip cap exceeds aggregate station feasibility.")
            weight_total = sum(limits[i] for i in active)
            quotas = {
                i: remaining * limits[i] / weight_total for i in active
            }
            added = 0
            for i in active:
                amount = min(
                    limits[i] - allocation[i], int(math.floor(quotas[i]))
                )
                allocation[i] += amount
                remaining -= amount
                added += amount
            if remaining:
                ranked = sorted(
                    active,
                    key=lambda i: (quotas[i] - math.floor(quotas[i]), limits[i], -i),
                    reverse=True,
                )
                for i in ranked:
                    if not remaining:
                        break
                    if allocation[i] < limits[i]:
                        allocation[i] += 1
                        remaining -= 1
                        added += 1
            if not added:
                raise AssertionError("Integer trip distribution made no progress.")
        return allocation

    served = [0] * cfg.N_STATIONS
    origin_trips = distribute(total_trips, origin_limits)
    destination_trips = distribute(total_trips, destination_limits)
    for k, i in enumerate(origins):
        served[i] = origin_trips[k]
    for k, i in enumerate(destinations):
        served[i] = -destination_trips[k]
    assert sum(served) == 0, f"Served demand must balance: {served}"

    unmet = [abs(demand[i]) - abs(served[i]) for i in range(cfg.N_STATIONS)]
    return served, unmet


def clip(value: float, lower: float, upper: float) -> float:
    return min(upper, max(lower, value))


def local_allocation_bounds(
    inventory: List[int],
    demand: List[int],
    sigma: List[int],
    relax_comfort: bool = False,
    station_visit_limits: List[int] | None = None,
) -> Tuple[List[int], List[int]]:
    """Equations (13)-(17): derive integer admissible bounds on unsigned p_i.

    When relax_comfort=False, enforces the operational comfort band [0.2*C_i, 0.8*C_i].
    When relax_comfort=True, relaxes station bounds to physical dock limits [0, C_i]
    to preserve physical feasibility during extreme demand surges.
    """
    visit_limits = (
        cfg.PER_STATION_VISIT_LIMIT
        if station_visit_limits is None
        else station_visit_limits
    )
    lows, highs = [], []
    for i in range(cfg.N_STATIONS):
        cap = int(cfg.STATION_CAPACITY[i])
        if relax_comfort:
            xmin = 0
            xmax = cap
        else:
            xmin = round_int(cfg.COMFORT_MIN_FRACTION * cap)
            xmax = round_int(cfg.COMFORT_MAX_FRACTION * cap)
        q = int(visit_limits[i])

        # Signed-control interval:
        # l_u = max(-q, xmin - x + D), h_u = min(q, xmax - x + D).
        l_u = max(-q, xmin - inventory[i] + demand[i])
        h_u = min(q, xmax - inventory[i] + demand[i])

        if sigma[i] == 1:          # delivery: u = +p
            lo, hi = max(0, l_u), max(0, h_u)
        elif sigma[i] == -1:       # pickup: u = -p
            lo, hi = max(0, -h_u), max(0, -l_u)
        else:
            lo, hi = 0, 0

        lows.append(int(lo))
        highs.append(int(hi))
    return lows, highs


def truck_feasible(
    p: List[int],
    sigma: List[int],
    truck_inventory: int,
    station_visit_limits: List[int] | None = None,
) -> bool:
    """Check equations (9), (10), and (18) for integer allocations."""
    visit_limits = (
        cfg.PER_STATION_VISIT_LIMIT
        if station_visit_limits is None
        else station_visit_limits
    )
    if sum(p) > cfg.HOURLY_HANDLING_CAPACITY:
        return False
    if any(
        p[i] < 0 or p[i] > visit_limits[i]
        for i in range(cfg.N_STATIONS)
    ):
        return False
    next_b = truck_inventory - sum(sigma[i] * p[i] for i in range(cfg.N_STATIONS))
    return 0 <= next_b <= cfg.TRUCK_CAPACITY


def is_admissible(
    p: List[int],
    lows: List[int],
    highs: List[int],
    sigma: List[int],
    truck_inventory: int,
    inventory: List[int],
    demand: List[int],
    require_comfort: bool = True,
    station_visit_limits: List[int] | None = None,
) -> bool:
    """Equation (30): verify local bounds, handling cap, truck rack, and station bounds."""
    n = cfg.N_STATIONS
    visit_limits = (
        cfg.PER_STATION_VISIT_LIMIT
        if station_visit_limits is None
        else station_visit_limits
    )
    if any(lows[i] > highs[i] for i in range(n)):
        return False
    if any(not (lows[i] <= p[i] <= highs[i]) for i in range(n)):
        return False
    if any(sigma[i] == 0 and p[i] != 0 for i in range(n)):
        return False
    if not truck_feasible(p, sigma, truck_inventory, station_visit_limits):
        return False

    for i in range(n):
        cap = int(cfg.STATION_CAPACITY[i])
        next_x = inventory[i] + sigma[i] * p[i] - demand[i]
        if not (0 <= next_x <= cap):
            return False
        if require_comfort and visit_limits[i] > 0:
            xmin = round_int(cfg.COMFORT_MIN_FRACTION * cap)
            xmax = round_int(cfg.COMFORT_MAX_FRACTION * cap)
            if not (xmin <= next_x <= xmax):
                return False
    return True


def integerize_allocation(
    p_float: List[float],
    lows: List[int],
    highs: List[int],
    sigma: List[int],
    truck_inventory: int,
    station_visit_limits: List[int] | None = None,
) -> List[int] | None:
    """Round projected continuous p to integers without breaking hard constraints.

    Start at the mandatory integer lower bounds, then add units in descending
    fractional/continuous preference order while all coupled truck constraints hold.
    
    Example: two stations with continuous p=[2.7, 1.3], lows=[2, 1], highs=[3, 2], q = 2. The first pass adds one unit to station 1 because it has highest fractional part (2.7->3), then adds one unit to station 2 (1.3->2) in the second pass. We have reached the upper bounds and the q limit, so the final integer allocation is [3, 2]. 
    """
    if any(lows[i] > highs[i] for i in range(cfg.N_STATIONS)):
        return None
    p = lows[:]
    if not truck_feasible(p, sigma, truck_inventory, station_visit_limits):
        return None

    candidates = []
    for i in range(cfg.N_STATIONS):
        target = clip(p_float[i], lows[i], highs[i])
        candidates.append((target - math.floor(target), target, i))
    candidates.sort(reverse=True)

    changed = True
    while changed:
        changed = False
        for _, target, i in candidates:
            if p[i] >= highs[i] or p[i] >= target:
                continue
            trial = p[:]
            trial[i] += 1
            if truck_feasible(trial, sigma, truck_inventory, station_visit_limits):
                p = trial
                changed = True
    return p


def truck_penalty(b_pred: float) -> float:
    """Equation (23): smooth warning penalty for low/high predicted truck inventory."""
    mu = cfg.TRUCK_PENALTY_MU
    eps = cfg.TRUCK_PENALTY_EPSILON
    b_l = cfg.TRUCK_WARNING_LOWER
    b_u = cfg.TRUCK_WARNING_UPPER
    return mu * (
        1.0 / (1.0 + math.exp((b_pred - b_l) / eps))
        - 1.0 / (1.0 + math.exp((b_u - b_pred) / eps))
    )


def compute_requests_and_bounds(
    inventory: List[int], demand: List[int], reference: List[int]
) -> Tuple[List[int], List[int], List[int], List[int], bool]:
    """Equations (13)-(22) with automatic comfort-band relaxation if strictly infeasible.

    Returns (sigma, requests, lows, highs, used_relaxed_bounds).
    """
    n = cfg.N_STATIONS
    predicted = [inventory[i] - demand[i] for i in range(n)]
    error = [reference[i] - predicted[i] for i in range(n)]
    sigma = [1 if e > 0 else (-1 if e < 0 else 0) for e in error]
    tau = cfg.REQUEST_TIME_CONSTANT
    requests = [round_int(abs(e) / tau) for e in error]

    # 1. Try strict operational comfort bounds [0.2*C_i, 0.8*C_i]
    lows, highs = local_allocation_bounds(inventory, demand, sigma, relax_comfort=False)
    strict_ok = (
        sum(lows) <= cfg.HOURLY_HANDLING_CAPACITY
        and all(lows[i] <= highs[i] for i in range(n))
        and truck_feasible(lows, sigma, cfg.INITIAL_TRUCK_INVENTORY if False else 0) is not None
    )
    if strict_ok:
        return sigma, requests, lows, highs, False

    # 2. Relax to physical dock bounds [0, C_i] to preserve feasibility
    lows_rel, highs_rel = local_allocation_bounds(
        inventory, demand, sigma, relax_comfort=True
    )
    return sigma, requests, lows_rel, highs_rel, True


def compute_feasible_bounds(
    inventory: List[int],
    demand: List[int],
    reference: List[int],
    truck_inventory: int,
    station_visit_limits: List[int] | None = None,
) -> Tuple[List[int], List[int], List[int], List[int], bool]:
    """Compute bounds, relaxing comfort bands to [0, C_i] if strict comfort is infeasible."""
    n = cfg.N_STATIONS
    predicted = [inventory[i] - demand[i] for i in range(n)]
    error = [reference[i] - predicted[i] for i in range(n)]
    sigma = [1 if e > 0 else (-1 if e < 0 else 0) for e in error]
    tau = cfg.REQUEST_TIME_CONSTANT
    requests = [round_int(abs(e) / tau) for e in error]
    visit_limits = (
        cfg.PER_STATION_VISIT_LIMIT
        if station_visit_limits is None
        else station_visit_limits
    )
    for i, limit in enumerate(visit_limits):
        if limit == 0:
            sigma[i] = 0
            requests[i] = 0

    lows, highs = local_allocation_bounds(
        inventory, demand, sigma, relax_comfort=False,
        station_visit_limits=visit_limits,
    )
    if (
        sum(lows) <= cfg.HOURLY_HANDLING_CAPACITY
        and all(lows[i] <= highs[i] for i in range(n))
        and integerize_allocation(
            [float(v) for v in lows], lows, highs, sigma, truck_inventory,
            station_visit_limits=visit_limits,
        ) is not None
    ):
        return sigma, requests, lows, highs, False

    # Relax comfort bands to physical limits [0, C_i]
    lows_rel, highs_rel = local_allocation_bounds(
        inventory, demand, sigma, relax_comfort=True,
        station_visit_limits=visit_limits,
    )
    return sigma, requests, lows_rel, highs_rel, True


def proportional_allocate(
    inventory: List[int],
    demand: List[int],
    reference: List[int],
    truck_inventory: int,
    station_visit_limits: List[int] | None = None,
) -> Tuple[List[int], List[int], List[int], List[float], bool]:
    """Baseline 2 & safety fallback (Section 4.2): proportional capacity distribution.

    1. Clip requests to admissible bounds [l_i, h_i].
    2. Scale proportionally if total moves exceed P.
    3. Scale the binding direction (deliveries or pickups) if truck rack limits [0, M]
       would be exceeded, then integerize within bounds.
    """
    n = cfg.N_STATIONS
    sigma, requests, lows, highs, relaxed = compute_feasible_bounds(
        inventory, demand, reference, truck_inventory, station_visit_limits
    )

    if sum(lows) > cfg.HOURLY_HANDLING_CAPACITY or any(
        lows[i] > highs[i] for i in range(n)
    ):
        return [0] * n, sigma, requests, [0.0] * n, False

    p_float = [clip(float(requests[i]), lows[i], highs[i]) for i in range(n)]
    P = float(cfg.HOURLY_HANDLING_CAPACITY)
    total = sum(p_float)
    if total > P and total > 0.0:
        scale_p = P / total
        p_float = [
            clip(p_float[i] * scale_p, lows[i], highs[i]) for i in range(n)
        ]

    # Enforce onboard truck rack constraint: 0 <= b - sum(sigma_i * p_i) <= M
    deliveries = sum(p_float[i] for i in range(n) if sigma[i] == 1)
    pickups = sum(p_float[i] for i in range(n) if sigma[i] == -1)
    net_delivery = deliveries - pickups

    if net_delivery > truck_inventory and deliveries > 0.0:
        max_deliveries = truck_inventory + pickups
        deliv_scale = max(0.0, min(1.0, max_deliveries / deliveries))
        for i in range(n):
            if sigma[i] == 1:
                p_float[i] = clip(p_float[i] * deliv_scale, lows[i], highs[i])
    elif -net_delivery > (cfg.TRUCK_CAPACITY - truck_inventory) and pickups > 0.0:
        max_pickups = (cfg.TRUCK_CAPACITY - truck_inventory) + deliveries
        pick_scale = max(0.0, min(1.0, max_pickups / pickups))
        for i in range(n):
            if sigma[i] == -1:
                p_float[i] = clip(p_float[i] * pick_scale, lows[i], highs[i])

    p_int = integerize_allocation(
        p_float, lows, highs, sigma, truck_inventory, station_visit_limits
    )
    if p_int is None:
        return [0] * n, sigma, requests, p_float, False

    ok = is_admissible(
        p_int,
        lows,
        highs,
        sigma,
        truck_inventory,
        inventory,
        demand,
        require_comfort=not relaxed,
        station_visit_limits=station_visit_limits,
    )
    return p_int, sigma, requests, p_float, ok


def replicator_allocate(
    inventory: List[int],
    demand: List[int],
    reference: List[int],
    truck_inventory: int,
    station_visit_limits: List[int] | None = None,
) -> Tuple[List[int], List[int], List[int], List[float], float, List[float], int, int, float, bool]:
    """Compute one-hour allocation using equations (19)-(30) with admissibility check.
    
    It does so in these steps:
    1. Compute station requests and admissible bounds (l_i, h_i) using equations (13)-(22).
    2. Initialize p_i to the lower bounds l_i, then scale proportionally to fill the hourly handling capacity P.
    3. Iterate the replicator dynamics (19)-(30) for a fixed number of rounds, or until the Nash gap is sufficiently small.
    4. Project the continuous allocation to integers while preserving feasibility.
    5. Return the integer allocation, sigma, requests, and continuous p for analysis.
    6. If no feasible integer allocation exists, return zero allocation as a safety outcome.

    Returns:
        (p_int, sigma, requests, p_float, final_gap, gap_history,
         iterations_run, scalars_exchanged, elapsed_sec, admissible_ok)
    """
    t_start = time.perf_counter()
    n = cfg.N_STATIONS
    sigma, requests, lows, highs, relaxed = compute_feasible_bounds(
        inventory, demand, reference, truck_inventory, station_visit_limits
    )

    if sum(lows) > cfg.HOURLY_HANDLING_CAPACITY or any(
        lows[i] > highs[i] for i in range(n)
    ):
        elapsed = time.perf_counter() - t_start
        return [0] * n, sigma, requests, [0.0] * n, 0.0, [], 0, 0, elapsed, False

    P = cfg.HOURLY_HANDLING_CAPACITY
    p = [0.0] * n
    for i in range(n):
        if highs[i] > 0:
            p[i] = max(float(lows[i]), 0.05)
    if sum(p) > P:
        p = [float(v) for v in lows]
    slack = max(0.05, P - sum(p))
    total = sum(p) + slack
    p = [v * P / total for v in p]
    slack = P - sum(p)

    def _compute_nash_gap(
        p_vec: List[float], s_val: float, benefits: List[float], f_bar: float
    ) -> float:
        gap = 0.0
        for i in range(n):
            if highs[i] <= 0:
                continue
            if p_vec[i] < highs[i] - 1e-7:
                gap = max(gap, benefits[i] - f_bar)
            if p_vec[i] > lows[i] + 1e-7:
                gap = max(gap, f_bar - benefits[i])
        if s_val < P - 1e-7:
            gap = max(gap, -f_bar)
        if s_val > 1e-7:
            gap = max(gap, f_bar)
        return float(gap)

    weights = cfg.ALLOCATION_WEIGHT
    gap_history: List[float] = []
    final_gap = 0.0
    iterations_run = 0
    alpha_broadcasts = 0

    for rnd in range(cfg.REPLICATOR_ROUNDS):
        b_pred = truck_inventory - sum(sigma[i] * p[i] for i in range(n))
        penalty = truck_penalty(b_pred)
        benefits = [
            2.0 * weights[i] * (requests[i] - p[i]) - sigma[i] * penalty
            for i in range(n)
        ]
        f_bar = sum(p[i] * benefits[i] for i in range(n)) / P
        final_gap = _compute_nash_gap(p, slack, benefits, f_bar)
        gap_history.append(final_gap)

        p_tilde = [
            p[i] + cfg.REPLICATOR_STEP_SIZE * p[i] * (benefits[i] - f_bar)
            for i in range(n)
        ]
        p_box = [clip(p_tilde[i], lows[i], highs[i]) for i in range(n)]
        s_box = sum(p_box)

        if s_box <= P:
            alpha = 1.0
        else:
            denominator = s_box - sum(lows)
            alpha = (P - sum(lows)) / denominator if denominator > 0 else 0.0
            alpha_broadcasts += 1
        p = [lows[i] + alpha * (p_box[i] - lows[i]) for i in range(n)]
        slack = max(0.0, P - sum(p))
        iterations_run = rnd + 1

    # Final post-update Nash gap
    b_pred = truck_inventory - sum(sigma[i] * p[i] for i in range(n))
    penalty = truck_penalty(b_pred)
    benefits = [
        2.0 * weights[i] * (requests[i] - p[i]) - sigma[i] * penalty
        for i in range(n)
    ]
    f_bar = sum(p[i] * benefits[i] for i in range(n)) / P
    final_gap = _compute_nash_gap(p, slack, benefits, f_bar)

    p_int = integerize_allocation(
        p, lows, highs, sigma, truck_inventory, station_visit_limits
    )
    if p_int is None:
        admissible_ok = False
        p_int = [0] * n
    else:
        admissible_ok = is_admissible(
            p_int,
            lows,
            highs,
            sigma,
            truck_inventory,
            inventory,
            demand,
            require_comfort=not relaxed,
            station_visit_limits=station_visit_limits,
        )

    # Uplink: 2 scalars/station (p_i, f_i); Downlink: 2 broadcast scalars (f_bar, b_pred) + alpha if active
    visit_limits = (
        cfg.PER_STATION_VISIT_LIMIT
        if station_visit_limits is None
        else station_visit_limits
    )
    active_stations = sum(limit > 0 for limit in visit_limits)
    scalars_exchanged = (2 * active_stations + 2) * iterations_run + alpha_broadcasts
    elapsed = time.perf_counter() - t_start

    return (
        p_int,
        sigma,
        requests,
        [float(v) for v in p],
        final_gap,
        gap_history,
        iterations_run,
        scalars_exchanged,
        elapsed,
        admissible_ok,
    )


def centralized_allocate(
    inventory: List[int],
    demand: List[int],
    reference: List[int],
    truck_inventory: int,
    station_visit_limits: List[int] | None = None,
) -> Tuple[List[int], List[int], List[int], List[float]]:
    """Baseline 3 (Equations 32-35): global optimal allocation with full info.

    Minimizes sum_i w_i (p_i - r_i)^2 subject to:
    - l_i <= p_i <= h_i
    - sum_i p_i <= P
    - 0 <= b(k) - sum_i sigma_i p_i <= M
    """
    n = cfg.N_STATIONS
    sigma, requests, lows, highs, _ = compute_feasible_bounds(
        inventory, demand, reference, truck_inventory, station_visit_limits
    )

    if sum(lows) > cfg.HOURLY_HANDLING_CAPACITY or any(
        lows[i] > highs[i] for i in range(n)
    ):
        return [0] * n, sigma, requests, [0.0] * n

    weights = cfg.ALLOCATION_WEIGHT
    search_space = math.prod((highs[i] - lows[i] + 1) for i in range(n))

    if search_space <= 50_000:
        best_p: List[int] | None = None
        best_key: Tuple[float, int] | None = None
        for candidate in itertools.product(
            *(range(lows[i], highs[i] + 1) for i in range(n))
        ):
            p_cand = list(candidate)
            if not truck_feasible(
                p_cand, sigma, truck_inventory, station_visit_limits
            ):
                continue
            cost = sum(
                weights[i] * (p_cand[i] - requests[i]) ** 2 for i in range(n)
            )
            key = (cost, sum(p_cand))
            if best_key is None or key < best_key:
                best_key = key
                best_p = p_cand

        if best_p is None:
            return [0] * n, sigma, requests, [0.0] * n
        return best_p, sigma, requests, [float(v) for v in best_p]

    x0 = [clip(float(requests[i]), lows[i], highs[i]) for i in range(n)]

    def coordinate_descent() -> List[int]:
        """Find a feasible integer allocation when the optional solver is absent."""
        initial = integerize_allocation(
            x0, lows, highs, sigma, truck_inventory, station_visit_limits
        )
        if initial is None:
            initial = integerize_allocation(
                [float(value) for value in lows],
                lows,
                highs,
                sigma,
                truck_inventory,
                station_visit_limits,
            )
        if initial is None:
            return [0] * n

        allocation = initial

        def objective(candidate: List[int]) -> float:
            return sum(
                weights[i] * (candidate[i] - requests[i]) ** 2
                for i in range(n)
            )

        current_cost = objective(allocation)
        while True:
            best = allocation
            best_cost = current_cost
            for i in range(n):
                for change in (-1, 1):
                    candidate = allocation[:]
                    candidate[i] += change
                    if not lows[i] <= candidate[i] <= highs[i]:
                        continue
                    if not truck_feasible(
                        candidate, sigma, truck_inventory, station_visit_limits
                    ):
                        continue
                    candidate_cost = objective(candidate)
                    if candidate_cost < best_cost - 1e-12:
                        best = candidate
                        best_cost = candidate_cost
            if best is allocation:
                return allocation
            allocation = best
            current_cost = best_cost

    try:
        from scipy.optimize import minimize
    except ImportError:
        p_int = coordinate_descent()
        return p_int, sigma, requests, [float(value) for value in p_int]

    constraints = [
        {"type": "ineq", "fun": lambda p: cfg.HOURLY_HANDLING_CAPACITY - sum(p)},
        {
            "type": "ineq",
            "fun": lambda p: truck_inventory - sum(sigma[i] * p[i] for i in range(n)),
        },
        {
            "type": "ineq",
            "fun": lambda p: (
                cfg.TRUCK_CAPACITY
                - truck_inventory
                + sum(sigma[i] * p[i] for i in range(n))
            ),
        },
    ]
    res = minimize(
        fun=lambda p: sum(weights[i] * (p[i] - requests[i]) ** 2 for i in range(n)),
        x0=x0,
        jac=lambda p: [2.0 * weights[i] * (p[i] - requests[i]) for i in range(n)],
        method="SLSQP",
        bounds=list(zip(lows, highs)),
        constraints=constraints,
        options={"ftol": 1e-10, "maxiter": 300, "disp": False},
    )
    p_cont = [float(v) for v in res.x] if res.success else x0
    p_int = (
        integerize_allocation(
            p_cont, lows, highs, sigma, truck_inventory, station_visit_limits
        )
        if res.success
        else None
    )
    if p_int is None:
        p_int = coordinate_descent()
        p_cont = [float(value) for value in p_int]
    return p_int, sigma, requests, p_cont


def hour_records(
    rule: str,
    hour: int,
    inventory: List[int],
    truck_inventory: int,
    reference: List[int],
    scheduled_demand: List[int],
    served_demand: List[int],
    unmet_demand: List[int],
    p: List[int],
    action: List[int],
    requests: List[int],
    next_inventory: List[int],
    next_truck: int,
    failure_inventory: List[int | None] | None = None,
    nash_gap: float = 0.0,
    nash_gap_history: List[float] | None = None,
    iterations: int = 0,
    scalars_exchanged: int = 0,
    negotiation_seconds: float = 0.0,
    admissible: bool = True,
    fallback_used: bool = False,
    original_scheduled_demand: List[int] | None = None,
    station_available: List[bool] | None = None,
) -> List[dict]:
    station_costs = [
        cfg.ALLOCATION_WEIGHT[i] * (p[i] - requests[i]) ** 2
        for i in range(cfg.N_STATIONS)
    ]
    total_cost = sum(station_costs)
    return [
        {
            "rule": rule,
            "hour": hour,
            "station": f"Station_{i+1}",
            "station_type": (
                "uphill"
                if i in cfg.UPHILL_STATIONS
                else "middle"
                if i in cfg.MIDDLE_STATIONS
                else "downhill"
            ),
            "reference": reference[i],
            "scheduled_demand": scheduled_demand[i],
            "original_scheduled_demand": (
                original_scheduled_demand[i]
                if original_scheduled_demand is not None
                else scheduled_demand[i]
            ),
            "demand": served_demand[i],
            "unmet_demand": unmet_demand[i],
            "inventory_start": inventory[i],
            "inventory_end": next_inventory[i],
            "failure_inventory": (
                failure_inventory[i] if failure_inventory is not None else None
            ),
            "truck_action": action[i],
            "truck_inventory_start": truck_inventory,
            "truck_inventory_end": next_truck,
            "request": requests[i],
            "J_mismatch_station": station_costs[i],
            "J_mismatch_total_hour": total_cost,
            "nash_gap": nash_gap,
            "nash_gap_history": nash_gap_history if nash_gap_history is not None else [],
            "iterations": iterations,
            "scalars_exchanged": scalars_exchanged,
            "negotiation_seconds": negotiation_seconds,
            "admissible": admissible,
            "fallback_used": fallback_used,
            "station_available": (
                station_available[i] if station_available is not None else True
            ),
        }
        for i in range(cfg.N_STATIONS)
    ]


def simulate_rule(
    rule: str,
    outage_start_hour: int | None = None,
    unavailable_stations: List[int] | None = None,
) -> List[dict]:
    """Run one policy; no-allocation ends at its first infeasible hour.
    The simulation happens in these steps:
    1. Initialize station and truck inventories from config.
    2. For each hour in the horizon:
        a. Compute scheduled demand and reference inventory.
        b. Cap demand to feasible trips based on current inventory.
        c. Depending on the rule:
            - no_allocation: compute next inventory without rebalancing.
            - proportional: compute allocation using proportional_allocate().
            - replicator: compute allocation using replicator_allocate(). If it is infeasible, fallback to proportional allocation.
            - centralized: compute allocation using centralized_allocate().
        d. Update inventories and record the results.
    3. Return a list of dictionaries containing the simulation results for each station and hour.
    4. If the rule is "no_allocation" and an infeasible inventory is reached, the simulation stops and returns the results up to that hour.
    5. If any inventory or truck inventory goes out of bounds, raise a ValueError.
    6. Append the results of each hour to the rows list, which is returned at the end of the simulation.
    7. The returned list of dictionaries can be used for further analysis or visualization of the simulation results.
    """
    if rule not in ("no_allocation", "proportional", "replicator", "centralized"):
        raise ValueError(f"Unknown rule: {rule}")
    if outage_start_hour is not None and not 0 <= outage_start_hour < cfg.HORIZON_HOURS:
        raise ValueError("Outage start hour must be within the simulation horizon.")
    if outage_start_hour is not None and unavailable_stations is None:
        raise ValueError("Unavailable stations are required when an outage is configured.")
    unavailable = set(unavailable_stations or [])
    if any(i < 0 or i >= cfg.N_STATIONS for i in unavailable):
        raise ValueError("Unavailable station indexes must be within the network.")

    inventory = [int(v) for v in cfg.INITIAL_INVENTORY]
    truck_inventory = int(cfg.INITIAL_TRUCK_INVENTORY)
    total_fleet = sum(inventory) + truck_inventory
    if any(
        not 0 <= inventory[i] <= cfg.STATION_CAPACITY[i]
        for i in range(cfg.N_STATIONS)
    ):
        raise ValueError("Initial station inventory must be within station capacity.")
    if not 0 <= truck_inventory <= cfg.TRUCK_CAPACITY:
        raise ValueError("Initial truck inventory must be within truck capacity.")
    rows = []

    for hour in range(cfg.HORIZON_HOURS):
        original_scheduled_demand = demand_at_hour(hour)
        outage_active = outage_start_hour is not None and hour >= outage_start_hour
        scheduled_demand = (
            redistribute_outage_demand(
                original_scheduled_demand, sorted(unavailable)
            )
            if outage_active
            else original_scheduled_demand[:]
        )
        station_visit_limits = list(cfg.PER_STATION_VISIT_LIMIT)
        if outage_active:
            for i in unavailable:
                station_visit_limits[i] = 0
        station_available = [limit > 0 for limit in station_visit_limits]
        reference = reference_at_hour((hour + 1) % cfg.HORIZON_HOURS)
        demand, unmet_demand = cap_demand_to_feasible_trips(
            inventory, scheduled_demand
        )
        assert sum(demand) == 0, f"Served demand must balance at hour {hour}."

        failure_inventory = None
        if rule == "no_allocation":
            no_allocation_end = [
                inventory[i] - scheduled_demand[i]
                for i in range(cfg.N_STATIONS)
            ]
            if any(
                not 0 <= no_allocation_end[i] <= cfg.STATION_CAPACITY[i]
                for i in range(cfg.N_STATIONS)
            ):
                failure_inventory = [
                    no_allocation_end[i]
                    if not 0 <= no_allocation_end[i] <= cfg.STATION_CAPACITY[i]
                    else None
                    for i in range(cfg.N_STATIONS)
                ]
                no_allocation_actual_end = [
                    inventory[i] - demand[i] for i in range(cfg.N_STATIONS)
                ]
                no_allocation_requests = [
                    (
                        round_int(
                            abs(reference[i] - (inventory[i] - scheduled_demand[i]))
                            / cfg.REQUEST_TIME_CONSTANT
                        )
                        if station_available[i]
                        else 0
                    )
                    for i in range(cfg.N_STATIONS)
                ]
                rows.extend(
                    hour_records(
                        "no_allocation",
                        hour,
                        inventory,
                        truck_inventory,
                        reference,
                        scheduled_demand,
                        demand,
                        unmet_demand,
                        [0] * cfg.N_STATIONS,
                        [0] * cfg.N_STATIONS,
                        no_allocation_requests,
                        no_allocation_actual_end,
                        truck_inventory,
                        failure_inventory=failure_inventory,
                        admissible=False,
                        original_scheduled_demand=original_scheduled_demand,
                        station_available=station_available,
                    )
                )
                break

        nash_gap = 0.0
        nash_gap_history: List[float] = []
        iterations = 0
        scalars_exchanged = 0
        negotiation_seconds = 0.0
        admissible_ok = True
        fallback_used = False

        if rule == "replicator":
            (
                p,
                sigma,
                requests,
                _,
                nash_gap,
                nash_gap_history,
                iterations,
                scalars_exchanged,
                negotiation_seconds,
                admissible_ok,
            ) = replicator_allocate(
                inventory, demand, reference, truck_inventory,
                station_visit_limits,
            )

            # Section 3.6: if replicator fails is_admissible, invoke proportional fallback
            if not admissible_ok:
                fallback_used = True
                p_fb, sigma_fb, requests_fb, _, fb_ok = proportional_allocate(
                    inventory, demand, reference, truck_inventory,
                    station_visit_limits,
                )
                if fb_ok:
                    p, sigma, requests = p_fb, sigma_fb, requests_fb
                else:
                    # No feasible allocation exists: issue zero movement
                    p = [0] * cfg.N_STATIONS

        elif rule == "proportional":
            p, sigma, requests, _, admissible_ok = proportional_allocate(
                inventory, demand, reference, truck_inventory,
                station_visit_limits,
            )
            if not admissible_ok:
                p = [0] * cfg.N_STATIONS

        elif rule == "centralized":
            p, sigma, requests, _ = centralized_allocate(
                inventory, demand, reference, truck_inventory,
                station_visit_limits,
            )

        else:
            # Equation (31): disabled truck, p_i = u_i = 0.
            p = [0] * cfg.N_STATIONS
            sigma = [0] * cfg.N_STATIONS
            requests = [
                (
                    round_int(
                        abs(reference[i] - (inventory[i] - scheduled_demand[i]))
                        / cfg.REQUEST_TIME_CONSTANT
                    )
                    if station_available[i]
                    else 0
                )
                for i in range(cfg.N_STATIONS)
            ]

        # Equation (2): signed truck action u_i = sigma_i * p_i.
        action = [sigma[i] * p[i] for i in range(cfg.N_STATIONS)]

        # Equation (4): x_i(k+1) = x_i(k) + u_i(k) - D_i(k).
        next_inventory = [
            inventory[i] + action[i] - demand[i]
            for i in range(cfg.N_STATIONS)
        ]

        # Equation (6): b(k+1) = b(k) - sum_i u_i(k).
        next_truck = truck_inventory - sum(action)
        if any(
            not 0 <= next_inventory[i] <= cfg.STATION_CAPACITY[i]
            for i in range(cfg.N_STATIONS)
        ):
            raise ValueError(
                f"{rule} violates station inventory bounds at hour {hour}: "
                f"{next_inventory}"
            )
        if not 0 <= next_truck <= cfg.TRUCK_CAPACITY:
            raise ValueError(
                f"{rule} violates truck inventory bounds at hour {hour}: "
                f"{next_truck}"
            )
        if sum(next_inventory) + next_truck != total_fleet:
            raise AssertionError(
                f"Fleet conservation failed at hour {hour} for {rule}."
            )

        rows.extend(
            hour_records(
                rule,
                hour,
                inventory,
                truck_inventory,
                reference,
                scheduled_demand,
                demand,
                unmet_demand,
                p,
                action,
                requests,
                next_inventory,
                next_truck,
                nash_gap=nash_gap,
                nash_gap_history=nash_gap_history,
                iterations=iterations,
                scalars_exchanged=scalars_exchanged,
                negotiation_seconds=negotiation_seconds,
                admissible=admissible_ok,
                fallback_used=fallback_used,
                original_scheduled_demand=original_scheduled_demand,
                station_available=station_available,
            )
        )

        inventory = next_inventory
        truck_inventory = next_truck

    return rows


def compute_performance_metrics(
    all_rows: List[dict],
) -> Dict[str, Dict[str, float | int | str]]:
    """Compute all Section 6 performance metrics (Equations 39-44) for each rule."""
    rules_present = []
    for r in ("no_allocation", "proportional", "replicator", "centralized"):
        if any(row["rule"] == r for row in all_rows):
            rules_present.append(r)

    metrics: Dict[str, Dict[str, float | int | str]] = {}
    for rule in rules_present:
        rows = [r for r in all_rows if r["rule"] == rule]
        hourly_costs = {r["hour"]: float(r["J_mismatch_total_hour"]) for r in rows}
        n_intervals = len(hourly_costs)

        # Eq. (39): J_daily
        j_daily = sum(hourly_costs.values())

        # Eqs. (41)-(43): Bicing service metrics over evaluated station-hours
        h_empty = 0
        h_full = 0
        h_comfort = 0
        total_moved = 0.0

        for r in rows:
            st_idx = int(r["station"].split("_")[1]) - 1
            cap = int(cfg.STATION_CAPACITY[st_idx])
            xmin = round_int(cfg.COMFORT_MIN_FRACTION * cap)
            xmax = round_int(cfg.COMFORT_MAX_FRACTION * cap)
            x_end = int(r["inventory_end"])

            if x_end == 0:
                h_empty += 1
            if x_end == cap:
                h_full += 1
            if x_end < xmin or x_end > xmax:
                h_comfort += 1
            total_moved += abs(int(r["truck_action"]))

        # Eq. (44): Truck utilization U_truck
        u_truck = total_moved / (cfg.HORIZON_HOURS * cfg.HOURLY_HANDLING_CAPACITY)

        # Section 6.3: Algorithm, communication & fallback metrics
        by_hour_meta = {}
        for r in rows:
            h_idx = int(r["hour"])
            if h_idx not in by_hour_meta:
                by_hour_meta[h_idx] = r

        mean_nash_gap = (
            sum(float(m["nash_gap"]) for m in by_hour_meta.values()) / n_intervals
            if n_intervals > 0
            else 0.0
        )
        mean_iters = (
            sum(int(m["iterations"]) for m in by_hour_meta.values()) / n_intervals
            if n_intervals > 0
            else 0.0
        )
        scalars_per_hr = (
            sum(int(m["scalars_exchanged"]) for m in by_hour_meta.values()) / n_intervals
            if n_intervals > 0
            else 0.0
        )
        total_time_ms = 1000.0 * sum(
            float(m["negotiation_seconds"]) for m in by_hour_meta.values()
        )
        n_admissible = sum(1 for m in by_hour_meta.values() if m["admissible"])
        n_fallback = sum(1 for m in by_hour_meta.values() if m["fallback_used"])
        pass_rate_pct = 100.0 * n_admissible / n_intervals if n_intervals > 0 else 0.0
        fallback_rate_pct = 100.0 * n_fallback / n_intervals if n_intervals > 0 else 0.0

        metrics[rule] = {
            "hours_evaluated": n_intervals,
            "J_daily": j_daily,
            "H_empty": h_empty,
            "H_full": h_full,
            "H_comfort": h_comfort,
            "U_truck": u_truck,
            "mean_nash_gap": mean_nash_gap,
            "mean_iterations": mean_iters,
            "scalars_per_hr": scalars_per_hr,
            "negotiation_time_ms": total_time_ms,
            "admissibility_pass_pct": pass_rate_pct,
            "fallback_count": n_fallback,
            "fallback_rate_pct": fallback_rate_pct,
        }

    # Eq. (40): Optimality Gap (%) relative to Centralized
    if "centralized" in metrics:
        j_cent = float(metrics["centralized"]["J_daily"])
        for rule, m in metrics.items():
            j_val = float(m["J_daily"])
            if j_cent > 0.0:
                m["optimality_gap_pct"] = f"{100.0 * (j_val - j_cent) / j_cent:.2f}%"
            else:
                m["optimality_gap_pct"] = f"N/A (diff={j_val - j_cent:+.2f})"

    return metrics


def write_csv(rows: List[dict], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / cfg.CSV_FILENAME
    if not rows:
        return
    fieldnames = [k for k in rows[0].keys() if k != "nash_gap_history"]
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def adjust_color_intensity(
    color: str, intensity: float
) -> Tuple[float, float, float]:
    """Keep the same hue/station color; intensity < 1 is lighter, > 1 is darker."""
    r, g, b = mcolors.to_rgb(color)
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    if intensity < 1.0:
        l = 1.0 - intensity * (1.0 - l)
    else:
        l = l * max(0.0, 2.0 - intensity)
    return colorsys.hls_to_rgb(h, l, s)


# ---------------------------------------------------------------------------
# Standard nominal plots (used when running simulation.py directly)
# ---------------------------------------------------------------------------

def plot_inventories(all_rows: List[dict], output_dir: Path) -> None:
    """Plot group trajectories and representative station inventories."""
    output_dir.mkdir(parents=True, exist_ok=True)
    fig, axes = plt.subplots(3, 1, figsize=(12.5, 12), sharex=True)
    groups = (
        ("uphill", "Uphill stations", cfg.UPHILL_STATIONS),
        ("middle", "Middle-hill stations", cfg.MIDDLE_STATIONS),
        ("downhill", "Downhill stations", cfg.DOWNHILL_STATIONS),
    )
    rule_styles = (
        ("no_allocation", "No allocation", "C3", "-", "o"),
        ("proportional", "Proportional", "C1", "--", "^"),
        ("replicator", "Replicator", "C0", "-.", "d"),
        ("centralized", "Centralized", "C2", ":", "s"),
    )
    legend_handles = []
    legend_labels = []

    for ax, (group, title, station_indexes) in zip(axes, groups):
        hours = list(range(cfg.HORIZON_HOURS))
        references = [
            [
                reference_at_hour((hour + 1) % cfg.HORIZON_HOURS)[i]
                for i in station_indexes
            ]
            for hour in hours
        ]
        reference_mean = [
            sum(values) / len(values) for values in references
        ]
        (reference_handle,) = ax.plot(
            hours,
            reference_mean,
            color="black",
            linestyle="--",
            linewidth=1.8,
            label="Reference (group mean)",
        )
        if ax is axes[0]:
            legend_handles.append(reference_handle)
            legend_labels.append("Reference (group mean)")

        representative = max(
            station_indexes, key=lambda i: cfg.STATION_CAPACITY[i]
        )
        representative_name = f"Station_{representative + 1}"
        for rule, label, color, linestyle, marker in rule_styles:
            by_hour: Dict[int, List[float]] = {}
            representative_rows = []
            for row in all_rows:
                if row["rule"] != rule:
                    continue
                station_index = int(row["station"].split("_")[1]) - 1
                if station_index in station_indexes:
                    by_hour.setdefault(int(row["hour"]), []).append(
                        float(row["inventory_end"])
                    )
                if row["station"] == representative_name:
                    representative_rows.append(row)

            ordered_hours = sorted(by_hour)
            if ordered_hours:
                means = [
                    sum(by_hour[hour]) / len(by_hour[hour])
                    for hour in ordered_hours
                ]
                lows = [min(by_hour[hour]) for hour in ordered_hours]
                highs = [max(by_hour[hour]) for hour in ordered_hours]
                (mean_handle,) = ax.plot(
                    ordered_hours,
                    means,
                    color=color,
                    linestyle=linestyle,
                    marker=marker,
                    markersize=3,
                    linewidth=1.9,
                    label=f"{label} (group mean)",
                )
                ax.fill_between(
                    ordered_hours, lows, highs, color=color, alpha=0.10
                )
                representative_rows.sort(key=lambda row: row["hour"])
                (station_handle,) = ax.plot(
                    [row["hour"] for row in representative_rows],
                    [row["inventory_end"] for row in representative_rows],
                    color=color,
                    linestyle=":",
                    linewidth=1.0,
                    alpha=0.75,
                    label=f"{label} ({representative_name})",
                )
                if ax is axes[0]:
                    legend_handles.extend((mean_handle, station_handle))
                    legend_labels.extend(
                        (
                            f"{label} (group mean)",
                            f"{label} ({representative_name})",
                        )
                    )

        ax.set_title(f"{title} ({len(station_indexes)})")
        ax.set_ylabel("Bikes")
        ax.yaxis.set_major_locator(MaxNLocator(integer=True))
        ax.grid(True, alpha=0.3)
    axes[-1].set_xlabel("Hour of day [h]")
    axes[-1].set_xticks(range(cfg.HORIZON_HOURS))
    fig.legend(
        legend_handles,
        legend_labels,
        loc="lower center",
        ncol=3,
        fontsize=8.5,
        frameon=True,
    )
    fig.suptitle(
        "20-station inventory: policy group means, min-max bands, and representative stations"
    )
    fig.tight_layout(rect=(0, 0.11, 1, 0.96))
    fig.savefig(output_dir / cfg.PLOT_FILENAME, dpi=160)
    plt.close(fig)


def plot_costs(all_rows: List[dict], output_dir: Path) -> None:
    """Plot hourly and cumulative mismatch cost J across all four methods."""
    output_dir.mkdir(parents=True, exist_ok=True)
    cost_plot_name = getattr(cfg, "COST_PLOT_FILENAME", "cost_comparison.png")

    fig, axes = plt.subplots(2, 1, figsize=(11, 7.5), sharex=True)
    styles = (
        ("no_allocation", "No allocation (stops at failure)", "C3", "-", "o"),
        ("proportional", "Proportional (heuristic)", "C1", "--", "^"),
        ("replicator", "Replicator (distributed)", "C0", "-.", "d"),
        ("centralized", "Centralized optimum (benchmark)", "C2", ":", "s"),
    )

    for rule, label, color, linestyle, marker in styles:
        rows = [r for r in all_rows if r["rule"] == rule]
        if not rows:
            continue
        by_hour = {r["hour"]: r["J_mismatch_total_hour"] for r in rows}
        hours = sorted(by_hour.keys())
        hourly = [by_hour[h] for h in hours]
        cumulative = list(itertools.accumulate(hourly))

        axes[0].plot(
            hours,
            hourly,
            color=color,
            linestyle=linestyle,
            marker=marker,
            markersize=4,
            linewidth=1.8,
            label=label,
        )
        axes[1].plot(
            hours,
            cumulative,
            color=color,
            linestyle=linestyle,
            marker=marker,
            markersize=4,
            linewidth=1.8,
            label=f"{label} (Total = {cumulative[-1]:.1f})",
        )

    axes[0].set_title("Hourly request mismatch cost J(p(k))")
    axes[0].set_ylabel("Hourly cost J [bikes²]")
    axes[0].grid(True, alpha=0.3)
    axes[0].legend(fontsize=9)

    axes[1].set_title("Cumulative mismatch cost over 24 hours")
    axes[1].set_ylabel("Cumulative cost [bikes²]")
    axes[1].set_xlabel("Hour")
    axes[1].set_xticks(range(cfg.HORIZON_HOURS))
    axes[1].grid(True, alpha=0.3)
    axes[1].legend(fontsize=9)

    fig.suptitle(
        "Mismatch cost comparison: No allocation vs Proportional vs Replicator vs Centralized"
    )
    fig.tight_layout()
    fig.savefig(output_dir / cost_plot_name, dpi=160)
    plt.close(fig)


def plot_controller_costs(all_rows: List[dict], output_dir: Path) -> None:
    """Zoomed-in cost comparison across active controllers (Proportional, Replicator, Centralized)."""
    output_dir.mkdir(parents=True, exist_ok=True)
    zoom_plot_name = getattr(
        cfg, "CONTROLLER_COST_PLOT_FILENAME", "cost_replicator_vs_centralized.png"
    )

    fig, axes = plt.subplots(2, 1, figsize=(11, 7.5), sharex=True)
    styles = (
        ("proportional", "Proportional (heuristic)", "C1", "--", "^"),
        ("replicator", "Replicator (distributed)", "C0", "-.", "d"),
        ("centralized", "Centralized optimum (benchmark)", "C2", ":", "s"),
    )

    for rule, label, color, linestyle, marker in styles:
        rows = [r for r in all_rows if r["rule"] == rule]
        if not rows:
            continue
        by_hour = {r["hour"]: r["J_mismatch_total_hour"] for r in rows}
        hours = sorted(by_hour.keys())
        hourly = [by_hour[h] for h in hours]
        cumulative = list(itertools.accumulate(hourly))

        axes[0].plot(
            hours,
            hourly,
            color=color,
            linestyle=linestyle,
            marker=marker,
            markersize=5,
            linewidth=2.0,
            label=label,
        )
        axes[1].plot(
            hours,
            cumulative,
            color=color,
            linestyle=linestyle,
            marker=marker,
            markersize=5,
            linewidth=2.0,
            label=f"{label} (Total = {cumulative[-1]:.1f})",
        )

    axes[0].set_title("Hourly request mismatch cost J(p(k)) — Active controllers")
    axes[0].set_ylabel("Hourly cost J [bikes²]")
    axes[0].yaxis.set_major_locator(MaxNLocator(integer=True))
    axes[0].grid(True, alpha=0.3)
    axes[0].legend(fontsize=9)

    axes[1].set_title("Cumulative mismatch cost over 24 hours — Active controllers")
    axes[1].set_ylabel("Cumulative cost [bikes²]")
    axes[1].set_xlabel("Hour")
    axes[1].set_xticks(range(cfg.HORIZON_HOURS))
    axes[1].yaxis.set_major_locator(MaxNLocator(integer=True))
    axes[1].grid(True, alpha=0.3)
    axes[1].legend(fontsize=9)

    fig.suptitle(
        "Active controller cost comparison: Proportional vs Replicator vs Centralized"
    )
    fig.tight_layout()
    fig.savefig(output_dir / zoom_plot_name, dpi=160)
    plt.close(fig)


def write_metrics_csv(
    metrics: Dict[str, Dict[str, float | int | str]],
    output_dir: Path,
    filename: str | None = None,
) -> Path:
    """Save the Section 6 summary metrics table as a CSV file."""
    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = output_dir / (filename or cfg.METRICS_CSV_FILENAME)
    if not metrics:
        return out_path

    columns = [
        "method",
        "hours_evaluated",
        "J_daily",
        "optimality_gap_pct",
        "H_empty",
        "H_full",
        "H_comfort",
        "U_truck",
        "mean_nash_gap",
        "mean_iterations",
        "scalars_per_hr",
        "negotiation_time_ms",
        "admissibility_pass_pct",
        "fallback_count",
        "fallback_rate_pct",
    ]
    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for rule, m in metrics.items():
            row = {"method": rule, **m}
            writer.writerow(row)
    return out_path


def plot_metrics_table(
    metrics: Dict[str, Dict[str, float | int | str]],
    output_dir: Path,
    filename: str = "performance_metrics_table.png",
) -> Path:
    """Render the Section 6 performance metrics table as a clean report-ready PNG."""
    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = output_dir / filename

    col_labels = [
        "Method",
        "Hrs",
        "J_daily",
        "Gap",
        "H_emp",
        "H_full",
        "H_comf",
        "U_truck",
        "NashGap",
        "Scalars/h",
        "Pass%",
        "Fallback%",
    ]
    display_names = {
        "no_allocation": "No allocation",
        "proportional": "Proportional",
        "replicator": "Replicator",
        "centralized": "Centralized",
    }

    cell_text = []
    for rule, m in metrics.items():
        cell_text.append([
            display_names.get(rule, rule),
            f"{int(m['hours_evaluated'])}",
            f"{float(m['J_daily']):.2f}",
            str(m.get("optimality_gap_pct", "0.00%")),
            f"{int(m['H_empty'])}",
            f"{int(m['H_full'])}",
            f"{int(m['H_comfort'])}",
            f"{float(m['U_truck']):.3f}",
            f"{float(m['mean_nash_gap']):.4f}",
            f"{float(m['scalars_per_hr']):.1f}",
            f"{float(m['admissibility_pass_pct']):.1f}%",
            f"{float(m['fallback_rate_pct']):.1f}%",
        ])

    fig, ax = plt.subplots(figsize=(12.5, 1.3 + 0.45 * len(cell_text)))
    ax.axis("off")

    table = ax.table(
        cellText=cell_text,
        colLabels=col_labels,
        cellLoc="center",
        loc="center",
    )
    table.auto_set_font_size(False)
    table.set_fontsize(9.5)
    table.scale(1.0, 1.55)

    # Style header and alternating rows
    for (row_idx, col_idx), cell in table.get_celld().items():
        cell.set_edgecolor("#cccccc")
        if row_idx == 0:
            cell.set_facecolor("#2b5c8f")
            cell.get_text().set_color("white")
            cell.get_text().set_weight("bold")
        else:
            if col_idx == 0:
                cell.get_text().set_weight("bold")
            cell.set_facecolor("#f7f9fc" if row_idx % 2 == 1 else "white")

    ax.set_title(
        "Section 6 Quantitative Performance & Implementation Metrics",
        fontsize=11.5,
        fontweight="bold",
        pad=10,
    )
    fig.tight_layout()
    fig.savefig(out_path, dpi=220, bbox_inches="tight")
    plt.close(fig)
    return out_path

# ---------------------------------------------------------------------------
# Parameter-sweep plots (triggered by sweep_h.py / sweep_L.py)
# ---------------------------------------------------------------------------

def plot_hourly_nash_gap(
    rows: List[dict],
    output_dir: Path,
    filename: str = "hourly_nash_gap.png",
    title_suffix: str = "",
) -> Path:
    """Plot final end-of-hour Nash gap across the 24-hour horizon."""
    by_hour = {}
    for r in rows:
        h_idx = int(r["hour"])
        if h_idx not in by_hour:
            by_hour[h_idx] = float(r["nash_gap"])

    hours = sorted(by_hour.keys())
    gaps = [by_hour[h] for h in hours]

    fig, ax = plt.subplots(figsize=(8, 3.6), constrained_layout=True)
    ax.plot(hours, gaps, marker="o", linewidth=1.8, color="#168a83", label="Final Nash gap")
    ax.axhline(
        cfg.REPLICATOR_TOLERANCE,
        color="#d97732",
        linestyle="--",
        linewidth=1.2,
        label="Stopping tolerance",
    )
    ax.set_xlabel("Hour of day [h]")
    ax.set_ylabel("Final Nash gap [bikes]")
    ax.set_title(f"Hourly convergence residual (Nash gap){title_suffix}")
    ax.set_xticks(hours)
    ax.grid(alpha=0.25)
    ax.legend()

    out_path = Path(output_dir) / filename
    fig.savefig(out_path, dpi=220, bbox_inches="tight")
    plt.close(fig)
    return out_path


def plot_sweep_nash_gap(
    sweep_rows: Dict[float | int, List[dict]],
    param_label: str,
    fixed_context: str,
    output_dir: Path,
    filename: str,
    target_hour: int = 8,
) -> Path:
    """Plot (top) inner-round Nash gap decay at peak hour and (bottom) 24h mean/max gap across sweep values."""
    import numpy as np

    keys = sorted(sweep_rows.keys())
    fig, axes = plt.subplots(2, 1, figsize=(8.5, 6.8), constrained_layout=True)

    mean_gaps: List[float] = []
    max_gaps: List[float] = []

    for val in keys:
        rows = sweep_rows[val]
        by_hour = {}
        for r in rows:
            h_idx = int(r["hour"])
            if h_idx not in by_hour:
                by_hour[h_idx] = r

        final_gaps = [float(by_hour[h]["nash_gap"]) for h in sorted(by_hour)]
        mean_gaps.append(float(np.mean(final_gaps)))
        max_gaps.append(float(np.max(final_gaps)))

        if target_hour in by_hour and "nash_gap_history" in by_hour[target_hour]:
            hist = np.maximum(
                np.asarray(by_hour[target_hour]["nash_gap_history"], dtype=float),
                1e-12,
            )
            rounds = np.arange(1, len(hist) + 1)
            axes[0].plot(rounds, hist, linewidth=1.7, label=f"{param_label} = {val:g}")

    axes[0].set_yscale("log")
    axes[0].set_xlabel("Inner negotiation round t")
    axes[0].set_ylabel("Nash gap (log scale)")
    axes[0].set_title(
        f"Inner-loop convergence at rush hour k = {target_hour} ({fixed_context})"
    )
    axes[0].grid(True, which="both", alpha=0.25)
    axes[0].legend(ncol=2, fontsize=8.5)

    x_pos = np.arange(len(keys))
    axes[1].plot(
        x_pos, mean_gaps, marker="o", linewidth=1.8, color="#168a83", label="24h mean Nash gap"
    )
    axes[1].plot(
        x_pos, max_gaps, marker="s", linewidth=1.8, color="#d97732", label="24h peak Nash gap"
    )
    axes[1].set_xticks(x_pos, [f"{v:g}" for v in keys])
    axes[1].set_xlabel(f"Swept parameter ({param_label})")
    axes[1].set_ylabel("End-of-hour Nash gap")
    axes[1].set_title(f"24-hour residual summary across {param_label} ({fixed_context})")
    axes[1].grid(alpha=0.25)
    axes[1].legend()

    out_path = Path(output_dir) / filename
    fig.savefig(out_path, dpi=220, bbox_inches="tight")
    plt.close(fig)
    return out_path


def plot_sweep_inventories(
    sweep_rows: Dict[float | int, List[dict]],
    central_rows: List[dict],
    param_label: str,
    fixed_context: str,
    output_dir: Path,
    filename: str,
) -> Path:
    """Compare station inventories vs. reference and Centralized across swept values."""
    output_dir.mkdir(parents=True, exist_ok=True)
    n_stations = cfg.N_STATIONS
    n_cols = 2
    n_rows = math.ceil(n_stations / n_cols)
    fig, axes = plt.subplots(
        n_rows, n_cols, figsize=(13.5, 4.4 * n_rows), sharex=True, sharey=True
    )
    axes_flat = list(axes.flat) if hasattr(axes, "flat") else [axes]

    param_sorted = sorted(sweep_rows.keys())
    blues = plt.cm.Blues(
        [0.4 + 0.55 * (k / max(1, len(param_sorted) - 1)) for k in range(len(param_sorted))]
    )

    for station_index in range(n_stations):
        ax = axes_flat[station_index]
        station = f"Station_{station_index + 1}"
        capacity = cfg.STATION_CAPACITY[station_index]
        st_type = (
            "Uphill"
            if station_index in cfg.UPHILL_STATIONS
            else "Middle-hill"
            if station_index in cfg.MIDDLE_STATIONS
            else "Downhill"
        )

        ax.axhline(
            capacity,
            color="gray",
            linestyle="-",
            linewidth=4.0,
            alpha=0.25,
            label=f"Capacity ({capacity})",
        )

        references = [
            reference_at_hour((hour + 1) % cfg.HORIZON_HOURS)[station_index]
            for hour in range(cfg.HORIZON_HOURS)
        ]
        ax.plot(
            range(cfg.HORIZON_HOURS),
            references,
            color="black",
            linestyle="--",
            linewidth=1.4,
            label="Target reference",
        )

        c_selected = sorted(
            (r for r in central_rows if r["station"] == station),
            key=lambda r: r["hour"],
        )
        ax.plot(
            [r["hour"] for r in c_selected],
            [r["inventory_end"] for r in c_selected],
            color="C2",
            linestyle=":",
            marker="s",
            markersize=3,
            linewidth=1.9,
            label="Centralized",
        )

        for val, color in zip(param_sorted, blues):
            r_selected = sorted(
                (r for r in sweep_rows[val] if r["station"] == station),
                key=lambda r: r["hour"],
            )
            ax.plot(
                [r["hour"] for r in r_selected],
                [r["inventory_end"] for r in r_selected],
                color=color,
                linestyle="-.",
                linewidth=1.7,
                label=f"Replicator ({param_label}={val:g})",
            )

        ax.set_title(f"{station} ({st_type})")
        ax.set_ylabel("Bikes")
        ax.yaxis.set_major_locator(MaxNLocator(integer=True))
        ax.grid(True, alpha=0.3)

    for idx in range(n_stations, len(axes_flat)):
        axes_flat[idx].axis("off")

    for ax in axes_flat[-n_cols:]:
        ax.set_xlabel("Hour")
        ax.set_xticks(range(cfg.HORIZON_HOURS))

    axes_flat[0].legend(fontsize=8, loc="best", ncol=2)
    fig.suptitle(
        f"Station inventory tracking across {param_label} ({fixed_context}) vs Centralized"
    )
    fig.tight_layout()
    out_path = output_dir / filename
    fig.savefig(out_path, dpi=160)
    plt.close(fig)
    return out_path


def plot_sweep_costs(
    sweep_rows: Dict[float | int, List[dict]],
    central_rows: List[dict],
    param_label: str,
    fixed_context: str,
    output_dir: Path,
    filename: str,
) -> Path:
    """Plot hourly and cumulative mismatch cost for Centralized vs. Replicator sweep."""
    output_dir.mkdir(parents=True, exist_ok=True)
    fig, axes = plt.subplots(2, 1, figsize=(11, 7.5), sharex=True)

    param_sorted = sorted(sweep_rows.keys())
    blues = plt.cm.Blues(
        [0.4 + 0.55 * (k / max(1, len(param_sorted) - 1)) for k in range(len(param_sorted))]
    )

    c_by_hour = {r["hour"]: float(r["J_mismatch_total_hour"]) for r in central_rows}
    c_hours = sorted(c_by_hour.keys())
    c_hourly = [c_by_hour[h] for h in c_hours]
    c_cum = list(itertools.accumulate(c_hourly))

    for val, color in zip(param_sorted, blues):
        by_hour = {r["hour"]: float(r["J_mismatch_total_hour"]) for r in sweep_rows[val]}
        hours = sorted(by_hour.keys())
        hourly = [by_hour[h] for h in hours]
        cum = list(itertools.accumulate(hourly))

        axes[0].plot(
            hours,
            hourly,
            color=color,
            linestyle="-.",
            marker="d",
            markersize=4,
            linewidth=1.8,
            label=f"Replicator ({param_label}={val:g})",
        )
        axes[1].plot(
            hours,
            cum,
            color=color,
            linestyle="-.",
            marker="d",
            markersize=4,
            linewidth=1.8,
            label=f"Replicator {param_label}={val:g} (Total = {cum[-1]:.1f})",
        )

    axes[0].plot(
        c_hours,
        c_hourly,
        color="C2",
        linestyle="--",
        marker="s",
        markersize=5,
        linewidth=2.0,
        label="Centralized optimum (benchmark)",
    )
    axes[1].plot(
        c_hours,
        c_cum,
        color="C2",
        linestyle="--",
        marker="s",
        markersize=5,
        linewidth=2.0,
        label=f"Centralized optimum (Total = {c_cum[-1]:.1f})",
    )

    axes[0].set_title(
        f"Hourly request mismatch cost J(p(k)) across {param_label} ({fixed_context})"
    )
    axes[0].set_ylabel("Hourly cost J [bikes²]")
    axes[0].yaxis.set_major_locator(MaxNLocator(integer=True))
    axes[0].grid(True, alpha=0.3)
    axes[0].legend(ncol=2, fontsize=8.5, loc="upper right")

    axes[1].set_title(
        f"Cumulative mismatch cost over 24 hours across {param_label} ({fixed_context})"
    )
    axes[1].set_ylabel("Cumulative cost [bikes²]")
    axes[1].set_xlabel("Hour")
    axes[1].set_xticks(range(cfg.HORIZON_HOURS))
    axes[1].yaxis.set_major_locator(MaxNLocator(integer=True))
    axes[1].grid(True, alpha=0.3)
    axes[1].legend(fontsize=8.5, loc="upper left")

    fig.suptitle(f"Active controller cost comparison across {param_label} ({fixed_context})")
    fig.tight_layout()
    out_path = output_dir / filename
    fig.savefig(out_path, dpi=160)
    plt.close(fig)
    return out_path


def run_power_outage_stress_test() -> None:
    """Run the 07:00 six-station outage separately from the nominal simulation."""
    unavailable = cfg.STRESS_UNAVAILABLE_STATIONS
    outage_groups = (
        sum(i in cfg.UPHILL_STATIONS for i in unavailable),
        sum(i in cfg.MIDDLE_STATIONS for i in unavailable),
        sum(i in cfg.DOWNHILL_STATIONS for i in unavailable),
    )
    if outage_groups != (3, 1, 2):
        raise ValueError(
            "The power-outage stress test requires 3 uphill, 1 middle, "
            "and 2 downhill unavailable stations."
        )

    output_dir = Path(cfg.STRESS_OUTPUT_DIR)
    all_rows = [
        row
        for rule in ("no_allocation", "proportional", "replicator", "centralized")
        for row in simulate_rule(
            rule,
            outage_start_hour=cfg.STRESS_OUTAGE_HOUR,
            unavailable_stations=unavailable,
        )
    ]
    write_csv(all_rows, output_dir)
    plot_inventories(all_rows, output_dir)
    plot_costs(all_rows, output_dir)
    plot_controller_costs(all_rows, output_dir)

    metrics = compute_performance_metrics(all_rows)
    metrics_csv_path = write_metrics_csv(metrics, output_dir)
    metrics_img_path = plot_metrics_table(metrics, output_dir)
    print(f"Power-outage stress test: outage begins at {cfg.STRESS_OUTAGE_HOUR:02d}:00.")
    print(f"Unavailable stations: {[i + 1 for i in sorted(unavailable)]}")
    print(f"Saved stress-test results to: {output_dir}")
    print(f"Saved: {metrics_csv_path}")
    print(f"Saved: {metrics_img_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the 20-station Bicing simulation.")
    parser.add_argument(
        "--stress-test",
        action="store_true",
        help="run the separate 07:00 six-station power-outage stress test",
    )
    args = parser.parse_args()
    if args.stress_test:
        run_power_outage_stress_test()
        return

    output_dir = Path(cfg.OUTPUT_DIR)
    all_rows = (
        simulate_rule("no_allocation")
        + simulate_rule("proportional")
        + simulate_rule("replicator")
        + simulate_rule("centralized")
    )
    write_csv(all_rows, output_dir)
    plot_inventories(all_rows, output_dir)
    plot_costs(all_rows, output_dir)
    plot_controller_costs(all_rows, output_dir)

    metrics = compute_performance_metrics(all_rows)
    metrics_csv_path = write_metrics_csv(metrics, output_dir)
    metrics_img_path = plot_metrics_table(metrics, output_dir)
    header = (
        f"{'Method':<15} | {'Hrs':>3} | {'J_daily':>8} | {'Gap':>9} | "
        f"{'H_emp':>5} | {'H_full':>6} | {'H_comf':>6} | {'U_truck':>7} | "
        f"{'NashGap':>8} | {'Scalars/h':>9} | {'Pass%':>6} | {'Fallback%':>9}"
    )
    print("\n" + header)
    print("-" * len(header))
    for rule, m in metrics.items():
        print(
            f"{rule:<15} | {m['hours_evaluated']:>3d} | {m['J_daily']:>8.2f} | "
            f"{str(m.get('optimality_gap_pct', '0.00%')):>9} | "
            f"{m['H_empty']:>5d} | {m['H_full']:>6d} | {m['H_comfort']:>6d} | "
            f"{m['U_truck']:>7.3f} | {m['mean_nash_gap']:>8.4f} | "
            f"{m['scalars_per_hr']:>9.1f} | {m['admissibility_pass_pct']:>5.1f}% | "
            f"{m['fallback_rate_pct']:>8.1f}%"
        )
    print()

    failure_rows = [
        row
        for row in all_rows
        if row["rule"] == "no_allocation" and row["failure_inventory"] is not None
    ]
    if failure_rows:
        failure_hour = min(row["hour"] for row in failure_rows)
        print(f"No-allocation stopped at its first infeasible hour: {failure_hour}.")

    cost_plot_name = getattr(cfg, "COST_PLOT_FILENAME", "cost_comparison.png")
    zoom_plot_name = getattr(
        cfg, "CONTROLLER_COST_PLOT_FILENAME", "cost_replicator_vs_centralized.png"
    )
    print(f"Saved: {output_dir / cfg.CSV_FILENAME}")
    print(f"Saved: {output_dir / cfg.PLOT_FILENAME}")
    print(f"Saved: {output_dir / cost_plot_name}")
    print(f"Saved: {output_dir / zoom_plot_name}")
    print(f"Saved: {metrics_csv_path}")
    print(f"Saved: {metrics_img_path}")


if __name__ == "__main__":
    main()