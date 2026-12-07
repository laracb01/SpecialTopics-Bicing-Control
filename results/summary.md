# Bicing Rebalancing Simulation Results

## Daily comparison

| scenario | method | rounds | J daily | optimality gap percent | H empty | H full | H comfort | average nash gap | mean iterations | negotiation seconds | scalars exchanged per hour | admissibility pass rate | fallback count | truck utilization | central solver failures |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Nominal | No Rebalancing | - | 2438.861805 | 27656.888457 | 0 | 0 | 0 | 0.0 | 0.0 | 0.0 | 0.0 | 1.0 | 0 | 0.0 | 0 |
| Nominal | Proportional Allocation | - | 1395.671589 | 15784.254101 | 0 | 0 | 0 | 0.0 | 0.0 | 0.0 | 0.0 | 1.0 | 0 | 0.085242 | 0 |
| Nominal | Distributed Replicator | 100 | 1815.926333 | 20567.208189 | 0 | 0 | 0 | 0.717856 | 100.0 | 0.025056 | 4100.0 | 0.625 | 9 | 0.355299 | 0 |
| Nominal | Centralized Optimum | - | 8.78651 | 0.0 | 0 | 0 | 0 | 0.0 | 0.0 | 0.0 | 0.0 | 1.0 | 0 | 0.211079 | 0 |
| Blackout | No Rebalancing | - | 1282.886324 | 9573.225965 | 0 | 0 | 0 | 0.0 | 0.0 | 0.0 | 0.0 | 1.0 | 0 | 0.0 | 0 |
| Blackout | Proportional Allocation | - | 1471.464807 | 10995.146399 | 0 | 0 | 0 | 0.0 | 0.0 | 0.0 | 0.0 | 1.0 | 0 | 0.071452 | 0 |
| Blackout | Distributed Replicator | 100 | 1611.913542 | 12054.158664 | 0 | 0 | 1 | 0.529538 | 100.0 | 0.025438 | 3250.0 | 0.416667 | 14 | 0.221511 | 0 |
| Blackout | Centralized Optimum | - | 13.262239 | 0.0 | 0 | 0 | 0 | 0.0 | 0.0 | 0.0 | 0.0 | 1.0 | 0 | 0.179834 | 0 |

## Communication budget sweep

| scenario | rounds | J daily | optimality gap percent | average nash gap | admissibility pass rate | fallback count | fallback rate | scalars exchanged per hour | mean iterations | negotiation seconds |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Nominal | 5 | 1279.920673 | 14466.88332 | 2.758198 | 0.375 | 15 | 0.625 | 205.0 | 5.0 | 0.001754 |
| Nominal | 20 | 1388.195671 | 15699.170061 | 2.322055 | 0.458333 | 13 | 0.541667 | 820.0 | 20.0 | 0.005474 |
| Nominal | 100 | 1815.926333 | 20567.208189 | 0.717856 | 0.625 | 9 | 0.375 | 4100.0 | 100.0 | 0.025168 |
| Blackout | 5 | 2048.995093 | 15349.843193 | 2.947576 | 0.583333 | 10 | 0.416667 | 162.5 | 5.0 | 0.001782 |
| Blackout | 20 | 2477.332305 | 18579.593606 | 2.382326 | 0.625 | 9 | 0.375 | 650.0 | 20.0 | 0.005454 |
| Blackout | 100 | 1611.913542 | 12054.158664 | 0.529538 | 0.416667 | 14 | 0.583333 | 3250.0 | 100.0 | 0.025033 |
