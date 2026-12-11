"""Small, readable Bicing rebalancing simulation.

The physical model and replicator equations follow the supplied project PDF.
Physical bike counts (demand, inventory, reference, movement) are integers.
Replicator payoffs and intermediate iterates are numerical optimization variables.
"""
from __future__ import annotations

import csv
import math
from pathlib import Path
from typing import Dict, List, Tuple

import matplotlib.pyplot as plt
import config as cfg


def round_int(value: float) -> int:
    """Round nonnegative/positive physical quantities to nearest integer, half up."""
    return int(math.floor(value + 0.5)) if value >= 0 else int(math.ceil(value - 0.5))


def demand_at_hour(hour: int) -> List[int]:
    """Build a balanced demand vector: two uphill and two downhill stations."""
    up = int(cfg.UPHILL_DEMAND_PROFILE.get(hour, 0))
    down = int(cfg.DOWNHILL_DEMAND_PROFILE.get(hour, 0))
    demand = [up, up, down, down]
    assert sum(demand) == 0, f"Demand must balance at hour {hour}: {demand}"
    return demand


def reference_at_hour(hour: int) -> List[int]:
    """Return next-hour reference vector; constant by default, easily replaceable."""
    return [int(v) for v in cfg.REFERENCE_INVENTORY]


def clip(value: float, lower: float, upper: float) -> float:
    return min(upper, max(lower, value))


def local_allocation_bounds(
    inventory: List[int], demand: List[int], sigma: List[int]
) -> Tuple[List[int], List[int]]:
    """Equations (13)-(17): derive integer admissible bounds on unsigned p_i."""
    lows, highs = [], []
    for i in range(cfg.N_STATIONS):
        cap = int(cfg.STATION_CAPACITY[i])
        xmin = round_int(cfg.COMFORT_MIN_FRACTION * cap)
        xmax = round_int(cfg.COMFORT_MAX_FRACTION * cap)
        q = int(cfg.PER_STATION_VISIT_LIMIT[i])

        # Signed-control interval from comfort band and per-stop handling:
        # l_u=max(-q, xmin-x+D), h_u=min(q, xmax-x+D).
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
    p: List[int], sigma: List[int], truck_inventory: int
) -> bool:
    """Check equations (9), (10), and (18) for integer allocations."""
    if sum(p) > cfg.HOURLY_HANDLING_CAPACITY:
        return False
    if any(p[i] < 0 or p[i] > cfg.PER_STATION_VISIT_LIMIT[i]
           for i in range(cfg.N_STATIONS)):
        return False
    next_b = truck_inventory - sum(sigma[i] * p[i] for i in range(cfg.N_STATIONS))
    return 0 <= next_b <= cfg.TRUCK_CAPACITY


def integerize_allocation(
    p_float: List[float], lows: List[int], highs: List[int],
    sigma: List[int], truck_inventory: int
) -> List[int] | None:
    """Round projected continuous p to integers without breaking hard constraints.

    Start at the mandatory integer lower bounds, then add units in descending
    fractional/continuous preference order while all coupled truck constraints hold.
    This is a feasibility-preserving integer rounding step, not another controller.
    """
    if any(lows[i] > highs[i] for i in range(cfg.N_STATIONS)):
        return None
    p = lows[:]
    if not truck_feasible(p, sigma, truck_inventory):
        return None

    # Give priority to stations whose continuous solution is furthest above floor.
    candidates = []
    for i in range(cfg.N_STATIONS):
        target = clip(p_float[i], lows[i], highs[i])
        candidates.append((target - math.floor(target), target, i))
    candidates.sort(reverse=True)

    # Repeated passes allow several extra bikes per station, up to its upper bound.
    changed = True
    while changed:
        changed = False
        for _, target, i in candidates:
            if p[i] >= highs[i] or p[i] >= target:
                continue
            trial = p[:]
            trial[i] += 1
            if truck_feasible(trial, sigma, truck_inventory):
                p = trial
                changed = True
    return p


def truck_penalty(b_pred: float) -> float:
    """Equation (23): smooth warning penalty for low/high predicted truck inventory."""
    mu = cfg.TRUCK_PENALTY_MU
    eps = cfg.TRUCK_PENALTY_EPSILON
    b_l = cfg.TRUCK_WARNING_LOWER
    b_u = cfg.TRUCK_WARNING_UPPER
    # Stable enough for the small configured inventory range.
    return mu * (
        1.0 / (1.0 + math.exp((b_pred - b_l) / eps))
        - 1.0 / (1.0 + math.exp((b_u - b_pred) / eps))
    )


