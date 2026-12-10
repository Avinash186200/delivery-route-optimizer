# Changelog

## 1.0.0 - 2026-12-10

- Synthetic instance generator: seeded store coordinates and demands around one
  warehouse; km and minute matrices from haversine x winding factor and an average
  speed; optional asymmetric times; JSON load and save.
- Farthest-first sweep with nearest-neighbour trips and secondary (multi-trip)
  routes per truck, plus a cluster profile that shows the outside-in pattern.
- Clarke-Wright savings baseline.
- Local search: 2-opt, Or-opt, relocate, swap.
- Genetic algorithm on giant tours with an optimal split, OX crossover, swap and
  inversion mutation, tournament selection, elitism, farthest-first seeding and an
  optional local-search education step.
- ALNS with random, worst and related removal, greedy and regret-2 repair,
  simulated-annealing acceptance and adaptive operator weights.
- Feasibility checker (capacity, shift hours, every store exactly once, fleet size)
  and cost report.
- Benchmark on 30, 80 and 150 stores with results in `docs/results.md` and optional
  route plots.
- CLI (`python -m routeopt`), pytest suite, CI on Python 3.10-3.12.
