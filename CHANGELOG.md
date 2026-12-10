# Changelog

## 1.1.0 - 2026-12-10

- Time windows: optional `Instance.windows` with (earliest, latest) service start per
  store and the warehouse's opening hours. Early trucks wait; late service and late
  returns are infeasible; waiting counts as shift time. One simulator
  (`evaluate.simulate`) does all the timing. Saved as an optional `windows` key in the
  instance JSON; older files still load.
- `generate(..., windows=0.4)` gives that share of stores a 2-4 h morning or afternoon
  slot, from a separate random generator so the stores themselves do not change.
- Mixed truck sizes: `TruckType` (capacity, count, fixed cost, cost per km) and
  `Fleet.types`. `trip_cost` prices a trip at the rate of the smallest type that can
  carry it; `assign_types` gives every truck a type within the counts.
- Every solver supports both: the sweep checks windows at real arrival times; savings,
  local search, the GA split and ALNS build trips that fit on their own and optimise
  trip cost when per-km rates differ; packing simulates each truck's day.
- The checker reports late stores, late returns, waiting, loads over a truck's type
  and per-type count overruns. The report gains cost and trucks per type.
- CLI: `--windows` for generate and solve, `--truck-types` for solve, check and
  benchmark. The benchmark adds an 80-store scenario with slots and two truck sizes
  (`--no-scenario` skips it) and writes its file with LF line endings.
- No change without windows or truck types: the 1.0.0 benchmark rows reproduce exactly
  and are pinned in tests.
- Fix: ALNS re-inserts the stores of any trip that a removal step leaves over the shift
  limit. This can only happen when travel times break the triangle rule (a detour is
  quicker than the direct road), so on such hand-made matrices ALNS can now differ from
  1.0.0, which could return an infeasible plan there. Generated instances are unaffected.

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
