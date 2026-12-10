"""Adaptive Large Neighbourhood Search (Ropke and Pisinger, 2006), simplified.

Each iteration destroys part of the current solution (removes some stores)
and repairs it (puts them back). The operators:

* destroy: **random** (any stores), **worst** (stores that cost the most
  km where they sit), **related / Shaw** (stores close to each other and
  with similar demand, so they can be re-arranged together);
* repair: **greedy** (always insert the store with the cheapest insertion),
  **regret-2** (insert first the store that would lose most if its best
  trip were taken away).

Acceptance is **simulated annealing**: better solutions are always taken,
worse ones with probability ``exp(-delta / T)``, and ``T`` cools
geometrically. Operator choice is a roulette wheel with **adaptive
weights**: an operator pair earns points when it finds a new best, an
improvement, or an accepted worse solution, and every segment the weights
move towards the points earned.

Insertions keep each trip within capacity and the shift limit. The
feasibility check for one insertion is O(1) from each trip's cached load and
minutes; after an insertion the changed trip is recomputed. Trips are packed
into trucks at the end. After a destroy step, a trip that no longer fits on
its own (possible with windows, or with travel times that break the triangle
rule) is emptied and its stores are reinserted too.

Simplification vs the paper: a candidate equal in km to the current solution
counts as "accepted" and earns the third score.

With time windows the O(1) minutes check is not valid any more (a store's
waiting depends on everything before it), so each candidate insertion is
checked by simulating the trip with :func:`routeopt.evaluate.trip_fits_time`.
With mixed per-km rates the objective, the insertion cost and the acceptance
test all use trip cost (:func:`routeopt.evaluate.trip_cost`) instead of km.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from . import farthest_first, local_search
from .evaluate import (
    EPS,
    Fleet,
    Plan,
    Trip,
    pack_trips,
    total_km,
    trip_cost,
    trip_fits_time,
    trip_km,
    trip_load,
    trip_minutes,
    trips_objective,
)
from .instance import Instance


@dataclass
class ALNSResult:
    """Best trips found. ``history`` and ``cost`` are in the objective's units:
    km, or trip cost when the fleet mixes per-km rates (then ``km`` is still
    plain km)."""

    trips: list[Trip]
    km: float
    history: list[float] = field(default_factory=list)
    weights: dict[str, float] = field(default_factory=dict)
    cost: float = 0.0

    def plan(self, inst: Instance, fleet: Fleet) -> Plan:
        return pack_trips(inst, fleet, self.trips)


# ----------------------------------------------------------------- destroy


def destroy_random(inst: Instance, trips: list[Trip], q: int, rng: random.Random) -> list[int]:
    stores = [s for t in trips for s in t]
    return rng.sample(stores, min(q, len(stores)))


def destroy_worst(
    inst: Instance, trips: list[Trip], q: int, rng: random.Random, p: float = 3.0
) -> list[int]:
    d = inst.dist
    work = [list(t) for t in trips]
    removed: list[int] = []
    while len(removed) < q:
        gains = []
        for trip in work:
            for k, u in enumerate(trip):
                a = trip[k - 1] if k > 0 else 0
                b = trip[k + 1] if k + 1 < len(trip) else 0
                gains.append((d[a][u] + d[u][b] - d[a][b], u))
        if not gains:
            break
        gains.sort(key=lambda x: (-x[0], x[1]))
        u = gains[int(len(gains) * rng.random() ** p)][1]
        removed.append(u)
        for trip in work:
            if u in trip:
                trip.remove(u)
                break
    return removed


def destroy_related(
    inst: Instance, trips: list[Trip], q: int, rng: random.Random, p: float = 6.0
) -> list[int]:
    d, dem = inst.dist, inst.demand
    stores = [s for t in trips for s in t]
    if not stores:
        return []
    max_d = max(max(row) for row in d) or 1.0
    max_q = max(dem) or 1

    def rel(i: int, j: int) -> float:
        return d[i][j] / max_d + abs(dem[i] - dem[j]) / max_q

    removed = [rng.choice(stores)]
    left = [s for s in stores if s != removed[0]]
    while len(removed) < q and left:
        r = rng.choice(removed)
        left.sort(key=lambda s: (rel(r, s), s))
        u = left.pop(int(len(left) * rng.random() ** p))
        removed.append(u)
    return removed


# ------------------------------------------------------------------ repair


class _State:
    """Trips plus cached loads and minutes for O(1) insertion checks."""

    def __init__(self, inst: Instance, fleet: Fleet, trips: list[Trip]):
        self.inst, self.fleet = inst, fleet
        self.trips = [list(t) for t in trips if t]
        self.loads = [trip_load(inst, t) for t in self.trips]
        self.mins = [trip_minutes(inst, fleet, t) for t in self.trips]
        self.kms = [trip_km(inst, t) for t in self.trips] if fleet.mixed_cost else []

    def best_in(self, u: int, r: int) -> tuple[float, int] | None:
        """Cheapest feasible (cost delta, position) for store u in trip r.

        The cost delta is km, or trip cost when per-km rates differ.
        """
        inst, fleet = self.inst, self.fleet
        if self.loads[r] + inst.demand[u] > fleet.max_capacity:
            return None
        d, t = inst.dist, inst.time
        trip = self.trips[r]
        timed = inst.windows is not None
        mixed = fleet.mixed_cost
        if mixed:
            km_r = self.kms[r]
            old_rate = fleet.rate(self.loads[r])
            new_rate = fleet.rate(self.loads[r] + inst.demand[u])
        best = None
        for k in range(len(trip) + 1):
            x = trip[k - 1] if k > 0 else 0
            y = trip[k] if k < len(trip) else 0
            delta = d[x][u] + d[u][y] - d[x][y]
            if mixed:
                delta = (km_r + delta) * new_rate - km_r * old_rate
            if best is not None and delta >= best[0]:
                continue
            if timed:
                ok = trip_fits_time(inst, fleet, trip[:k] + [u] + trip[k:])
            else:
                new_min = self.mins[r] + t[x][u] + t[u][y] - t[x][y] + fleet.service_min
                ok = new_min <= fleet.max_min + EPS
            if ok:
                best = (delta, k)
        return best

    def new_trip_cost(self, u: int) -> float:
        if self.fleet.mixed_cost:
            return trip_cost(self.inst, self.fleet, [u])
        return self.inst.dist[0][u] + self.inst.dist[u][0]

    def insert(self, u: int, r: int, k: int) -> None:
        if r == len(self.trips):
            self.trips.append([u])
            self.loads.append(self.inst.demand[u])
            self.mins.append(trip_minutes(self.inst, self.fleet, [u]))
            if self.fleet.mixed_cost:
                self.kms.append(trip_km(self.inst, [u]))
            return
        self.trips[r].insert(k, u)
        self.loads[r] += self.inst.demand[u]
        self.mins[r] = trip_minutes(self.inst, self.fleet, self.trips[r])
        if self.fleet.mixed_cost:
            self.kms[r] = trip_km(self.inst, self.trips[r])


def _repair(state: _State, removed: list[int], regret: bool, rng: random.Random) -> None:
    # options[u][r] = (delta, pos) for each existing trip r where u fits
    options: dict[int, dict[int, tuple[float, int]]] = {}
    for u in removed:
        options[u] = {}
        for r in range(len(state.trips)):
            b = state.best_in(u, r)
            if b is not None:
                options[u][r] = b
    pending = list(removed)
    rng.shuffle(pending)
    while pending:
        choice = None  # (score, tiebreak, u, r, pos)
        for u in pending:
            ranked = sorted((v[0], r, v[1]) for r, v in options[u].items())
            ranked.append((state.new_trip_cost(u), len(state.trips), 0))
            ranked.sort()
            best_cost, r, pos = ranked[0]
            if regret:
                second = ranked[1][0] if len(ranked) > 1 else best_cost + 1e6
                score = -(second - best_cost)  # larger regret first
            else:
                score = best_cost
            cand = (score, best_cost, u, r, pos)
            if choice is None or cand[:3] < choice[:3]:
                choice = cand
        _, _, u, r, pos = choice  # type: ignore[misc]
        state.insert(u, r, pos)
        pending.remove(u)
        del options[u]
        for v in pending:
            b = state.best_in(v, r)
            if b is None:
                options[v].pop(r, None)
            else:
                options[v][r] = b  # r may be a trip that was just opened


def repair_greedy(state: _State, removed: list[int], rng: random.Random) -> None:
    _repair(state, removed, regret=False, rng=rng)


def repair_regret2(state: _State, removed: list[int], rng: random.Random) -> None:
    _repair(state, removed, regret=True, rng=rng)


def drop_broken_trips(
    inst: Instance, fleet: Fleet, partial: list[Trip], removed: list[int]
) -> None:
    """Empty every trip in ``partial`` that no longer fits on its own and add
    its stores to ``removed``, so repair puts them back.

    Taking stores out can break a trip: with windows the truck may wait
    longer for a later slot, and on travel times that break the triangle rule
    a shortcut through the removed store is lost.
    """
    for t in partial:
        if t and not trip_fits_time(inst, fleet, t):
            removed.extend(t)
            t.clear()


DESTROY = {"random": destroy_random, "worst": destroy_worst, "related": destroy_related}
REPAIR = {"greedy": repair_greedy, "regret2": repair_regret2}


def _roulette(weights: dict[str, float], rng: random.Random) -> str:
    total = sum(weights.values())
    x = rng.random() * total
    for name, w in weights.items():
        x -= w
        if x <= 0:
            return name
    return name


def start_temperature(km: float, start_worse: float) -> float:
    """Temperature at which a solution ``start_worse`` (e.g. 5%) worse is accepted
    with probability 0.5: exp(-start_worse * km / T) = 0.5."""
    return -start_worse * km / math.log(0.5) if km > 0 else 1.0


def solve(
    inst: Instance,
    fleet: Fleet,
    iterations: int = 3000,
    seed: int = 0,
    remove_frac: tuple[float, float] = (0.1, 0.3),
    max_remove: int = 40,
    start_worse: float = 0.05,
    end_temp_ratio: float = 0.001,
    segment: int = 100,
    reaction: float = 0.1,
    scores: tuple[float, float, float] = (33.0, 9.0, 13.0),
    polish: bool = True,
    initial: list[Trip] | None = None,
) -> ALNSResult:
    """Run ALNS from ``initial`` trips (default: the farthest-first solution).

    ``start_worse=0.05`` sets the starting temperature so that a solution
    5% worse than the start is accepted with probability 0.5. ``polish``
    runs local search on the best solution at the end.
    """
    rng = random.Random(seed)
    if initial is None:
        res = farthest_first.solve(inst, fleet.unlimited())
        initial = [trip for truck in res.plan for trip in truck]
    current = [list(t) for t in initial if t]
    # "km" below is the objective: km, or trip cost with mixed per-km rates.
    cur_km = trips_objective(inst, fleet, current)
    best, best_km = [list(t) for t in current], cur_km
    n = inst.n_stores

    temp = start_temperature(cur_km, start_worse)
    cool = end_temp_ratio ** (1.0 / max(1, iterations))
    w_d = {k: 1.0 for k in DESTROY}
    w_r = {k: 1.0 for k in REPAIR}
    s_d = {k: 0.0 for k in DESTROY}
    s_r = {k: 0.0 for k in REPAIR}
    c_d = {k: 0 for k in DESTROY}
    c_r = {k: 0 for k in REPAIR}
    history = [best_km]
    lo = max(1, int(remove_frac[0] * n))
    hi = max(lo, min(max_remove, int(remove_frac[1] * n)))

    for it in range(1, iterations + 1):
        dn, rn = _roulette(w_d, rng), _roulette(w_r, rng)
        q = rng.randint(lo, hi)
        removed = DESTROY[dn](inst, current, q, rng)
        gone = set(removed)
        partial = [[s for s in t if s not in gone] for t in current]
        drop_broken_trips(inst, fleet, partial, removed)
        state = _State(inst, fleet, partial)
        REPAIR[rn](state, removed, rng)
        cand = state.trips
        cand_km = trips_objective(inst, fleet, cand)

        score = 0.0
        if cand_km < best_km - 1e-9:
            best, best_km = [list(t) for t in cand], cand_km
            current, cur_km = cand, cand_km
            score = scores[0]
        elif cand_km < cur_km - 1e-9:
            current, cur_km = cand, cand_km
            score = scores[1]
        elif rng.random() < math.exp(-(cand_km - cur_km) / max(temp, 1e-12)):
            current, cur_km = cand, cand_km
            score = scores[2]
        s_d[dn] += score
        s_r[rn] += score
        c_d[dn] += 1
        c_r[rn] += 1
        temp *= cool

        if it % segment == 0:
            for w, s, c in ((w_d, s_d, c_d), (w_r, s_r, c_r)):
                for k in w:
                    if c[k]:
                        w[k] = (1 - reaction) * w[k] + reaction * s[k] / c[k]
                    w[k] = max(w[k], 0.05)
                    s[k], c[k] = 0.0, 0
        history.append(best_km)

    if polish:
        best = local_search.improve(inst, fleet, best)
        best_km = trips_objective(inst, fleet, best)
    weights = {f"destroy:{k}": round(v, 3) for k, v in w_d.items()}
    weights.update({f"repair:{k}": round(v, 3) for k, v in w_r.items()})
    km = total_km(inst, best) if fleet.mixed_cost else best_km
    return ALNSResult(trips=best, km=km, history=history, weights=weights, cost=best_km)
