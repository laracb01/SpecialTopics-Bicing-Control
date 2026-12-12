"""Communication-round sweep (L) at fixed step size h = 0.02."""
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
    h_fixed = 0.05
    L_values = [5, 20, 50, 70, 100]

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

    raw_path = output_dir / "big_L_sweep_hourly_results.csv"
    if L_rows:
        fieldnames = ["L"] + [
            key for key in next(iter(L_rows.values()))[0] if key != "nash_gap_history"
        ]
        with raw_path.open("w", newline="", encoding="utf-8") as file:
            writer = csv.DictWriter(
                file, fieldnames=fieldnames, extrasaction="ignore"
            )
            writer.writeheader()
            for L_val, rows in L_rows.items():
                writer.writerows({"L": L_val, **row} for row in rows)

    metrics_path = output_dir / "big_L_sweep_metrics.csv"
    metric_columns = [
        "L",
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
        for L_val, rows in L_rows.items():
            metrics = sim.compute_performance_metrics(rows)["replicator"]
            writer.writerow({"L": L_val, **metrics})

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
    print(f"Saved: {raw_path}")
    print(f"Saved: {metrics_path}")

    # Evaluate the requested h and L values together to identify their best pair.
    h_values = [0.005, 0.01, 0.02, 0.03, 0.05]
    original_h = cfg.REPLICATOR_STEP_SIZE
    original_L = cfg.REPLICATOR_ROUNDS
    grid_results = []
    best_pair = None
    best_rows: List[dict] = []
    try:
        for h_val in h_values:
            cfg.REPLICATOR_STEP_SIZE = h_val
            for L_val in L_values:
                cfg.REPLICATOR_ROUNDS = L_val
                rows = sim.simulate_rule("replicator")
                metrics = sim.compute_performance_metrics(rows)["replicator"]
                result = {"h": h_val, "L": L_val, **metrics}
                grid_results.append(result)
                if best_pair is None or float(metrics["J_daily"]) < float(
                    best_pair["J_daily"]
                ):
                    best_pair = result
                    best_rows = rows
    finally:
        cfg.REPLICATOR_STEP_SIZE = original_h
        cfg.REPLICATOR_ROUNDS = original_L

    grid_path = output_dir / "big_h_L_grid_metrics.csv"
    grid_columns = [
        "h",
        "L",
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
    with grid_path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=grid_columns)
        writer.writeheader()
        writer.writerows(grid_results)

    if best_pair is None:
        raise RuntimeError("The h/L parameter grid produced no simulation results.")
    best_hourly_path = output_dir / "big_best_parameter_pair_hourly_results.csv"
    with best_hourly_path.open("w", newline="", encoding="utf-8") as file:
        fieldnames = [
            key for key in best_rows[0] if key != "nash_gap_history"
        ]
        writer = csv.DictWriter(
            file, fieldnames=fieldnames, extrasaction="ignore"
        )
        writer.writeheader()
        writer.writerows(best_rows)

    full_rows = (
        sim.simulate_rule("no_allocation")
        + sim.simulate_rule("proportional")
        + best_rows
        + central_rows
    )
    best_metrics = sim.compute_performance_metrics(full_rows)
    best_metrics_path = sim.write_metrics_csv(
        best_metrics, output_dir, filename="big_best_parameter_pair_metrics.csv"
    )
    best_metrics_plot = sim.plot_metrics_table(
        best_metrics, output_dir, filename="big_best_parameter_pair_metrics.png"
    )
    print(
        f"\nBest grid pair: h = {best_pair['h']:g}, L = {best_pair['L']} "
        f"(Replicator J_daily = {best_pair['J_daily']:.2f})"
    )
    header = (
        f"{'Method':<15} | {'Hrs':>3} | {'J_daily':>8} | {'Gap':>9} | "
        f"{'H_emp':>5} | {'H_full':>6} | {'H_comf':>6} | {'U_truck':>7} | "
        f"{'NashGap':>8} | {'Scalars/h':>9} | {'Pass%':>6} | {'Fallback%':>9}"
    )
    print(header)
    print("-" * len(header))
    for rule, metrics in best_metrics.items():
        print(
            f"{rule:<15} | {metrics['hours_evaluated']:>3d} | "
            f"{metrics['J_daily']:>8.2f} | "
            f"{str(metrics.get('optimality_gap_pct', '0.00%')):>9} | "
            f"{metrics['H_empty']:>5d} | {metrics['H_full']:>6d} | "
            f"{metrics['H_comfort']:>6d} | {metrics['U_truck']:>7.3f} | "
            f"{metrics['mean_nash_gap']:>8.4f} | "
            f"{metrics['scalars_per_hr']:>9.1f} | "
            f"{metrics['admissibility_pass_pct']:>5.1f}% | "
            f"{metrics['fallback_rate_pct']:>8.1f}%"
        )
    print(f"Saved: {grid_path}")
    print(f"Saved: {best_hourly_path}")
    print(f"Saved: {best_metrics_path}")
    print(f"Saved: {best_metrics_plot}")


if __name__ == "__main__":
    main()