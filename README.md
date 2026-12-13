# Bicing rebalancing — first Python implementation

This is a deliberately small first version of the project: **4 stations (2 uphill,
2 downhill), one truck, 24 hourly steps, and only two policies**:

1. `no_allocation`: the truck never moves.
2. `replicator`: the station requests are coordinated using the global replicator
   dynamics in the supplied project PDF.

## Run

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python simulation.py
```

The script creates `results/hourly_station_results.csv` and
`results/inventory_by_station_group.png`.

The 20-station simulation can be run separately:

```bash
python big_simulation.py
python big_simulation.py --stress-test
```

The stress-test command runs only the 07:00 power-outage scenario and writes
its results to `results/big_simulation_stress/`. Stations 1–3 (uphill), 9
(middle), and 13–14 (downhill) are unavailable from hour 7 onward. Demand from
unavailable stations is redistributed evenly among active stations in the same
group, preserving total demand balance.

## Where to change parameters

Edit `config.py`. It contains station count and grouping, station capacities and
initial inventories, truck capacity/inventory/handling limits, comfort-band
fractions, request time constant, replicator step size and iteration budget,
payoff weights, penalty parameters, and the hourly demand profiles.

The default demand profile is balanced hour by hour. Positive demand means
customer departures; negative demand means arrivals, following the PDF. The
explicit profile sends uphill demand out in the morning and downhill demand out
in the evening, with equal-and-opposite arrivals at the other two stations.
Station capacities are `[15, 30, 30, 15]` bikes. The numeric
`REFERENCE_INVENTORY_BY_HOUR` table in `config.py` gives each station's target
inventory for each hour: targets rise before expected departures and fall
before expected arrivals to leave capacity. Uphill/downhill stations are paired
by their order in the corresponding station lists. A requested trip is served
only when its origin has a bike and its destination has a free dock at the start
of the hour, before truck movement; refused trips are recorded as unmet demand.
If the no-allocation policy would violate a station's physical bounds under the
full scheduled demand, the no-allocation trajectory stops and the plot marks
that counterfactual point with an X. The replicator remains a separate full-day
trajectory.

## CSV layout

There is one row per `(policy, hour, station)`. Columns include reference,
scheduled, served, and unmet demand, start/end inventory, signed truck action
(positive = delivery, negative = pickup), truck inventory before/after,
request, station mismatch cost, and total hourly mismatch cost. The
`failure_inventory` column contains the infeasible no-allocation counterfactual
at the marked hour; the plot shows it with an X. Dashed station-colored lines
show each station's time-varying reference and are labeled by station in the
legend. The hourly total is repeated on each of the four station rows for
convenient filtering.

## Formula map

- Demand balance: PDF (3), enforced in `demand_at_hour`.
- Station dynamics: PDF (4), in `simulate_rule`.
- Signed action: PDF (2), in `simulate_rule`.
- Truck inventory: PDF (6), in `simulate_rule`.
- Comfort and visit bounds: PDF (13)–(17), in `local_allocation_bounds`.
- Request: PDF (19)–(22), in `replicator_allocate`.
- Truck penalty and marginal benefit: PDF (23), in `truck_penalty` and
  `replicator_allocate`.
- Virtual slack and average payoff: PDF (24)–(26), in `replicator_allocate`.
- Replicator update, box projection and capacity correction: PDF (27)–(29),
  in `replicator_allocate`.
- Mismatch objective: PDF (11), in `simulate_rule`.
- No-rebalancing baseline: PDF (31), in `simulate_rule`.

## Integer quantities and implementation notes

Bike counts, demand, references, inventory, truck actions, requests and final
allocations are integers. The replicator negotiation uses floating-point
intermediate allocations/payoffs because the PDF's differential/discrete
replicator update is numerical; the final physical allocation is rounded to
integer bike counts and then checked against the hard local, handling, and truck
inventory constraints.

If the integer lower bounds cannot fit the shared truck capacity or truck
inventory, the code issues no truck movement rather than publishing an
infeasible manifest. This is a safety response, not an additional allocation
policy. The current example profiles are designed to keep the no-allocation
physical station inventories within station capacities; if you change demand,
check physical feasibility as well.

## Scope of this first version

The four-station implementation intentionally does **not** implement multiple
trucks, route planning, or stochastic demand. The separate 20-station
simulation includes proportional and centralized controllers and an optional
power-outage stress test.
