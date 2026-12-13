"""All 20-station simulation parameters live here."""

# Network
N_STATIONS = 20
UPHILL_STATIONS = list(range(0, 8))
MIDDLE_STATIONS = list(range(8, 12))
DOWNHILL_STATIONS = list(range(12, 20))
HORIZON_HOURS = 24
DT_HOURS = 1

# Station physical parameters (bikes)
STATION_CAPACITY = (
    [30, 30, 30, 30, 15, 15, 15, 15]
    + [15, 15, 15, 15]
    + [30, 30, 30, 30, 15, 15, 15, 15]
)
INITIAL_INVENTORY = (
    [15, 15, 15, 15, 8, 8, 8, 8]
    + [8, 8, 8, 8]
    + [15, 15, 15, 15, 8, 8, 8, 8]
)
COMFORT_MIN_FRACTION = 0.20
COMFORT_MAX_FRACTION = 0.80

# Rows are hours 0..23; columns are stations 1..20. Each row keeps 216 bikes
# at stations, leaving the initial 10 bikes on the truck.
_NEUTRAL_INVENTORY = INITIAL_INVENTORY
_MORNING_RAMP_1 = (
    [16, 16, 16, 16, 9, 9, 9, 9]
    + [9, 9, 9, 9]
    + [13, 13, 13, 13, 7, 7, 7, 7]
)
_MORNING_RAMP_2 = (
    [18, 18, 18, 18, 9, 9, 9, 9]
    + [9, 9, 9, 9]
    + [12, 12, 12, 12, 6, 6, 6, 6]
)
_MORNING_PEAK = (
    [20, 20, 20, 20, 10, 10, 10, 10]
    + [9, 9, 9, 9]
    + [9, 9, 9, 9, 6, 6, 6, 6]
)
_EVENING_RAMP = (
    [11, 11, 11, 11, 7, 7, 7, 7]
    + [7, 7, 7, 7]
    + [19, 19, 19, 19, 10, 10, 10, 10]
)
_EVENING_PEAK = (
    [10, 10, 10, 10, 6, 6, 6, 6]
    + [7, 7, 7, 7]
    + [21, 21, 21, 21, 10, 10, 10, 10]
)

REFERENCE_INVENTORY_BY_HOUR = [
    _NEUTRAL_INVENTORY[:],  # 00
    _NEUTRAL_INVENTORY[:],  # 01
    _NEUTRAL_INVENTORY[:],  # 02
    _NEUTRAL_INVENTORY[:],  # 03
    _NEUTRAL_INVENTORY[:],  # 04
    _MORNING_RAMP_1[:],      # 05: begin preparing for the 07:00 peak
    _MORNING_RAMP_2[:],      # 06
    _MORNING_PEAK[:],        # 07
    _MORNING_PEAK[:],        # 08
    _MORNING_PEAK[:],        # 09
    _MORNING_RAMP_2[:],      # 10: ease back toward midday balance
    _NEUTRAL_INVENTORY[:],  # 11
    _NEUTRAL_INVENTORY[:],  # 12
    _NEUTRAL_INVENTORY[:],  # 13
    _NEUTRAL_INVENTORY[:],  # 14
    _EVENING_RAMP[:],        # 15: begin preparing for the 17:00 peak
    _EVENING_PEAK[:],        # 16
    _EVENING_PEAK[:],        # 17
    _EVENING_PEAK[:],        # 18
    _EVENING_RAMP[:],        # 19
    _NEUTRAL_INVENTORY[:],  # 20
    _NEUTRAL_INVENTORY[:],  # 21
    _NEUTRAL_INVENTORY[:],  # 22
    _NEUTRAL_INVENTORY[:],  # 23
]

# Truck parameters (bikes)
TRUCK_CAPACITY = 40                  # M
INITIAL_TRUCK_INVENTORY = 10         # b(0)
HOURLY_HANDLING_CAPACITY = 35        # P
# HOURLY_HANDLING_CAPACITY = 100        # P