def replicator_allocate(
    inventory: List[int], demand: List[int], reference: List[int],
    truck_inventory: int
) -> Tuple[List[int], List[int], List[int], List[float]]:
    """Compute one-hour allocation using equations (19)-(29), then verify feasibility."""
    n = cfg.N_STATIONS

    # Equations (19)-(22): predicted no-truck inventory, signed error,
    # direction sigma, and request r=|e|/tau.
    predicted = [inventory[i] - demand[i] for i in range(n)]
    error = [reference[i] - predicted[i] for i in range(n)]
    sigma = [1 if e > 0 else (-1 if e < 0 else 0) for e in error]
    tau = cfg.REQUEST_TIME_CONSTANT
    requests = [round_int(abs(e) / tau) for e in error]

    lows, highs = local_allocation_bounds(inventory, demand, sigma)

    # Joint local lower bounds must fit the shared hourly capacity.
    if sum(lows) > cfg.HOURLY_HANDLING_CAPACITY or any(
        lows[i] > highs[i] for i in range(n)
    ):
        return [0] * n, sigma, requests, [0.0] * n

    # Initialize positive strategy mass for eligible stations and virtual slack.
    # Slack s=P-sum(p), with f_s=0, as in equations (24)-(25).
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

    # Equations (23), (26)-(29): global replicator iterations.
    weights = cfg.ALLOCATION_WEIGHT
    for _ in range(cfg.REPLICATOR_ROUNDS):
        b_pred = truck_inventory - sum(sigma[i] * p[i] for i in range(n))
        penalty = truck_penalty(b_pred)
        benefits = [
            2.0 * weights[i] * (requests[i] - p[i]) - sigma[i] * penalty
            for i in range(n)
        ]
        # f_bar=(sum_i p_i f_i + p_s f_s)/P; f_s=0.
        f_bar = sum(p[i] * benefits[i] for i in range(n)) / P
        p_tilde = [
            p[i] + cfg.REPLICATOR_STEP_SIZE * p[i] * (benefits[i] - f_bar)
            for i in range(n)
        ]
        # Equation (29): componentwise box projection.
        p_box = [clip(p_tilde[i], lows[i], highs[i]) for i in range(n)]
        s_box = sum(p_box)

        # Common capacity factor alpha preserves all lower bounds and sum(p)<=P.
        if s_box <= P:
            alpha = 1.0
        else:
            denominator = s_box - sum(lows)
            alpha = (P - sum(lows)) / denominator if denominator > 0 else 0.0
        p = [
            lows[i] + alpha * (p_box[i] - lows[i])
            for i in range(n)
        ]
        slack = P - sum(p)

    # Final integer conversion and hard truck-inventory feasibility check.
    p_int = integerize_allocation(p, lows, highs, sigma, truck_inventory)
    if p_int is None:
        # No feasible manifest: issue no truck movement. This is a safety outcome,
        # not a third allocation policy. The physical state equation still applies.
        p_int = [0] * n

    return p_int, sigma, requests, [float(v) for v in p]


