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
- Optional since 1.1.0: store time windows and mixed truck sizes, in section 7.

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

## 7. Time windows and mixed truck sizes

Both are off by default. With no windows and no truck types every code path is the
1.0.0 one, and the benchmark tables reproduce to the last digit (pinned in tests).

### Time windows: the model

- `Instance.windows[i] = (earliest, latest)` is when service may *start* at node `i`,
  in minutes from the start of the day. `windows[0]` is the warehouse's opening hours.
- Windows are hard. Arriving early means waiting until `earliest`. Starting service
  after `latest` is not allowed. A truck leaves no earlier than the warehouse opens
  and must be back by the time it closes.
- Shift = last return minus first departure, waiting included. It must fit `max_hours`.
- A truck leaves as late as it can while every window on all of its trips can still be
  kept, and never before the warehouse opens (`evaluate.truck_departure`). Each later
  trip leaves when the truck is back, plus the reload time. The latest departure comes
  from one backward pass: be back by closing time, so start the last store by
  close - drive home - service, and so on back through every trip.
- Why the latest departure: with hard windows, return time minus departure time never
  grows when the truck leaves later. Leaving later can only cut waiting. So the latest
  departure that keeps every window also gives the shortest shift, and a truck day is
  feasible at all exactly when it is feasible at that departure.
- The timing itself is in one function, `evaluate.simulate(inst, fleet, trip, start)`,
  which returns the return time or None. `trip_times` is the same walk with the
  details recorded, for the checker. Packing, the checker, the sweep and the GA split
  all time a truck day the same way (`truck_span`). No solver has its own copy of the
  rules.

Hand-checked on the tiny instance (minutes = 2 x km, 5 min service), all in
`tests/test_windows.py`:

| Case | Trace | Result |
|---|---|---|
| Waiting | leave 0, store 1 at 24, leave 29, store 2 at 43, slot opens 100: wait 57, leave 105, back 141 | back 141 |
| Late | same trip, but store 2 closes at 40: reached at 43 | infeasible |
| Warehouse close | the waiting trip with the warehouse closing at 140 | back 141 > 140, infeasible |
| Latest departure | trip [2, 1], store 2's slot is 100-200: back pass says leave by 200 - 36 | leave 164, back 248, no waiting |
| Second trip | [4] then [1], reload 30, store 1's slot 110-120: back pass says leave by 25 | [4] 25-66, [1] leaves 96, store 1 at 120, back 149, shift 124 |
| Forced waiting | as above, but store 4 closes at 20: leave by 2 | [4] back 43, [1] leaves 73, waits 13 at store 1, shift 137 |
| Later departure rescues a trip | store 2's slot is 400-450, 2 h shift | leave 420, back 480: a 1 h shift |

### Time windows: split, then pack

The trip-level solvers (savings, local search, the GA split, ALNS) work on trips, not
trucks. With windows they treat a trip as feasible if it fits capacity, every window
and the shift when it runs as a truck's only trip, leaving at its latest departure.
That is the shortest shift the trip can have, so this is the most generous test a trip
can get.

The packing step (`pack_trips`) then puts trips onto trucks. It takes trips in order of
their latest feasible departure, earliest first, and puts each at the end of the first
truck where the truck day, with the trip added and timed by the rule above, keeps
every window and fits the shift. Adding a trip can make the truck leave earlier, so
the whole day is re-timed each time. Otherwise it opens a new truck. A trip always
fits alone, because that is how it was judged. With no windows every trip ties
on latest departure and the order is longest first, the same as the 1.0.0 packing.

This decomposition is a simplification, and it has costs:

- **No joint optimisation.** The solvers do not see how trips fit together on a truck.
  A trip that only works in the morning competes with every other morning trip for
  trucks, and the solvers never trade a few km for a better fit. In the benchmark
  scenario savings gives 10 trips on 10 trucks: no truck manages a second trip.
- **The GA split is optimal for trips, not trucks.** Split still finds the cheapest cut
  of a giant tour into trips that each fit on their own (tested against all cuts), but
  that is not the cheapest set of truck days.
