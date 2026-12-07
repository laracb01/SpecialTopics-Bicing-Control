"""Publication-ready plots for nominal, blackout, and communication studies."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from src.model import Config, Scenario


COLORS = {
    "No Rebalancing": "#68737d",
    "Proportional Allocation": "#d97732",
    "Distributed Replicator": "#168a83",
    "Centralized Optimum": "#3467a5",
}


def plot_nominal_inventories(
    results: dict[str, dict[str, Any]], scenario: Scenario, config: Config, path: Path
) -> None:
    hours = np.arange(config.horizon + 1)
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.8), constrained_layout=True)
    sample_stations = (0, config.n_stations // 2)
    titles = ("Uphill station 1", "Downhill station 1", "Fleet mean per station")

    for idx, (axis, station, title) in enumerate(zip(axes[:2], sample_stations, titles[:2])):
        capacity = scenario.capacities[station]
        band_label = "Comfort band [0.2C, 0.8C]" if idx == 0 else None
        ref_label = "Target reference" if idx == 0 else None
        axis.fill_between(hours, 0.2 * capacity, 0.8 * capacity, color="#d9e8e2", alpha=0.8, label=band_label)
        axis.plot(hours, scenario.references[:, station], color="#222222", linestyle="--", linewidth=1.3, label=ref_label)
        for name, result in results.items():
            axis.plot(hours, result["inventory"][:, station], label=name if idx == 0 else None, color=COLORS[name], linewidth=1.8)
        axis.set_title(title, fontsize=11)
        axis.set_ylabel("Bikes at station [bikes]", fontsize=10)
        axis.set_xlabel("Hour of day [h]", fontsize=10)
        axis.set_xlim(0, config.horizon)
        axis.grid(alpha=0.25)

    axis = axes[2]
    comfort_low = (0.2 * scenario.capacities).mean()
    comfort_high = (0.8 * scenario.capacities).mean()
    axis.fill_between(hours, comfort_low, comfort_high, color="#d9e8e2", alpha=0.8)
    axis.plot(hours, scenario.references.mean(axis=1), color="#222222", linestyle="--", linewidth=1.3)
    for name, result in results.items():
        axis.plot(hours, result["inventory"].mean(axis=1), color=COLORS[name], linewidth=1.8)
    axis.set_title(titles[2], fontsize=11)
    axis.set_ylabel("Mean inventory [bikes/station]", fontsize=10)
    axis.set_xlabel("Hour of day [h]", fontsize=10)
    axis.set_xlim(0, config.horizon)
    axis.grid(alpha=0.25)

    axes[0].legend(fontsize=8.5, loc="best")
    fig.suptitle("Nominal station inventory trajectories", fontsize=13)
    fig.savefig(path, dpi=220, bbox_inches="tight")
    plt.close(fig)


def plot_truck_and_cost(results: dict[str, dict[str, Any]], config: Config, path: Path) -> None:
    hours = np.arange(config.horizon)
    state_hours = np.arange(config.horizon + 1)
    fig, axes = plt.subplots(2, 1, figsize=(10, 6.8), sharex=True, constrained_layout=True)

    for name, result in results.items():
        axes[0].plot(hours, result["hourly_cost"], label=name, color=COLORS[name], linewidth=1.8)
        axes[1].plot(state_hours, result["truck"], label=name, color=COLORS[name], linewidth=1.8)

    axes[0].set_ylabel("Hourly mismatch cost [bikes$^2$]", fontsize=10)
    axes[0].set_title("Hourly mismatch cost and truck inventory", fontsize=12)
    axes[0].grid(alpha=0.25)
    axes[0].legend(ncol=2, fontsize=9, loc="upper right")

    axes[1].set_ylabel("Truck onboard [bikes]", fontsize=10)
    axes[1].set_xlabel("Hour of day [h]", fontsize=10)
    axes[1].set_xlim(0, config.horizon)
    axes[1].set_ylim(-0.5, config.truck_capacity + 0.5)
    axes[1].grid(alpha=0.25)

    fig.savefig(path, dpi=220, bbox_inches="tight")
    plt.close(fig)


def plot_blackout_stress(
    nominal: dict[str, dict[str, Any]], blackout: dict[str, dict[str, Any]], path: Path
) -> None:
    names = list(nominal)
    x = np.arange(len(names))
    width = 0.36
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.8), constrained_layout=True)

    for offset, (label, results, color) in enumerate(
        (("Nominal", nominal, "#168a83"), ("Blackout from 07:00", blackout, "#d97732"))
    ):
        bars_cost = axes[0].bar(
            x + (offset - 0.5) * width,
            [results[name]["J_daily"] for name in names],
            width,
            label=label,
            color=color,
            alpha=0.9,
        )
        bars_comfort = axes[1].bar(
            x + (offset - 0.5) * width,
            [results[name]["H_comfort"] for name in names],
            width,
            label=label,
            color=color,
            alpha=0.9,
        )
        axes[0].bar_label(bars_cost, fmt="%.0f", padding=2, fontsize=8.5)
        axes[1].bar_label(bars_comfort, fmt="%.0f", padding=2, fontsize=8.5)

    axes[0].set_ylabel("Daily mismatch cost [bikes$^2$]", fontsize=10)
    axes[0].set_title("Daily objective cost", fontsize=11)
    axes[1].set_ylabel("Station-hours outside comfort band [h]", fontsize=10)
    axes[1].set_title("Comfort-band violations", fontsize=11)

    for axis in axes:
        axis.set_xticks(x, names, rotation=20, ha="right")
        axis.margins(y=0.15)
        axis.grid(axis="y", alpha=0.25)
        axis.legend(fontsize=9)

    fig.suptitle("Blackout stress test: before and after 07:00", fontsize=13)
    fig.savefig(path, dpi=220, bbox_inches="tight")
    plt.close(fig)


def plot_communication_sweep(sweep: list[dict[str, Any]], path: Path) -> None:
    fig, axes = plt.subplots(3, 1, figsize=(9, 9.5), sharex=True, constrained_layout=True)
    styles = {"Nominal": ("#168a83", "o"), "Blackout": ("#d97732", "s")}

    for scenario_name, (color, marker) in styles.items():
        rows = [row for row in sweep if row["scenario"] == scenario_name]
        rows.sort(key=lambda row: row["rounds"])
        scalar_counts = [row["scalars_exchanged_per_hour"] for row in rows]

        axes[0].plot(scalar_counts, [row["J_daily"] for row in rows], marker=marker, color=color, linewidth=1.8, label=scenario_name)
        axes[1].plot(scalar_counts, [row["average_nash_gap"] for row in rows], marker=marker, color=color, linewidth=1.8, label=scenario_name)
        axes[2].plot(scalar_counts, [row["fallback_rate"] for row in rows], marker=marker, color=color, linewidth=1.8, label=scenario_name)

        for row in rows:
            x_val = row["scalars_exchanged_per_hour"]
            y_vals = (row["J_daily"], row["average_nash_gap"], row["fallback_rate"])
            for axis, y_val in zip(axes, y_vals):
                axis.annotate(
                    f"L={row['rounds']}",
                    (x_val, y_val),
                    xytext=(5, 4),
                    textcoords="offset points",
                    fontsize=8.5,
                    color=color,
                )

    axes[0].set_ylabel("Daily cost [bikes$^2$]", fontsize=10)
    axes[1].set_ylabel("Average Nash gap [bikes]", fontsize=10)
    axes[2].set_ylabel("Fallback rate [fraction/hour]", fontsize=10)
    axes[2].set_xlabel("Scalars exchanged per hour [scalars/h]", fontsize=10)
    axes[0].set_title("Communication-round budget trade-off", fontsize=12)

    for axis in axes:
        axis.margins(x=0.08, y=0.16)
        axis.grid(alpha=0.25)
        axis.legend(fontsize=9)

    fig.savefig(path, dpi=220, bbox_inches="tight")
    plt.close(fig)