def simulate_rule(rule: str) -> List[dict]:
    """Run one policy for 24 hours and return long-format station/hour records."""
    inventory = [int(v) for v in cfg.INITIAL_INVENTORY]
    truck_inventory = int(cfg.INITIAL_TRUCK_INVENTORY)
    total_fleet = sum(inventory) + truck_inventory
    if any(not 0 <= inventory[i] <= cfg.STATION_CAPACITY[i]
           for i in range(cfg.N_STATIONS)):
        raise ValueError("Initial station inventory must be within station capacity.")
    if not 0 <= truck_inventory <= cfg.TRUCK_CAPACITY:
        raise ValueError("Initial truck inventory must be within truck capacity.")
    rows = []

    for hour in range(cfg.HORIZON_HOURS):
        demand = demand_at_hour(hour)
        reference = reference_at_hour(hour)

        if rule == "no_allocation":
            # Equation (31): disabled truck, p_i=u_i=0.
            p = [0] * cfg.N_STATIONS
            sigma = [0] * cfg.N_STATIONS
            requests = [0] * cfg.N_STATIONS
        elif rule == "replicator":
            p, sigma, requests, _ = replicator_allocate(
                inventory, demand, reference, truck_inventory
            )
        else:
            raise ValueError(f"Unknown rule: {rule}")

        # Equation (2): signed truck action u_i=sigma_i*p_i.
        action = [sigma[i] * p[i] for i in range(cfg.N_STATIONS)]

        # Equation (4): x_i(k+1)=x_i(k)+u_i(k)-D_i(k).
        next_inventory = [
            inventory[i] + action[i] - demand[i]
            for i in range(cfg.N_STATIONS)
        ]

        # Equation (6): b(k+1)=b(k)-sum_i u_i(k).
        next_truck = truck_inventory - sum(action)
        if any(not 0 <= next_inventory[i] <= cfg.STATION_CAPACITY[i]
               for i in range(cfg.N_STATIONS)):
            raise ValueError(
                f"{rule} violates station inventory bounds at hour {hour}: "
                f"{next_inventory}"
            )
        if not 0 <= next_truck <= cfg.TRUCK_CAPACITY:
            raise ValueError(
                f"{rule} violates truck inventory bounds at hour {hour}: {next_truck}"
            )
        if sum(next_inventory) + next_truck != total_fleet:
            raise AssertionError(f"Fleet conservation failed at hour {hour} for {rule}.")

        # Equation (11): J=sum_i w_i(p_i-r_i)^2.
        # For no-allocation, requests are still evaluated for meaningful mismatch.
        if rule == "no_allocation":
            predicted = [inventory[i] - demand[i] for i in range(cfg.N_STATIONS)]
            error = [reference[i] - predicted[i] for i in range(cfg.N_STATIONS)]
            requests = [round_int(abs(e) / cfg.REQUEST_TIME_CONSTANT) for e in error]
        station_costs = [
            cfg.ALLOCATION_WEIGHT[i] * (p[i] - requests[i]) ** 2
            for i in range(cfg.N_STATIONS)
        ]
        total_cost = sum(station_costs)

        for i in range(cfg.N_STATIONS):
            rows.append({
                "rule": rule,
                "hour": hour,
                "station": f"Station_{i+1}",
                "station_type": "uphill" if i in cfg.UPHILL_STATIONS else "downhill",
                "reference": reference[i],
                "demand": demand[i],
                "inventory_start": inventory[i],
                "inventory_end": next_inventory[i],
                "truck_action": action[i],
                "truck_inventory_start": truck_inventory,
                "truck_inventory_end": next_truck,
                "request": requests[i],
                "J_mismatch_station": station_costs[i],
                "J_mismatch_total_hour": total_cost,
            })

        inventory = next_inventory
        truck_inventory = next_truck

    return rows


def write_csv(rows: List[dict], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / cfg.CSV_FILENAME
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def plot_inventories(all_rows: List[dict], output_dir: Path) -> None:
    """Plot uphill/downhill inventories, comparing the two requested policies."""
    output_dir.mkdir(parents=True, exist_ok=True)
    fig, axes = plt.subplots(2, 1, figsize=(11, 8), sharex=True)

    for ax, group, title in [
        (axes[0], "uphill", "Uphill stations"),
        (axes[1], "downhill", "Downhill stations"),
    ]:
        for rule in ("no_allocation", "replicator"):
            for station in sorted({
                r["station"] for r in all_rows
                if r["station_type"] == group and r["rule"] == rule
            }):
                selected = [
                    r for r in all_rows
                    if r["rule"] == rule and r["station"] == station
                ]
                hours = [r["hour"] for r in selected]
                values = [r["inventory_end"] for r in selected]
                ax.plot(hours, values, marker="o", markersize=2,
                        label=f"{rule} - {station}")
        ax.axhline(cfg.COMFORT_MIN_FRACTION * cfg.STATION_CAPACITY[0],
                   linestyle="--", linewidth=1, label="comfort min")
        ax.axhline(cfg.COMFORT_MAX_FRACTION * cfg.STATION_CAPACITY[0],
                   linestyle="--", linewidth=1, label="comfort max")
        ax.set_title(title)
        ax.set_ylabel("Bikes")
        ax.grid(True, alpha=0.3)
        ax.legend(ncol=2, fontsize=8)

    axes[-1].set_xlabel("Hour")
    axes[-1].set_xticks(range(cfg.HORIZON_HOURS))
    fig.suptitle("Station inventory: no allocation vs replicator dynamics")
    fig.tight_layout()
    fig.savefig(output_dir / cfg.PLOT_FILENAME, dpi=160)
    plt.close(fig)


def main() -> None:
    output_dir = Path(cfg.OUTPUT_DIR)
    all_rows = simulate_rule("no_allocation") + simulate_rule("replicator")
    write_csv(all_rows, output_dir)
    plot_inventories(all_rows, output_dir)

    # Concise run summary and checks.
    for rule in ("no_allocation", "replicator"):
        rows = [r for r in all_rows if r["rule"] == rule]
        daily_j = sum(
            next(r["J_mismatch_total_hour"] for r in rows if r["hour"] == h)
            for h in range(cfg.HORIZON_HOURS)
        )
        print(f"{rule}: daily J mismatch = {daily_j}")
    print(f"Saved: {output_dir / cfg.CSV_FILENAME}")
    print(f"Saved: {output_dir / cfg.PLOT_FILENAME}")


if __name__ == "__main__":
    main()
