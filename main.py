"""Run all Bicing rebalancing experiments and write result tables and figures."""

from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

from src.metrics import compare_to_centralized, simulate
from src.model import Config, generate_scenario
from src.plotting import (
    plot_blackout_stress,
    plot_communication_sweep,
    plot_nominal_inventories,
    plot_truck_and_cost,
)


ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
FIGURES = RESULTS / "figures"
METHODS = (
    "No Rebalancing",
    "Proportional Allocation",
    "Distributed Replicator",
    "Centralized Optimum",
)
SUMMARY_FIELDS = (
    "scenario", "method", "rounds", "J_daily", "optimality_gap_percent", "H_empty", "H_full",
    "H_comfort", "average_nash_gap", "mean_iterations", "negotiation_seconds",
    "scalars_exchanged_per_hour", "admissibility_pass_rate", "fallback_count",
    "truck_utilization", "central_solver_failures",
)


def rounded_row(row: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    return {field: round(row[field], 6) if isinstance(row[field], float) else row[field] for field in fields}


def write_csv(path: Path, fields: tuple[str, ...], rows: list[dict[str, Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rounded_row(row, fields) for row in rows)


def markdown_table(fields: tuple[str, ...], rows: list[dict[str, Any]]) -> str:
    headers = [field.replace("_", " ") for field in fields]
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    for row in rows:
        values = [str(rounded_row(row, fields)[field]) for field in fields]
        lines.append("| " + " | ".join(values) + " |")
    return "\n".join(lines)


def print_table(title: str, fields: tuple[str, ...], rows: list[dict[str, Any]]) -> None:
    print(f"\n{title}\n{markdown_table(fields, rows)}")


def main() -> None:
    config = Config()
    RESULTS.mkdir(exist_ok=True)
    FIGURES.mkdir(parents=True, exist_ok=True)
    all_results: dict[str, dict[str, dict[str, Any]]] = {}
    summary_rows: list[dict[str, Any]] = []

    for scenario_name, is_blackout in (("Nominal", False), ("Blackout", True)):
        scenario = generate_scenario(config, blackout=is_blackout)
        run_results: dict[str, dict[str, Any]] = {}
        for method in METHODS:
            run_results[method] = simulate(
                scenario,
                config,
                method,
                rounds=config.replicator_rounds if method == "Distributed Replicator" else None,
            )
        compare_to_centralized(run_results)
        all_results[scenario_name] = run_results
        for method, result in run_results.items():
            summary_rows.append(
                {
                    "scenario": scenario_name,
                    "method": method,
                    "rounds": config.replicator_rounds if method == "Distributed Replicator" else "-",
                    **result,
                }
            )

    sweep_rows: list[dict[str, Any]] = []
    for scenario_name, is_blackout in (("Nominal", False), ("Blackout", True)):
        scenario = generate_scenario(config, blackout=is_blackout)
        for rounds in (5, 20, 100):
            result = simulate(scenario, config, "Distributed Replicator", rounds=rounds)
            central_cost = all_results[scenario_name]["Centralized Optimum"]["J_daily"]
            result["optimality_gap_percent"] = 100.0 * (result["J_daily"] - central_cost) / max(central_cost, 1e-12)
            sweep_rows.append(
                {
                    "scenario": scenario_name,
                    "rounds": rounds,
                    "J_daily": result["J_daily"],
                    "optimality_gap_percent": result["optimality_gap_percent"],
                    "average_nash_gap": result["average_nash_gap"],
                    "admissibility_pass_rate": result["admissibility_pass_rate"],
                    "fallback_count": result["fallback_count"],
                    "fallback_rate": result["fallback_count"] / config.horizon,
                    "scalars_exchanged_per_hour": result["scalars_exchanged_per_hour"],
                    "mean_iterations": result["mean_iterations"],
                    "negotiation_seconds": result["negotiation_seconds"],
                }
            )

    summary_fields = SUMMARY_FIELDS
    sweep_fields = (
        "scenario", "rounds", "J_daily", "optimality_gap_percent", "average_nash_gap",
        "admissibility_pass_rate", "fallback_count", "fallback_rate",
        "scalars_exchanged_per_hour", "mean_iterations", "negotiation_seconds",
    )
    write_csv(RESULTS / "comparison_summary.csv", summary_fields, summary_rows)
    write_csv(RESULTS / "communication_budget_sweep.csv", sweep_fields, sweep_rows)
    (RESULTS / "summary.md").write_text(
        "# Bicing Rebalancing Simulation Results\n\n"
        "## Daily comparison\n\n" + markdown_table(summary_fields, summary_rows)
        + "\n\n## Communication budget sweep\n\n" + markdown_table(sweep_fields, sweep_rows) + "\n",
        encoding="utf-8",
    )

    nominal_scenario = generate_scenario(config)
    plot_nominal_inventories(all_results["Nominal"], nominal_scenario, config, FIGURES / "nominal_inventories.png")
    plot_truck_and_cost(all_results["Nominal"], config, FIGURES / "truck_and_cost.png")
    plot_blackout_stress(all_results["Nominal"], all_results["Blackout"], FIGURES / "blackout_stress_test.png")
    plot_communication_sweep(sweep_rows, FIGURES / "comm_budget_tradeoff.png")

    print_table("Daily comparison", summary_fields, summary_rows)
    print_table("Communication budget sweep", sweep_fields, sweep_rows)
    print(f"\nWrote CSV, Markdown, and figures under {RESULTS}")


if __name__ == "__main__":
    main()