"""Step-size sweep (h) triggering simulation.py and its sweep plotters."""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List

import config as cfg
import simulation as sim


def total_daily_cost(rows: List[dict]) -> float:
    by_hour = {r["hour"]: float(r["J_mismatch_total_hour"]) for r in rows}
    return sum(by_hour.values())


def main() -> None:
    output_dir = Path(cfg.OUTPUT_DIR)
    h_values = [0.005, 0.01, 0.015, 0.02, 0.03]

    central_rows = sim.simulate_rule("centralized")
    c_total = total_daily_cost(central_rows)

    h_rows: Dict[float, List[dict]] = {}
    original_h = cfg.REPLICATOR_STEP_SIZE

    print(f"Centralized J_daily = {c_total:.2f} (L = {cfg.REPLICATOR_ROUNDS})")
    print(f"{'h':>8} | {'J_daily':>9} | {'Excess vs Central':>17}")
    print("-" * 40)

    try:
        for h_val in h_values:
            cfg.REPLICATOR_STEP_SIZE = h_val
            rows = sim.simulate_rule("replicator")
            h_rows[h_val] = rows
            j_total = total_daily_cost(rows)
            print(f"{h_val:8.4f} | {j_total:9.2f} | {j_total - c_total:+17.2f}")
    finally:
        cfg.REPLICATOR_STEP_SIZE = original_h

    inv_path = sim.plot_sweep_inventories(
        sweep_rows=h_rows,
        central_rows=central_rows,
        param_label="h",
        fixed_context=f"L = {cfg.REPLICATOR_ROUNDS}",
        output_dir=output_dir,
        filename="h_sweep_inventories.png",
    )
    cost_path = sim.plot_sweep_costs(
        sweep_rows=h_rows,
        central_rows=central_rows,
        param_label="h",
        fixed_context=f"L = {cfg.REPLICATOR_ROUNDS}",
        output_dir=output_dir,
        filename="h_sweep_costs.png",
    )
    gap_path = sim.plot_sweep_nash_gap(
        sweep_rows=h_rows,
        param_label="h",
        fixed_context=f"L = {cfg.REPLICATOR_ROUNDS}",
        output_dir=output_dir,
        filename="h_sweep_nash_gap.png",
    )
    print(f"Saved: {inv_path}")
    print(f"Saved: {cost_path}")
    print(f"Saved: {gap_path}")


if __name__ == "__main__":
    main()