"""Physical model and deterministic scenario generation for the Bicing study."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray


FloatArray = NDArray[np.float64]
BoolArray = NDArray[np.bool_]


@dataclass(frozen=True)
class Config:
    n_stations: int = 20
    horizon: int = 24 #24 hours horizon
    sample_time_hours: float = 1.0
    truck_capacity: float = 20.0 # max of bikes that can be carried by the truck
    initial_truck_inventory: float = 10.0 #b(0)=10 for the initial truck inventory
    handling_limit: float = 45.0 # max of bikes that can be handled in one hour
    station_visit_limit: float = 10.0
    request_time_constant: float = 2.0 
    replicator_rounds: int = 100 #L
    replicator_step: float = 0.01 # step size h
    replicator_tolerance: float = 1e-4 # tolerance for the replicator dynamics
    seed: int = 42


@dataclass(frozen=True)
class Scenario:
    capacities: FloatArray
    references: FloatArray
    demand: FloatArray
    visit_limits: FloatArray
    active_stations: BoolArray
    initial_inventory: FloatArray
    blackout: bool = False


@dataclass(frozen=True)
class LocalRequests:
    request: FloatArray
    direction: FloatArray
    lower: FloatArray
    upper: FloatArray
    feasible: BoolArray

# Builds the 24h scenario with capacities, time-varying references, demand, visit limits, and active stations.
# Creates 10 uphill and 10 downhill stations with random integer capacities in [15, 30]
# Initial inventory starts around 76% capacity uphill and 24% downhill clipped to the [20%, 80%] comfort band... Gracia (=uphill) starts with more bikes in the morning and ends with fewer bikes in the evening. Diagonal (downhill) has less bikes in the morning but more in the afternoon.
# x_ref starts at 50% capacity and shifts over the day (higher uphill before 08:00 rush, inverted before 19:00) to anticipate commuter waves.
# Demand is modeled using two Gaussian-shaped commute waves (peaking at 08:00 and 19:00), normalized so net network demand is 0 every hour.
def generate_scenario(config: Config, blackout: bool = False) -> Scenario:
    """Generate common initial conditions and balanced, asymmetric commute demand."""
    rng = np.random.default_rng(config.seed)
    n = config.n_stations
    uphill_count = n // 2
    capacities = rng.integers(15, 31, size=n).astype(float)
    references = np.full((config.horizon + 1, n), 0.5, dtype=float)

    for hour in range(config.horizon + 1):
        morning = np.clip((9.0 - hour) / 3.0, 0.0, 1.0)
        evening = np.clip((hour - 15.0) / 4.0, 0.0, 1.0)
        references[hour, :uphill_count] += 0.24 * morning - 0.20 * evening
        references[hour, uphill_count:] -= 0.22 * morning - 0.22 * evening
    references = np.clip(references, 0.2, 0.8) * capacities[None, :]

    group_targets = np.full(n, 0.24, dtype=float)
    group_targets[:uphill_count] = 0.76
    initial_inventory = group_targets * capacities + rng.uniform(-0.02, 0.02, size=n) * capacities
    initial_inventory = np.clip(initial_inventory, 0.2 * capacities, 0.8 * capacities)

    demand = np.zeros((config.horizon, n), dtype=float)
    uphill_weights = rng.uniform(0.75, 1.25, size=uphill_count)
    downhill_weights = rng.uniform(0.75, 1.25, size=n - uphill_count)
    uphill_weights *= uphill_count / uphill_weights.sum()
    downhill_weights *= (n - uphill_count) / downhill_weights.sum()
    for hour in range(config.horizon):
        morning_wave = 1.6 * np.exp(-0.5 * ((hour - 8.0) / 1.35) ** 2)
        evening_wave = 0.78 * np.exp(-0.5 * ((hour - 19.0) / 1.6) ** 2)
        uphill_net = morning_wave - evening_wave
        downhill_net = -morning_wave + evening_wave
        demand[hour, :uphill_count] = uphill_net * uphill_weights
        demand[hour, uphill_count:] = downhill_net * downhill_weights

    visit_limits = np.full((config.horizon, n), config.station_visit_limit, dtype=float)
    active_stations = np.ones((config.horizon, n), dtype=bool)
    # if blackout = True, then the stations 1, 4, 7, 11, 14, and 17 are set to be inactive from hour 7 to hour 23. The demand from these stations is redistributed to the other active stations in the same group (uphill or downhill) to ensure that the total demand is still zero at each hour.
    if blackout:
        offline = np.array([1, 4, 7, uphill_count + 1, uphill_count + 4, uphill_count + 7])
        for hour in range(7, config.horizon):
            active_stations[hour, offline] = False
            visit_limits[hour, offline] = 0.0
            for station in offline:
                group_start = 0 if station < uphill_count else uphill_count
                group_stop = uphill_count if station < uphill_count else n
                receivers = np.arange(group_start, group_stop)
                receivers = receivers[active_stations[hour, receivers]]
                transferred_demand = demand[hour, station]
                demand[hour, station] = 0.0
                demand[hour, receivers] += transferred_demand / len(receivers)

    if not np.allclose(demand.sum(axis=1), 0.0, atol=1e-10):
        raise AssertionError("Generated demand must conserve bikes at every hour.")
    return Scenario(
        capacities=capacities,
        references=references,
        demand=demand,
        visit_limits=visit_limits,
        active_stations=active_stations,
        initial_inventory=initial_inventory,
        blackout=blackout,
    )

#runs inside each station
def make_local_requests(
    inventory: FloatArray,
    demand: FloatArray,
    next_reference: FloatArray,
    capacities: FloatArray,
    visit_limits: FloatArray,
    config: Config,
) -> LocalRequests:
    """Calculate signed station-local requests and comfort-band action bounds."""
    predicted = inventory - demand
    error = next_reference - predicted
    direction = np.sign(error)
    request = np.abs(error) / config.request_time_constant
    comfort_min = 0.2 * capacities
    comfort_max = 0.8 * capacities
    lower_u = np.maximum(-visit_limits, comfort_min - inventory + demand)
    upper_u = np.minimum(visit_limits, comfort_max - inventory + demand)
    lower = np.zeros_like(inventory)
    upper = np.zeros_like(inventory)

    delivery = direction > 0
    pickup = direction < 0
    lower[delivery] = np.maximum(0.0, lower_u[delivery])
    upper[delivery] = np.maximum(0.0, upper_u[delivery])
    lower[pickup] = np.maximum(0.0, -upper_u[pickup])
    upper[pickup] = np.maximum(0.0, -lower_u[pickup])

    feasible = lower <= upper + 1e-10
    lower[~feasible] = 0.0
    upper[~feasible] = 0.0
    request[visit_limits <= 0.0] = 0.0
    direction[visit_limits <= 0.0] = 0.0
    lower[visit_limits <= 0.0] = 0.0
    upper[visit_limits <= 0.0] = 0.0
    return LocalRequests(request, direction, lower, upper, feasible)

#simulation sanity check after every hour to guarantee that the inventory and truck levels are within physical bounds, and that the total number of bikes in the system is conserved.
def assert_physical_state(
    inventory: FloatArray,
    truck_inventory: float,
    capacities: FloatArray,
    total_fleet: float,
) -> None:
    tolerance = 1e-7
    if np.any(inventory < -tolerance) or np.any(inventory > capacities + tolerance):
        raise AssertionError("Station inventory left its physical capacity bounds.")
    if truck_inventory < -tolerance or truck_inventory > 20.0 + tolerance:
        raise AssertionError("Truck inventory left its capacity bounds.")
    if not np.isclose(inventory.sum() + truck_inventory, total_fleet, atol=1e-7):
        raise AssertionError("Fleet conservation was violated.")