- **Packing is greedy.** First fit in latest-departure order. It never reorders the
  trips already on a truck.
- **Waiting is reported, not minimised.** Leaving as late as possible removes the
  waiting that can be removed for a given order of stores and trips, but no objective
  counts waiting, so no solver changes the order to cut it.

A fuller method would carry truck start times inside the search (time-window
multi-trip VRP). That is a larger change than this release.

The farthest-first sweep is different: it builds whole truck days, so it checks every
nearest-neighbour candidate on the truck's whole day, timed the same way as the
checker times it. One extra rule: a secondary trip must also fit as a truck's only
trip. It rarely binds, but without it a trip that only works late in the day could
not be handed to local search or ALNS, which judge trips that way.

### Mixed truck sizes

- `TruckType(name, capacity, count=None, fixed_cost=0, cost_per_km=1)` and
  `Fleet.types`. Empty means one implicit type built from `capacity`, so cost = km.
- Counts: each type's `count` limits that type; `num_trucks`, if set, limits the
  total. `max_hours`, `service_min` and `reload_min` are shared by all types.
- A trip may carry up to the largest type's capacity. Its cost is km x the per-km rate
  of the smallest type that can carry it (`trip_cost`). When all types have the same
  rate, cost is a multiple of km, so the solvers keep optimising km and local search
  keeps its O(1) km deltas. When rates differ:
  - savings only joins two trips if the joined trip costs less;
  - relocate and swap screen a move with the O(1) km delta times the new rates, then
    recompute both trips' cost in full before accepting it;
  - the GA split weighs each arc by trip cost;
  - ALNS scores insertions and acceptance by trip cost.
- Fixed costs are per truck, so they only appear once trips are on trucks. The
  trip-level solvers do not see them. They are in the reported cost.
- The solvers and the checker can price the same trip differently. The solvers price a
  trip at the rate of the smallest type that can carry *that trip*. The checker prices
  it at the rate of the type its *truck* gets, which is set by the truck's heaviest
  trip and by the counts. A light trip on a big truck is cheap in the search and dearer
  in the report.
- `assign_types` gives each truck a type: trucks in order of their heaviest trip,
  biggest first, each gets the smallest type that can carry that trip and still has
  trucks left. A truck that fits a type also fits every bigger type, so the sets of
  allowed types are nested, and serving the most constrained truck first with the
  smallest allowed type finds an assignment within the counts whenever one exists
  (tested against brute force). It is not always the *cheapest* assignment: two
  trucks with the same heaviest trip but different km tie, and the tie is broken by
  position, not by which one would save more on the cheaper rate.
- `pack_trips` opens each new truck as the smallest type that fits the trip and still
  has trucks left, so its choices agree with `assign_types`. The sweep cannot know a
  truck's load in advance, so it opens the largest type with trucks left and lets
  `assign_types` give lightly loaded trucks a smaller type afterwards. Once the bigger
  types are used up, the sweep skips stores too heavy for the types left and carries
  on with the rest; the heavy ones are reported as unserved.
- `check` reports a trip heavier than its truck's type, more trucks of a type than its
  count, and the total against `num_trucks`. The report gains `cost` and trucks per
  type; with the default fleet `as_row()` is unchanged.

## References

- G. Clarke and J. W. Wright (1964). Scheduling of vehicles from a central depot to a number of delivery points. *Operations Research* 12(4).
- C. Prins (2004). A simple and effective evolutionary algorithm for the vehicle routing problem. *Computers & Operations Research* 31(12).
- S. Ropke and D. Pisinger (2006). An adaptive large neighborhood search heuristic for the pickup and delivery problem with time windows. *Transportation Science* 40(4).
- P. Shaw (1998). Using constraint programming and local search methods to solve vehicle routing problems. *CP-98*.
- T. Vidal et al. (2012). A hybrid genetic algorithm for multidepot and periodic vehicle routing problems. *Operations Research* 60(3).
- W. Kool, H. van Hoof, M. Welling (2019). Attention, learn to solve routing problems! *ICLR*.
