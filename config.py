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
# REFERENCE_INVENTORY_BY_HOUR = [
#     [8, 15, 15, 8],   # 00
#     [8, 15, 15, 8],   # 01
#     [8, 15, 15, 8],   # 02
#     [8, 15, 15, 8],   # 03
#     [8, 15, 15, 8],   # 04
#     [8, 15, 15, 8],   # 05
#     [12, 24, 6, 3],   # 06: prepare for morning uphill departures
#     [12, 24, 6, 3],   # 07
#     [12, 24, 6, 3],   # 08
#     [12, 24, 6, 3],   # 09
#     [12, 24, 6, 3],   # 10
#     [8, 15, 15, 8],   # 11
#     [8, 15, 15, 8],   # 12
#     [8, 15, 15, 8],   # 13
#     [8, 15, 15, 8],   # 14
#     [8, 15, 15, 8],   # 15
#     [3, 6, 24, 12],   # 16: prepare for evening downhill departures
#     [3, 6, 24, 12],   # 17
#     [3, 6, 24, 12],   # 18
#     [3, 6, 24, 12],   # 19
#     [3, 6, 24, 12],   # 20
#     [8, 15, 15, 8],   # 21
#     [8, 15, 15, 8],   # 22
#     [8, 15, 15, 8],   # 23
# ]
# Rows are hours 0..23; sum per row is 45-46 bikes (leaves ~10-11 bikes on truck).
REFERENCE_INVENTORY_BY_HOUR = [
    [8, 15, 15, 8],   # 00: off-peak balanced
    [8, 15, 15, 8],   # 01
    [8, 15, 15, 8],   # 02
    [8, 15, 15, 8],   # 03
    [8, 15, 15, 8],   # 04
    [10, 20, 10, 5],  # 05: ramp up uphill 2h before 07:00 peak
    [12, 24, 6, 3],   # 06: uphill near 0.8*C_i, downhill near 0.2*C_i
    [12, 24, 6, 3],   # 07: morning uphill peak (7-10 am)
    [12, 24, 6, 3],   # 08
    [12, 24, 6, 3],   # 09
    [10, 20, 10, 5],  # 10: ease back toward midday balance
    [8, 15, 15, 8],   # 11: midday off-peak
    [8, 15, 15, 8],   # 12
    [8, 15, 15, 8],   # 13
    [8, 15, 15, 8],   # 14
    [5, 10, 20, 10],  # 15: ramp up downhill 2h before 17:00 peak
    [3, 6, 24, 12],   # 16: downhill near 0.8*C_i, uphill near 0.2*C_i
    [3, 6, 24, 12],   # 17: evening downhill peak (17-19 pm)
    [3, 6, 24, 12],   # 18
    [5, 10, 20, 10],  # 19: ease back toward night balance
    [8, 15, 15, 8],   # 20: evening off-peak
    [8, 15, 15, 8],   # 21
    [8, 15, 15, 8],   # 22
    [8, 15, 15, 8],   # 23
]

# Truck parameters (bikes)
TRUCK_CAPACITY = 20                 # M
INITIAL_TRUCK_INVENTORY = 10        # b(0)
# HOURLY_HANDLING_CAPACITY = 12       # P
HOURLY_HANDLING_CAPACITY = 16           # P (up to 8 pickups + 8 deliveries/h)
# PER_STATION_VISIT_LIMIT = [6, 6, 6, 6]  # q_i
PER_STATION_VISIT_LIMIT = [6, 8, 8, 6]  # q_i

# Request / replicator parameters
# REQUEST_TIME_CONSTANT = 2.0         # tau in r_i = |e_i| / tau
REQUEST_TIME_CONSTANT = 1.5         # tau in r_i = |e_i| / tau
# tau is the correction horizon where a smaller tau means faster correction and more aggressive truck dispatching per station.
# tau =1 means the station asks to fix 100% its gap in one hour
#tau = 2 means the station asks to fix 50% its gap in one hour

# both replicator values are defined through the sweep tests scripts
REPLICATOR_STEP_SIZE = 0.02          # h.. step size and learning rate in replicator dynamics
REPLICATOR_ROUNDS = 70          # L
REPLICATOR_TOLERANCE = 1e-4          # Nash gap stopping tolerance

ALLOCATION_WEIGHT = [1.0, 1.0, 1.0, 1.0]  # w_i
TRUCK_PENALTY_MU = 2.0               # mu_b
TRUCK_PENALTY_EPSILON = 2.0          # epsilon_b
TRUCK_WARNING_LOWER = 3.0            # b_L
TRUCK_WARNING_UPPER = 17.0           # b_U

# Integer physical quantities are rounded to nearest integer (half up).
# Demand is deliberately balanced at every hour: sum_i D_i(k) = 0.
# Positive demand = net customer departures; negative = net arrivals.
# Values are per station and indexed by hour 0..23. These profiles can be edited freely.
# UPHILL_DEMAND_PROFILE = {
#     7: 8, 8: 12, 9: 15, 10: 8,
#     17: -8, 18: -12, 19: -15, 20: -8,
# }
# DOWNHILL_DEMAND_PROFILE = {
#     7: -8, 8: -12, 9: -15, 10: -8,
#     17: 8, 18: 12, 19: 15, 20: 8,
# }

# Balanced demand (sum_i D_i(k) = 0 every hour):
# Peak uphill departures: 7-10 am; Peak downhill departures: 17-19 pm;
# Smaller off-peak commuter/leisure flows during other active hours.
UPHILL_DEMAND_PROFILE = {
    6: 1,
    7: 4, 8: 6, 9: 6, 10: 4,
    11: 2, 12: 1, 13: -1, 14: -1, 15: -1, 16: -2,
    17: -5, 18: -6, 19: -5,
    20: -2, 21: -1,
}
DOWNHILL_DEMAND_PROFILE = {
    hour: -val for hour, val in UPHILL_DEMAND_PROFILE.items()
}

OUTPUT_DIR = "results"
CSV_FILENAME = "fixed_hourly_station_results.csv"
METRICS_CSV_FILENAME = "fixed_performance_metrics_table.csv"
PLOT_FILENAME = "fixed_station_inventory.png"  
COST_PLOT_FILENAME = "fixed_cost_comparison.png"
CONTROLLER_COST_PLOT_FILENAME = "fixed_cost_replicator_vs_centralized.png"