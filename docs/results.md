# Benchmark results

Synthetic data only. Stores are generated with `routeopt.instance.generate(n, seed=n)`; km = haversine x 1.3 winding factor, minutes = km at 35 km/h.

Fleet: capacity 60 units, shift limit 8 h, 10 min service per store, 0 min reload between trips, unlimited trucks. Every plan below passed the feasibility checker.

GA: 30 individuals, 150 generations, seed 1. ALNS: 3000 iterations, seed 1. Gap is total km vs the best method on that instance. Runtime is wall-clock on one laptop core and will differ on your machine; all other columns are deterministic.

Reproduce: `python -m routeopt benchmark --out docs/results.md`

### 30 stores (seed 30)

| Method | Total km | Total hours | Trucks | Trips | Runtime (s) | Gap vs best |
|---|---:|---:|---:|---:|---:|---:|
| Farthest-first, one trip per truck | 609.3 | 22.4 | 4 | 4 | 0.00 | 26.0% |
| Farthest-first + secondary trips | 619.5 | 22.7 | 3 | 5 | 0.00 | 28.1% |
| Farthest-first + local search | 552.3 | 20.8 | 4 | 4 | 0.00 | 14.2% |
| Clarke-Wright savings | 498.4 | 19.2 | 4 | 4 | 0.00 | 3.1% |
| Savings + local search | 483.5 | 18.8 | 4 | 4 | 0.00 | 0.0% |
| Genetic algorithm (split + education) | 483.5 | 18.8 | 4 | 4 | 1.45 | 0.0% |
| ALNS | 483.5 | 18.8 | 4 | 4 | 0.40 | 0.0% |

### 80 stores (seed 80)

| Method | Total km | Total hours | Trucks | Trips | Runtime (s) | Gap vs best |
|---|---:|---:|---:|---:|---:|---:|
| Farthest-first, one trip per truck | 1219.8 | 48.2 | 11 | 11 | 0.00 | 15.8% |
| Farthest-first + secondary trips | 1432.2 | 54.3 | 7 | 12 | 0.00 | 35.9% |
| Farthest-first + local search | 1125.9 | 45.5 | 7 | 10 | 0.02 | 6.9% |
| Clarke-Wright savings | 1067.9 | 43.8 | 7 | 10 | 0.00 | 1.4% |
| Savings + local search | 1063.0 | 43.7 | 7 | 10 | 0.01 | 0.9% |
| Genetic algorithm (split + education) | 1053.6 | 43.4 | 7 | 10 | 7.35 | 0.0% |
| ALNS | 1060.2 | 43.6 | 6 | 10 | 2.69 | 0.6% |

### 150 stores (seed 150)

| Method | Total km | Total hours | Trucks | Trips | Runtime (s) | Gap vs best |
|---|---:|---:|---:|---:|---:|---:|
| Farthest-first, one trip per truck | 2095.0 | 84.9 | 19 | 19 | 0.00 | 21.7% |
| Farthest-first + secondary trips | 2265.1 | 89.7 | 12 | 23 | 0.00 | 31.6% |
| Farthest-first + local search | 1866.0 | 78.3 | 13 | 18 | 0.05 | 8.4% |
| Clarke-Wright savings | 1821.5 | 77.0 | 12 | 18 | 0.02 | 5.8% |
| Savings + local search | 1780.4 | 75.9 | 12 | 18 | 0.04 | 3.5% |
| Genetic algorithm (split + education) | 1737.4 | 74.6 | 11 | 18 | 21.33 | 1.0% |
| ALNS | 1720.9 | 74.2 | 11 | 18 | 8.30 | 0.0% |

## Scenario: 80 stores, delivery slots and two truck sizes

Same stores as the 80-store table, from `generate(80, seed=80, windows=0.4)`: 40% of the stores have a 2-4 h morning or afternoon slot, the rest take deliveries any time the warehouse is open (0-8 h). Trucks: small (40 units, at most 6, fixed 0, 0.8 per km), large (80 units, unlimited, fixed 50, 1.2 per km). Shift limit 8 h, 10 min per store, 20 min reload. Cost = fixed cost per truck + km x that truck's rate. Every plan passed the checker (windows, counts, capacity per type, shift).

The trip-level solvers minimise trip cost (km x the rate of the smallest truck that fits); fixed costs and waiting are only seen when trips are packed onto trucks. Gap is cost vs the cheapest method.

| Method | Cost | Total km | Total hours | Waiting (h) | Trucks | Trips | Runtime (s) | Gap vs best |
|---|---:|---:|---:|---:|---|---:|---:|---:|
| Farthest-first, one trip per truck | 1796.8 | 1252.5 | 57.4 | 8.2 | 3 small + 8 large | 11 | 0.00 | 39.0% |
| Farthest-first + secondary trips | 1871.5 | 1489.1 | 62.5 | 4.9 | 4 small + 6 large | 15 | 0.00 | 44.8% |
| Farthest-first + local search | 1445.7 | 1155.3 | 54.5 | 7.5 | 4 small + 5 large | 11 | 0.02 | 11.8% |
| Clarke-Wright savings | 1433.9 | 1030.7 | 54.9 | 12.1 | 3 small + 7 large | 10 | 0.00 | 10.9% |
| Savings + local search | 1361.7 | 1032.7 | 54.8 | 12.0 | 4 small + 6 large | 10 | 0.01 | 5.3% |
| Genetic algorithm (split + education) | 1301.3 | 1050.9 | 48.2 | 4.5 | 4 small + 5 large | 10 | 14.49 | 0.6% |
| ALNS | 1292.9 | 1035.6 | 49.9 | 6.7 | 4 small + 5 large | 10 | 8.82 | 0.0% |
