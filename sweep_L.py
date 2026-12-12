"""Communication-round sweep (L) at fixed step size h = 0.02."""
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
    h_fixed = 0.02
    # L_values = [5, 10, 20, 40, 60, 100]
    L_values = [60, 70, 75, 80, 90, 100]

    central_rows = sim.simulate_rule("centralized")
    c_total = total_daily_cost(central_rows)

    L_rows: Dict[int, List[dict]] = {}
    original_h = cfg.REPLICATOR_STEP_SIZE
    original_L = cfg.REPLICATOR_ROUNDS

    print(f"Centralized J_daily = {c_total:.2f} (fixed h = {h_fixed:g})")
    print(f"{'L':>8} | {'Scalars/hr':>10} | {'J_daily':>9} | {'Excess vs Central':>17}")
    print("-" * 53)

    try:
        cfg.REPLICATOR_STEP_SIZE = h_fixed
        for L_val in L_values:
            cfg.REPLICATOR_ROUNDS = L_val
            rows = sim.simulate_rule("replicator")
            L_rows[L_val] = rows
            j_total = total_daily_cost(rows)
            # Uplink: 2 scalars/station (p_i, f_i); Downlink: 2 broadcast scalars (f_bar, penalty)
            scalars_per_hr = (2 * cfg.N_STATIONS + 2) * L_val
            print(
                f"{L_val:8d} | {scalars_per_hr:10d} | {j_total:9.2f} | "
                f"{j_total - c_total:+17.2f}"
            )
    finally:
        cfg.REPLICATOR_STEP_SIZE = original_h
        cfg.REPLICATOR_ROUNDS = original_L

    inv_path = sim.plot_sweep_inventories(
        sweep_rows=L_rows,
        central_rows=central_rows,
        param_label="L",
        fixed_context=f"h = {h_fixed:g}",
        output_dir=output_dir,
        filename="rounds_L_inventories.png",
    )
    cost_path = sim.plot_sweep_costs(
        sweep_rows=L_rows,
        central_rows=central_rows,
        param_label="L",
        fixed_context=f"h = {h_fixed:g}",
        output_dir=output_dir,
        filename="rounds_L_costs.png",
    )
    gap_path = sim.plot_sweep_nash_gap(
    sweep_rows=L_rows,
    param_label="L",
    fixed_context=f"h = {h_fixed:g}",
    output_dir=output_dir,
    filename="rounds_L_nash_gap.png",
)
    print(f"Saved: {inv_path}")
    print(f"Saved: {cost_path}")
    print(f"Saved: {gap_path}")


if __name__ == "__main__":
    main()