# Large-Scale Non-Centralized Bicing Rebalancing

Reproducible 24-hour simulation of 20 Barcelona stations (10 uphill and 10 downhill), with hourly customer demand, a capacity-limited redistribution truck, four controller baselines, a station blackout, and a communication-round sweep.

## Setup and run

Use Python 3.10 or newer:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
python3 main.py
```

The fixed seed is 42. The run writes comparison CSVs and Markdown to `results/`, and four PNG figures to `results/figures/`.

## Model and implementation

- `src/model.py` defines station and truck parameters, reference trajectories, balanced commute demand, blackout redistribution, local requests, and physical invariants.
- `src/controllers.py` implements the replicator allocator with a virtual slack strategy, proportional fallback, the safety gatekeeper, and a per-hour SLSQP convex QP.
- `src/metrics.py` runs the hourly state equations and calculates daily objective, station-hour counts, communication, convergence, truck utilization, and gatekeeper metrics.
- `src/plotting.py` generates the publication-ready PNGs; `main.py` runs all experiments and prints the tables.

The requested action bounds target the comfort band. A physically feasible truck state can still conflict with mandatory comfort-band lower bounds; when the QP cannot find an admissible point, the centralized controller uses the proportional feasible-action fallback and records the solver failure. Distributed allocations are independently checked by `is_admissible`; a failed check activates the same proportional allocator. Fleet conservation and physical station/truck bounds are asserted at every simulated hour.

Demand is generated in equal-and-opposite elevation groups, so total customer demand sums to zero each hour. In the blackout case, six stations go offline from 07:00, and their demand is reassigned equally among the remaining active stations in the same elevation group.

# Methods tested:
* No Rebalancing (Baseline 1 - Floor): The truck is turned off ($p_i = 0$). Shows how quickly uphill stations empty and downhill ones overflow if nobody intervenes.
* Proportional Allocation (Baseline 2 - Simple Heuristic): Clips requests to safe bounds and cuts everyone by the exact same percentage whenever the truck is overbooked, ignoring station urgency.
* Centralized Optimum (Baseline 3 - Theoretical Ceiling): An all-knowing solver (SLSQP) that sees every station's private data and computes the mathematically best possible cost.
* Distributed Replicator (OUR METHOD): aggregative game-theory controller where stations keep their states private, negotiate shares of $P$ via the broadcast average $\bar{f}$, and pass through the is_admissible safety check.

# Results // interpretation figures

## 1. Nominal Station Inventory Trajectories (`nominal_inventories.png`)

 * **Left & Center panels (Uphill Station 1 & Downhill Station 1):** All four curves stay inside the shaded green comfort band $[0.2C_i, 0.8C_i]$ throughout the 24-hour simulation. In the morning (around 06:00–15:00), all active rebalancing methods follow the dashed target reference closely. 
   * after 16:00, **Centralized Optimum** keeps tracking the evening reference shift (dropping uphill inventory toward its lower target and filling downhill inventory toward its higher target), whereas **Distributed Replicator** and **Proportional Allocation** flatten out and fail to move bikes downhill for the evening wave.
* **Right plot (Fleet mean per station):** The average number of bikes per station across the entire 20-station network remains completely flat for **No Rebalancing** and tracks the network-wide target mean smoothly for all active controllers.
* **Conclusion:**
  * Fleet conservation holds across the entire simulation—no bikes are created or lost, only redistributed between stations and the truck.
  * Because the morning and evening demand amplitudes in this scenario are relatively moderate compared to the width of the comfort band, even **No Rebalancing** avoids pushing stations outside $[0.2C_i, 0.8C_i]$.
  * The divergence after 16:00 shows a key limitation of the heuristic and distributed allocators when the truck's onboard rack runs out of bikes (explored further in Figure 2).

--------------------------------------------------------

## 2. Hourly Mismatch Cost and Truck Inventory (`truck_and_cost.png`)

* **Top plot (Hourly mismatch cost):** **Centralized Optimum** keeps the hourly request mismatch cost near zero ($J(p(k)) \approx 0$) for the entire day. In contrast, **No Rebalancing** spikes during the morning commute (07:00–09:00) and climbs steeply after 16:00 up to $\sim 390\text{ bikes}^2$. **Proportional Allocation** and **Distributed Replicator** stay low until 15:00, after which their costs rise steadily to $\sim 260$ and $\sim 290\text{ bikes}^2$, respectively.
* **Bottom panel (Truck onboard inventory):** Starting from $b(0) = 10$ bikes, **Centralized Optimum** smoothly depletes its onboard rack down to $0$ bikes by hour 17 and stays at $0$ afterward. **Distributed Replicator** follows a similar downward trend with small pickup/delivery oscillations between hours 8 and 15 before also hitting $0$ bikes at hour 16.
* **Conclusioj:**
  * Once the truck's onboard inventory hits $b(k) = 0$ at hour 16–17, the truck has no spare bikes left to deliver on its own—it can only drop off bikes if it simultaneously picks up bikes from other stations during the same hour.
  * **Centralized Optimum** knows the global network state, so it pairs pickups and deliveries simultaneously even when $b(k) = 0$, keeping cost near zero. On the other hand, **Proportional Allocation** and the `is_admissible` fallback scale down total net deliveries when $b(k) = 0$, which ends up stalling rebalancing during the evening rush.

---------------------------------

## 3. Blackout Stress Test: Before and After 07:00 (`blackout_stress_test.png`)

* **Left fig (Daily objective cost):** Turning off 6 of the 20 stations at 07:00 increases the cost slightly for **Centralized Optimum** ($9 \to 13$) and **Proportional Allocation** ($1396 \to 1471$). Interestingly, the daily cost drops for **No Rebalancing** ($2439 \to 1283$) and **Distributed Replicator** ($1816 \to 1612$).
* **Right panel (Comfort-band violations):** **No Rebalancing**, **Proportional Allocation**, and **Centralized Optimum** record $0$ comfort-band violations in both scenarios, while **Distributed Replicator** records just $1$ station-hour outside the comfort band during the blackout.
* **Conclus:**
  * Even when 30% of the stations suddenly go offline and their rider demand spills onto neighboring stations, the network maintains physical feasibility and keeps comfort-band violations near zero without needing a centralized supervisor.
  * The apparent drop in `J_daily` for **No Rebalancing** during the blackout happens because offline stations have their control requests zeroed out ($r_i = 0$), removing 6 squared-error terms from the daily sum $\sum (p_i - r_i)^2$. For **Distributed Replicator**, the blackout reduces the active station pool, allowing faster convergence within the round budget and slightly lowering mismatch cost compared to the nominal run.

----------------------------------

## 4. Communication-Round Budget Trade-Off (`comm_budget_tradeoff.png`)

* **Middle fig (Average Nash gap):** Increasing the communication budget from $L = 5 \to 20 \to 100$ rounds (which scales transmitted data from $\sim 200$ to $\sim 4100\text{ scalars/h}$) monotonically reduces the average Nash gap from $\sim 2.8\text{–}3.0$ bikes down to $\sim 0.5\text{–}0.7$ bikes in both scenarios.
* **Top & Bottom figs (Daily cost and Fallback rate):**
    * In the **Blackout** scenario, increasing $L$ to $100$ reduces daily cost from $2045$ ($L=5$) down to $1612$ ($L=100$).
    * In the **Nominal** scenario, however, `J_daily` rises from $1275$ ($L=5$) to $1816$ ($L=100$) even as the fallback rate drops from $0.625$ to $0.375$.
* **Conclusion:**
  * The middle panel confirms that the replicator negotiation loop converges toward a Nash equilibrium as more communication rounds $L$ are allowed.
  * The counter-intuitive rise in nominal daily cost at $L=100$ reveals an important interaction between the game allocator and the safety filter: because the replicator dynamics negotiates over *unclipped* requests $r_i$ without knowing individual station bounds $[l_i, h_i]$, stopping early at $L=5$ triggers the **Proportional Allocation** fallback $62.5\%$ of the time (which happens to achieve a lower cost of $1396$). Letting the unclipped replicator run to $L=100$ passes `is_admissible` more often ($62.5\%$ pass rate) but converges to an allocation that is slightly less aligned with the truck's onboard inventory limits than the proportional heuristic.







# Future implementations
Demand Forecast Error (Uncertainty Stress Test):
Right now, stations know the exact future rider demand $D_i(k)$ with zero error. Split demand into forecast_demand (used by make_local_requests to plan moves) and actual_demand = forecast_demand + noise (used to update $x_i(k+1)$, with noise -= noise.mean() each hour so total fleet bikes remain conserved). Comparing nominal vs. noisy demand shows how robust the replicator loop is when commuter surges deviate from predictions.

Asymmetric Uphill-Only Blackout vs. Symmetric Blackout: current blackout disables 3 uphill and 3 downhill stations symmetrically. Testing a concentrated blackout where 5 uphill Gràcia stations go offline right at 07:00 forces all morning commuter departures onto the remaining 5 uphill stations—creating severe local congestion that tests whether the replicator automatically shifts truck priority to the overloaded survivors.

Event-Triggered Aggregator Broadcasts (Direct Link to [R13]) vs periodic broadcast
In replicator_allocation, have the aggregator hold its last broadcast $\bar{f}_{\text{held}}$ constant and skip broadcasting whenever $\vert{}\bar{f}^{(t)} - \bar{f}_{\text{held}}\vert{} < \epsilon$ (e.g., $\epsilon = 0.05$). 

