# Method notes

These notes go one level deeper than the README. The key behaviours have tests, named
inline. Parameter values (temperatures, scores, probabilities) are the defaults in the code.

## 1. Data model

- Node 0 is the warehouse. Nodes 1..n are stores. Each store has a demand (units).
- `dist[i][j]` is road km, `time[i][j]` is drive minutes, for every ordered pair.
- A **trip** is warehouse -> stores -> warehouse. A **truck** does one or more trips in one shift.
- Rules:
  - a trip's load must be within truck capacity;
  - a truck's shift must be within the hours limit. Shift = drive minutes + service minutes per store, summed over its trips, plus an optional reload stop between trips;
  - every store is served exactly once.
- Objective: total km. Trucks, trips and hours are reported next to it.

### Where the matrices come from

In real use I queried a maps distance-matrix service once for every pair (warehouse to
every store, store to every store) and cached the result. That is the expensive part,
and it only changes when stores open or close.

This repo ships no API code. It builds the same two matrices from synthetic
coordinates, so everything runs offline and is reproducible:

```
km(i, j)      = haversine(i, j) * 1.3        # roads wind; 1.3 is a common rule of thumb
minutes(i, j) = km(i, j) / 35 km/h * 60
```

`generate(..., asymmetric=0.15)` gives each direction its own random time factor
(85%-115%), which mimics one-way streets. Km stay symmetric. All solvers and checks
use the real direction of travel, so they work on asymmetric times. Tests cover both.

To use real data, write a JSON file with `demand`, `dist_km` and `time_min` and pass it
with `--instance`.

## 2. Farthest-first sweep (the original method)

Hand trace on the tiny 6-store instance in `routeopt/instance.py`
(capacity 10, 2.5 h shift, 5 min per store; minutes = 2 x km):

| Step | Decision | Load | Minutes used |
|---|---|---:|---:|
| Truck 1 | farthest store from W is 5 (30 km) | 6 | 65 |
| | nearest to 5 is 3, but 6 + 5 = 11 > 10, stop and go home | 6 | 125 |
| | secondary trip? nearest to W is 4: 125 + 41 > 150, no | | |
| Truck 2 | farthest unserved is 3 (25 km) | 5 | 55 |
| | nearest to 3 is 2: fits | 8 | 80 |
| | nearest to 2 is 1: 8 + 4 = 12 > 10, stop and go home | 8 | 116 |
| | secondary trip? 116 + 41 > 150, no | | |
| Truck 3 | farthest unserved is 6 (22 km), then 4, then 1 | 10 | 129 |

Result `[[5]], [[3, 2]], [[6, 4, 1]]`, checked in `test_tiny_matches_hand_trace`.

With a long 8 h shift the same instance needs one truck that does three trips:
`[[5], [4, 1, 2], [6, 3]]` (`test_secondary_trips_on_same_truck`). The first trip is
the far one. The truck fills up on capacity with most of its shift left, so it comes
back, reloads, and starts again from the store nearest the warehouse.

**Strict vs relaxed.** As described, a trip ends at the first nearest store that does
not fit. `strict=False` skips that store and tries the next-nearest one that does fit.

## 3. Split: from a giant tour to trips

A giant tour is all stores in one order, no warehouse visits. Split finds the best
way to cut it into consecutive trips. Build a DAG with nodes 0..n; arc i -> j means
one trip serving tour positions i..j-1, with weight equal to that trip's km, allowed
only if it fits capacity and the shift. The shortest path 0 -> n is the best cut.
Cost is O(n x L), where L is the most stores a trip can hold.

`test_split_is_optimal_for_the_tour` compares it with brute force over all 2^(n-1)
cuts.

Split works trip by trip. Pairing trips into truck shifts is a second step: a
first-fit-decreasing bin packing on trip minutes (`evaluate.pack_trips`).

## 4. Genetic algorithm

- Chromosome: giant tour. Fitness: split km.
- Population 30. The first individual is the farthest-first plan written as a giant
  tour; the rest are random. Duplicates are rejected.
- Tournament selection (size 3), order crossover (OX), then with probability 0.3
  a swap or inversion mutation. Two elites survive each generation, so the best
  km never gets worse (tested).
- Education: with probability 0.1 a child's trips go through local search, and the
  improved trips are written back into the chromosome. This is what makes it a
  memetic algorithm. Prins (2004) uses local search in the same place.

## 5. ALNS

- Start: the farthest-first trips.
- Each iteration removes 10%-30% of stores (at most 40) and reinserts them.
- Destroy: random, worst (largest km saved by removal, randomised), related/Shaw
  (relatedness = normalised km between stores + normalised demand difference).
- Repair: greedy (cheapest insertion first) and regret-2 (store with the largest gap
  between its best and second-best trip first; opening a new trip counts as an option).
- Acceptance: simulated annealing. Start temperature accepts a 5% worse solution
  with probability 0.5; it cools geometrically to 0.1% of that by the last iteration.
- Adaptive weights: scores 33 / 9 / 13 for new best / better than current / accepted
  worse; every 100 iterations, weight = 0.9 x weight + 0.1 x average score.
- At the end, local search polishes the best solution.

## 6. Local search

2-opt and Or-opt inside a trip; relocate and swap between trips. First improvement,
repeated until nothing helps. Every move is checked for capacity and the shift limit.

## References

- G. Clarke and J. W. Wright (1964). Scheduling of vehicles from a central depot to a number of delivery points. *Operations Research* 12(4).
- C. Prins (2004). A simple and effective evolutionary algorithm for the vehicle routing problem. *Computers & Operations Research* 31(12).
- S. Ropke and D. Pisinger (2006). An adaptive large neighborhood search heuristic for the pickup and delivery problem with time windows. *Transportation Science* 40(4).
- P. Shaw (1998). Using constraint programming and local search methods to solve vehicle routing problems. *CP-98*.
- T. Vidal et al. (2012). A hybrid genetic algorithm for multidepot and periodic vehicle routing problems. *Operations Research* 60(3).
- W. Kool, H. van Hoof, M. Welling (2019). Attention, learn to solve routing problems! *ICLR*.
