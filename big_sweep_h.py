"""Step-size sweep (h) triggering simulation.py and its sweep plotters."""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Dict, List

import big_config as cfg
import big_simulation as sim


def total_daily_cost(rows: List[dict]) -> float:
    by_hour = {r["hour"]: float(r["J_mismatch_total_hour"]) for r in rows}
    return sum(by_hour.values())


def main() -> None:
    output_dir = Path(cfg.OUTPUT_DIR)
    output_dir.mkdir(parents=True, exist_ok=True)
    # h_values = [0.005, 0.01, 0.02, 0.03, 0.05]
    h_values = [0.03, 0.05, 0.06, 0.07, 0.08, 0.09]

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

    raw_path = output_dir / "big_h_sweep_hourly_results.csv"
    if h_rows:
        fieldnames = ["h"] + [
            key for key in next(iter(h_rows.values()))[0] if key != "nash_gap_history"
        ]
        with raw_path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(
                file, fieldnames=fieldnames, extrasaction="ignore"
            )
            writer.writeheader()
            for h_val, rows in h_rows.items():
                writer.writerows({"h": h_val, **row} for row in rows)

    metrics_path = output_dir / "big_h_sweep_metrics.csv"
    metric_columns = [
        "h",
        "hours_evaluated",
        "J_daily",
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
    with metrics_path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=metric_columns)
        writer.writeheader()
        for h_val, rows in h_rows.items():
            metrics = sim.compute_performance_metrics(rows)["replicator"]
            writer.writerow({"h": h_val, **metrics})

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
    print(f"Saved: {raw_path}")
    print(f"Saved: {metrics_path}")


if __name__ == "__main__":
    main()