PER_STATION_VISIT_LIMIT = (
    [6, 6, 6, 6, 5, 5, 5, 5]
    + [4, 4, 4, 4]
    + [6, 6, 6, 6, 5, 5, 5, 5]
)

# Request / replicator parameters
REQUEST_TIME_CONSTANT = 1.5          # tau
REPLICATOR_STEP_SIZE = 0.05          # h
REPLICATOR_ROUNDS = 100               # L
REPLICATOR_TOLERANCE = 1e-4
ALLOCATION_WEIGHT = (
    [2.5, 2.5, 2.5, 2.5, 2.0, 2.0, 2.0, 2.0]
    + [0.8, 0.8, 0.8, 0.8]
    + [2.5, 2.5, 2.5, 2.5, 2.0, 2.0, 2.0, 2.0]
)
TRUCK_PENALTY_MU = 2.0
TRUCK_PENALTY_EPSILON = 2.0
TRUCK_WARNING_LOWER = 3.0
TRUCK_WARNING_UPPER = 17.0

# Positive demand means customer departures; negative demand means arrivals.
UPHILL_DEMAND_PROFILE = {
    6: 1,
    7: 4, 8: 6, 9: 6, 10: 4,
    11: 2, 12: 1, 13: -1, 14: -1, 15: -1, 16: -2,
    17: -5, 18: -6, 19: -5,
    20: -2, 21: -1,
}
MIDDLE_DEMAND_PROFILE = {
    7: 2, 8: 2, 9: 2, 10: 2,
    17: -2, 18: -2, 19: -2,
}
DOWNHILL_DEMAND_PROFILE = {
    hour: -(
        UPHILL_DEMAND_PROFILE.get(hour, 0)
        + MIDDLE_DEMAND_PROFILE.get(hour, 0) // 2
    )
    for hour in sorted(set(UPHILL_DEMAND_PROFILE) | set(MIDDLE_DEMAND_PROFILE))
}

# Output files for the 20-station nominal simulation.
OUTPUT_DIR = "results/big_simulation"
CSV_FILENAME = "big_fixed_hourly_station_results.csv"
METRICS_CSV_FILENAME = "big_fixed_performance_metrics_table.csv"
PLOT_FILENAME = "big_fixed_station_inventory.png"
COST_PLOT_FILENAME = "big_fixed_cost_comparison.png"
CONTROLLER_COST_PLOT_FILENAME = "big_fixed_cost_replicator_vs_centralized.png"

# Optional power-outage stress test (station indexes are zero-based).
STRESS_OUTAGE_HOUR = 7
STRESS_UNAVAILABLE_STATIONS = [0, 1, 2, 8, 12, 13]
STRESS_OUTPUT_DIR = "results/big_simulation_stress"

assert len(STATION_CAPACITY) == N_STATIONS
assert len(INITIAL_INVENTORY) == N_STATIONS
assert sum(INITIAL_INVENTORY) == 216
assert len(REFERENCE_INVENTORY_BY_HOUR) == HORIZON_HOURS
for _hour, _row in enumerate(REFERENCE_INVENTORY_BY_HOUR):
    assert len(_row) == N_STATIONS
    assert sum(_row) == sum(INITIAL_INVENTORY), f"Reference row {_hour} is not conserved"
    assert all(
        COMFORT_MIN_FRACTION * cap < value < COMFORT_MAX_FRACTION * cap
        for cap, value in zip(STATION_CAPACITY, _row)
    ), f"Reference row {_hour} leaves the comfort band"
for _hour in range(HORIZON_HOURS):
    _demand = (
        len(UPHILL_STATIONS) * UPHILL_DEMAND_PROFILE.get(_hour, 0)
        + len(MIDDLE_STATIONS) * MIDDLE_DEMAND_PROFILE.get(_hour, 0)
        + len(DOWNHILL_STATIONS) * DOWNHILL_DEMAND_PROFILE.get(_hour, 0)
    )
    assert _demand == 0, f"Demand does not balance at hour {_hour}: {_demand}"
