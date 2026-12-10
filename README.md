# delivery-route-optimizer

[![ci](https://github.com/Avinash186200/delivery-route-optimizer/actions/workflows/ci.yml/badge.svg)](https://github.com/Avinash186200/delivery-route-optimizer/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.10-3.12](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12-blue.svg)

Daily delivery routes from one warehouse to many stores, under truck capacity and
driving hours. The standard modern methods sit next to my original one, all measured
on the same data.

I designed the original approach years ago; this is a clean rebuild from memory with
modern methods added. No old code, no real data. Everything here is synthetic and
reproducible.

## The problem

About 15 years ago I built a route optimiser for a retail chain. One warehouse served
many stores. Every day each store needed a delivery. Two limits mattered:

- **Truck capacity.** A truck can only carry so much.
- **Driving hours.** A driver can only work so many hours in a shift.

We wanted all stores served with as few trucks and as few km as we could.

The first thing we did was build the travel data. Using a maps service, I got the
travel time and km from the warehouse to every store, and from every store to every
other store. That is two big tables. After that, the routing itself needs no maps at
all.

## The original idea: farthest-first sweep

This is the method, as I remember it:

1. A truck leaves the warehouse and goes to the **farthest** unserved store.
2. From there it goes to the **nearest** unserved store. Then the nearest to that one.
   And so on.
3. It stops when the next store would break capacity or driving hours (counting the
   drive back). Then it returns to the warehouse.
4. **Secondary trip.** Often a truck filled up quickly but still had hours left. So the
   same truck came back, loaded again, and did a second trip. This time it started at
   the store **nearest** the warehouse and went nearest-neighbour from there, with a
   full load and only the hours it had left.
5. When that truck could not do another trip, the next truck started at step 1.

What happened naturally: the first truck served the farthest cluster. The next truck's
cluster was a bit closer. Each later cluster sat closer to the warehouse. The second
trips mopped up stores near the warehouse.

We then used a genetic algorithm to improve these routes.

### Why farthest-first works

- The far stores are the hard ones. They eat the most hours. If you leave them to the
  end, you need an extra truck just for them.
- Going to the farthest store first means it gets a fresh truck and full hours.
- Nearest-neighbour from the far end sweeps up the stores around it on the way back.
  So each truck gets a tight cluster.
- Secondary trips use hours that would otherwise be wasted. That saves trucks.

You can see the outside-in pattern in the cluster profile:

```bash
python -m routeopt solve --stores 80 --seed 80 --method farthest
```

```
cluster profile (km from warehouse per trip):
  truck 1 primary   stores=5   load=50  first_stop_km=52.1  mean_km=48.2
  truck 1 secondary stores=5   load=41  first_stop_km=6.4   mean_km=23.7
  truck 2 primary   stores=7   load=56  first_stop_km=51.9  mean_km=45.0
  truck 2 secondary stores=6   load=58  first_stop_km=16.2  mean_km=27.8
  truck 3 primary   stores=10  load=56  first_stop_km=51.6  mean_km=41.2
  truck 4 primary   stores=9   load=45  first_stop_km=51.2  mean_km=35.1
  truck 5 primary   stores=10  load=60  first_stop_km=49.5  mean_km=35.5
  ...
```

Each truck's first stop is never closer than the next truck's first stop. That is by
construction. The average distance of each cluster follows the same trend, but not
strictly, because nearest-neighbour can drift inwards.

## What each newer method adds

| Method | File | What it adds |
|---|---|---|
| Farthest-first sweep | [`farthest_first.py`](routeopt/farthest_first.py) | The original method, with secondary trips per truck. Fast, simple to explain. |
| Clarke-Wright savings | [`savings.py`](routeopt/savings.py) | The classic baseline (1964). Start with one trip per store and keep joining the pair of trips that saves the most km. |
| Local search | [`local_search.py`](routeopt/local_search.py) | 2-opt and Or-opt inside a trip, relocate and swap between trips. Cleans up any start solution. |
| Genetic algorithm | [`ga.py`](routeopt/ga.py) | A chromosome is one long "giant tour" of all stores. An optimal split cuts it into feasible trips, so every child is feasible. OX crossover, swap and inversion mutation, tournament selection, elitism. Seeded with the farthest-first solution. Local search on some children (education). |
| ALNS | [`alns.py`](routeopt/alns.py) | Remove 10-30% of stores and put them back better, thousands of times. Three ways to remove (random, worst, related), two ways to insert (greedy, regret-2). Simulated annealing decides what to keep. Operators that work get picked more often. |
| Checker | [`evaluate.py`](routeopt/evaluate.py) | Capacity, hours, every store exactly once, fleet size, and (when used) time windows and truck types. Every result in this README passed it. |

The solvers other than the sweep work on trips. To turn trips into truck shifts I
pack them with first-fit decreasing on trip time, so a truck can still do several
trips. That is the same multi-trip idea as the secondary routes.

## How it works

```mermaid
flowchart LR
  G[instance.py<br/>seeded stores + demands] --> M[km and minute matrices<br/>haversine x 1.3, 35 km/h]
  M --> FF[farthest_first.py<br/>sweep + secondary trips]
  M --> CW[savings.py<br/>Clarke-Wright]
  FF --> LS[local_search.py<br/>2-opt, Or-opt, relocate, swap]
  CW --> LS
  FF -->|seed| GA[ga.py<br/>giant tour + split]
  FF -->|start| AL[alns.py<br/>destroy / repair + SA]
  LS -.education.-> GA
  LS -.polish.-> AL
  LS --> P[pack trips into trucks]
  GA --> P
  AL --> P
  FF --> E[evaluate.py<br/>feasibility + km, hours, trucks]
  P --> E
  E --> B[benchmark.py<br/>docs/results.md]
```

**The matrices.** In real use, the km and minute tables come from a maps
distance-matrix service, queried once and cached. This repo ships no API code and
needs no keys. It makes the tables from synthetic coordinates: road km = straight-line
(haversine) km x 1.3 for winding roads, minutes = km at 35 km/h. Each store also
takes 10 minutes of service time. An `asymmetric` option gives each direction its own
time, like one-way streets. More detail in [docs/method.md](docs/method.md).

## Results

Synthetic data, three seeded instances, same fleet for every method: capacity 60
units, 8 h shift, 10 min per store, unlimited trucks. Fixed seeds and iteration
counts, so every column except runtime is the same on every run. Full table and setup:
[docs/results.md](docs/results.md).

**30 stores**

| Method | Total km | Total hours | Trucks | Trips | Runtime (s) | Gap vs best |
|---|---:|---:|---:|---:|---:|---:|
| Farthest-first, one trip per truck | 609.3 | 22.4 | 4 | 4 | 0.00 | 26.0% |
| Farthest-first + secondary trips | 619.5 | 22.7 | 3 | 5 | 0.00 | 28.1% |
| Farthest-first + local search | 552.3 | 20.8 | 4 | 4 | 0.00 | 14.2% |
| Clarke-Wright savings | 498.4 | 19.2 | 4 | 4 | 0.00 | 3.1% |
| Savings + local search | 483.5 | 18.8 | 4 | 4 | 0.00 | 0.0% |
| Genetic algorithm (split + education) | 483.5 | 18.8 | 4 | 4 | 1.45 | 0.0% |
| ALNS | 483.5 | 18.8 | 4 | 4 | 0.40 | 0.0% |

**80 stores**

| Method | Total km | Total hours | Trucks | Trips | Runtime (s) | Gap vs best |
|---|---:|---:|---:|---:|---:|---:|
| Farthest-first, one trip per truck | 1219.8 | 48.2 | 11 | 11 | 0.00 | 15.8% |
| Farthest-first + secondary trips | 1432.2 | 54.3 | 7 | 12 | 0.00 | 35.9% |
| Farthest-first + local search | 1125.9 | 45.5 | 7 | 10 | 0.02 | 6.9% |
| Clarke-Wright savings | 1067.9 | 43.8 | 7 | 10 | 0.00 | 1.4% |
| Savings + local search | 1063.0 | 43.7 | 7 | 10 | 0.01 | 0.9% |
| Genetic algorithm (split + education) | 1053.6 | 43.4 | 7 | 10 | 7.35 | 0.0% |
| ALNS | 1060.2 | 43.6 | 6 | 10 | 2.69 | 0.6% |

**150 stores**

| Method | Total km | Total hours | Trucks | Trips | Runtime (s) | Gap vs best |
|---|---:|---:|---:|---:|---:|---:|
| Farthest-first, one trip per truck | 2095.0 | 84.9 | 19 | 19 | 0.00 | 21.7% |
| Farthest-first + secondary trips | 2265.1 | 89.7 | 12 | 23 | 0.00 | 31.6% |
| Farthest-first + local search | 1866.0 | 78.3 | 13 | 18 | 0.05 | 8.4% |
| Clarke-Wright savings | 1821.5 | 77.0 | 12 | 18 | 0.02 | 5.8% |
| Savings + local search | 1780.4 | 75.9 | 12 | 18 | 0.04 | 3.5% |
| Genetic algorithm (split + education) | 1737.4 | 74.6 | 11 | 18 | 21.33 | 1.0% |
| ALNS | 1720.9 | 74.2 | 11 | 18 | 8.30 | 0.0% |

What I take from this, honestly:

- **Secondary trips save trucks, not km.** On 80 stores they cut the fleet from 11
  trucks to 7, and on 150 stores from 19 to 12. But total km went up (by 2% to 17%).
  The sweep is greedy: it never plans which stores to leave for a second trip.
- **On km alone, the sweep loses.** With secondary trips it is 28-36% above the best
  (16-26% without them). Local search on top of it closes most of that gap (7-14%).
- **Clarke-Wright is a strong baseline.** It is within 1.4-5.8% of the best, in
  milliseconds.
- **The GA and ALNS win, but by a few percent.** Against savings plus local search they
  tie on 30 stores, and save 0.9% (GA, 80 stores) and 3.3% (ALNS, 150 stores). They
  also used the fewest trucks: ALNS needed 6 on 80 stores, and both needed 11 on 150.
- These are three synthetic instances, one seed each. That is a sanity check, not a
  study. The ranking between GA and ALNS could flip on other data.

![80 stores: farthest-first vs best](docs/img/routes_n80.png)

One colour per truck. Solid line = first trip, dashed = secondary trips.

## Time windows and mixed truck sizes

Two things real deliveries have that the basic problem does not. Both are optional.
Without them every method gives exactly the 1.0.0 answers.

**Time windows.** Some stores can only take a delivery in a slot, say 9 to 11. A
truck that arrives early waits. A truck that would arrive after the slot closes
cannot go there. The warehouse has opening hours too: a truck leaves no earlier than
it opens and must be back before it closes. Waiting counts as shift time. In JSON,
`windows` is a list of `[earliest, latest]` service start times in minutes from the
start of the day, warehouse first.

**Mixed truck sizes.** Small vans and big trucks. Each type has a capacity, an
optional count, a fixed cost per truck used, and a cost per km. A trip can be as big
as the largest truck. After solving, each truck gets the smallest type that can carry
its heaviest trip, while that type still has trucks left.

```bash
# 40% of stores get a 2-4 h morning or afternoon slot
python -m routeopt generate --stores 20 --seed 4 --windows 0.4 --out inst.json

# up to 6 small trucks (40 units, 0.8 per km), any number of large ones (80 units,
# 50 fixed + 1.2 per km); format is name:capacity:count:fixed_cost:cost_per_km
python -m routeopt solve --instance inst.json --method savings-ls --reload-min 20 \
    --truck-types "small:40:6:0:0.8,large:80::50:1.2"
```

```
truck 1 (small) trip 1: W -> 3 -> 16 -> 19 -> 7 -> 14 -> W  [leave 110, back 299 min]
truck 2 (large) trip 1: W -> 10 -> 1 -> 12 -> 13 -> 5 -> 11 -> 15 -> 6 -> 8 -> 17 -> W  [leave 123, back 391 min]
truck 3 (small) trip 1: W -> 18 -> 9 -> 20 -> 4 -> 2 -> W  [leave 203, back 480 min]

{"km": 308.0, "hours": 12.2, "trucks": 3, "trips": 3, "feasible": true, "cost": 335.5, "types": {"small": 2, "large": 1}, "wait_h": 0.1}
```

Each truck leaves as late as its slots allow, because that gives the shortest shift
with the least waiting. Truck 3 leaves at 203 and is back exactly when the warehouse
closes at 480. `check`
takes the same `--truck-types` and reports late stores, late returns, overloaded
trucks and too many trucks of a type, in plain words.

How the methods handle this: they build trips that each fit capacity, windows and the
shift on their own, then a packing step puts trips onto trucks only where the
simulated times still work. That split is a simplification and it costs something;
[docs/method.md](docs/method.md#7-time-windows-and-mixed-truck-sizes) says where.
The extra scenario in [docs/results.md](docs/results.md) runs all methods on 80
stores with slots at 40% of them and two truck sizes. ALNS and the GA come out
cheapest there too, within 1% of each other. Savings plus local search is 5% behind,
the sweep with secondary trips 45%.

## Key concepts

Capacitated VRP · multi-trip VRP · distance-matrix precomputation · nearest-neighbour
construction · Clarke-Wright savings · 2-opt / Or-opt / relocate / swap · giant-tour
chromosome · Prins split (shortest path on a DAG) · order crossover · memetic
algorithm (GA + local search) · ALNS · Shaw removal · regret insertion · simulated
annealing · adaptive operator weights · bin packing (first-fit decreasing).

## Quick start

```bash
git clone https://github.com/Avinash186200/delivery-route-optimizer.git
cd delivery-route-optimizer
pip install -r requirements-dev.txt   # pytest, ruff, matplotlib (optional)
python -m pytest -q

# one instance, one method
python -m routeopt solve --stores 80 --seed 80 --method farthest
python -m routeopt solve --stores 80 --seed 80 --method alns --iterations 3000

# your own fleet rules
python -m routeopt solve --stores 50 --capacity 40 --max-hours 6 --service-min 15 --reload-min 20

# save an instance, solve it, check the plan
python -m routeopt generate --stores 60 --seed 3 --asymmetric 0.15 --out inst.json
python -m routeopt solve --instance inst.json --method ga --out plan.json
python -m routeopt check --instance inst.json --plan plan.json

# delivery slots and two truck sizes (see "Time windows and mixed truck sizes")
python -m routeopt solve --stores 40 --windows 0.4 --truck-types "small:40:6:0:0.8,large:80::50:1.2"

# the full benchmark (about a minute), with plots if matplotlib is installed
python -m routeopt benchmark --out docs/results.md --plots docs/img
```

The package itself uses only the Python standard library. matplotlib is optional and
only used for plots. `pip install -e .` also gives a `routeopt` command.

To use real data, write a JSON file with `demand` (warehouse first, 0), `dist_km` and
`time_min` (full square tables) and pass it with `--instance`. Add `windows` for
delivery slots if you have them.

## Layout

```
routeopt/
  instance.py        synthetic stores, km/minute matrices, JSON load/save, tiny example
  evaluate.py        fleet rules, truck types, time-window simulator, checker, cost, packing
  farthest_first.py  the original sweep + secondary trips + cluster profile
  savings.py         Clarke-Wright
  local_search.py    2-opt, Or-opt, relocate, swap
  ga.py              giant tour, split, OX, mutations, GA loop
  alns.py            destroy / repair operators, SA acceptance, adaptive weights
  benchmark.py       all methods on 30 / 80 / 150 stores + a windows/mixed-fleet scenario
  plot.py            optional route plots (matplotlib)
  cli.py             python -m routeopt generate | solve | check | benchmark
tests/               pytest, one file per module
docs/method.md       details, a hand-traced example, references
docs/results.md      benchmark output
docs/img/            route plots
```

## Limits and next steps

- **Objective is mostly km.** With mixed truck sizes the solvers minimise km x the
  per-km rate of the truck that fits each trip. Fixed costs per truck and pay per hour
  are reported, not optimised. That can change which plan wins, as the
  secondary-trip rows show.
- **Fleet size.** Only the sweep respects a fixed number of trucks while it builds.
  The other methods assume enough trucks; the checker will flag a plan that needs too
  many.
- **Time windows are handled trip by trip.** Trips are built to fit their windows on
  their own and then packed onto trucks. Nothing plans which trips should share a truck
  around the slots, so the packing can need more trucks than a joint method would.
  Details in [docs/method.md](docs/method.md#7-time-windows-and-mixed-truck-sizes).
- **Truck types are assigned greedily.** Each truck gets the smallest type that fits
  and still has trucks left. That always stays within the counts if any assignment
  can, but it is not guaranteed to be the cheapest assignment.
- **Search cost and reported cost can differ.** While solving, a trip is priced at the
  per-km rate of the smallest truck that can carry it. The report prices it at the
  rate of the truck it actually rides on, which may be bigger (that truck's heaviest
  trip decides its type). So a light trip on a big truck costs more in the report than
  the solvers assumed.
- **Static travel times.** No live traffic or time-of-day speeds.
- **Pure Python.** Fine up to a few hundred stores. Beyond that you want a compiled
  solver. OR-Tools (an open-source solver suite) is a good free alternative with capacity and time
  dimensions built in; it is not used here.
- **Learned heuristics,** further reading only: attention-model reinforcement learning
  for routing (Kool, van Hoof and Welling, ICLR 2019) learns a construction policy
  from many instances. Not implemented here.
- Small benchmark: three instances, one seed each.

## License

MIT. See [LICENSE](LICENSE).
