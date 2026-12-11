"""All simulation parameters live here; edit this file to scale/change scenarios."""

# Network
N_STATIONS = 4
UPHILL_STATIONS = [0, 1]
DOWNHILL_STATIONS = [2, 3]
HORIZON_HOURS = 24
DT_HOURS = 1

# Station physical parameters (bikes)
STATION_CAPACITY = [15, 30, 30, 15]
INITIAL_INVENTORY = [8, 15, 15, 8]
COMFORT_MIN_FRACTION = 0.20
COMFORT_MAX_FRACTION = 0.80
# Rows are hours 0..23; columns are stations 1..4.
# Targets rise before expected departures and fall before expected arrivals.
REFERENCE_INVENTORY_BY_HOUR = [
    [8, 15, 15, 8],   # 00
    [8, 15, 15, 8],   # 01
    [8, 15, 15, 8],   # 02
    [8, 15, 15, 8],   # 03
    [8, 15, 15, 8],   # 04
    [8, 15, 15, 8],   # 05
    [12, 24, 6, 3],   # 06: prepare for morning uphill departures
    [12, 24, 6, 3],   # 07
    [12, 24, 6, 3],   # 08
    [12, 24, 6, 3],   # 09
    [12, 24, 6, 3],   # 10
    [8, 15, 15, 8],   # 11
    [8, 15, 15, 8],   # 12
    [8, 15, 15, 8],   # 13
    [8, 15, 15, 8],   # 14
    [8, 15, 15, 8],   # 15
    [3, 6, 24, 12],   # 16: prepare for evening downhill departures
    [3, 6, 24, 12],   # 17
    [3, 6, 24, 12],   # 18
    [3, 6, 24, 12],   # 19
    [3, 6, 24, 12],   # 20
    [8, 15, 15, 8],   # 21
    [8, 15, 15, 8],   # 22
    [8, 15, 15, 8],   # 23
]

# Truck parameters (bikes)
TRUCK_CAPACITY = 20                 # M
INITIAL_TRUCK_INVENTORY = 10        # b(0)
HOURLY_HANDLING_CAPACITY = 12       # P
PER_STATION_VISIT_LIMIT = [6, 6, 6, 6]  # q_i

# Request / replicator parameters
REQUEST_TIME_CONSTANT = 2.0         # tau in r_i = |e_i| / tau
REPLICATOR_STEP_SIZE = 0.02          # h
REPLICATOR_ROUNDS = 300              # L
ALLOCATION_WEIGHT = [1.0, 1.0, 1.0, 1.0]  # w_i
TRUCK_PENALTY_MU = 2.0               # mu_b
TRUCK_PENALTY_EPSILON = 2.0          # epsilon_b
TRUCK_WARNING_LOWER = 3.0            # b_L
TRUCK_WARNING_UPPER = 17.0           # b_U

# Integer physical quantities are rounded to nearest integer (half up).
# Demand is deliberately balanced at every hour: sum_i D_i(k) = 0.
# Positive demand = net customer departures; negative = net arrivals.
# Values are per station and indexed by hour 0..23. These profiles can be edited freely.
UPHILL_DEMAND_PROFILE = {
    7: 8, 8: 12, 9: 15, 10: 8,
    17: -8, 18: -12, 19: -15, 20: -8,
}
DOWNHILL_DEMAND_PROFILE = {
    7: -8, 8: -12, 9: -15, 10: -8,
    17: 8, 18: 12, 19: 15, 20: 8,
}

OUTPUT_DIR = "results"
CSV_FILENAME = "hourly_station_results.csv"
PLOT_FILENAME = "inventory_by_station_group.png"
