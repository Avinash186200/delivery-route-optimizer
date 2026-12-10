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
