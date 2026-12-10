"""Local search on a set of trips. Objective: total km.

Moves:

* **2-opt** inside a trip: reverse a segment (removes crossing legs).
* **Or-opt** inside a trip: move a chain of 1-3 consecutive stores elsewhere.
* **Relocate** between trips: move one store to another trip.
* **Swap** between trips: exchange two stores in different trips.

Every accepted move keeps each trip within capacity and within the shift
limit on its own. Trips are later packed into trucks (multi-trip) by
:func:`routeopt.evaluate.pack_trips`. Moves are first-improvement and the
loop runs until no move helps (a local optimum) or ``max_rounds`` is hit.

Intra-trip moves recompute the trip in full, so they also work when the
matrices are asymmetric. Inter-trip moves use O(1) km deltas (valid for any
matrix) and only recompute time for moves that would improve km.

With time windows the time check simulates the whole trip
(:func:`routeopt.evaluate.trip_fits_time`), so a move that saves km but
makes a store late is rejected. With mixed truck sizes the capacity limit is
the largest type. When per-km rates differ the objective is trip cost
(:func:`routeopt.evaluate.trip_cost`): intra-trip moves keep the load, so km
still decides them. Relocate and swap screen a move with the O(1) km delta
times each trip's new per-km rate, then recompute the cost of both new
trips in full before accepting it, so a move is only taken if it really
lowers cost.
"""

from __future__ import annotations

from .evaluate import Fleet, Trip, trip_cost, trip_fits_time, trip_km, trip_load, trips_objective
from .instance import Instance

IMPROVE = 1e-7


def _fits(inst: Instance, fleet: Fleet, trip: Trip) -> bool:
    return trip_fits_time(inst, fleet, trip)


def two_opt(inst: Instance, fleet: Fleet, trip: Trip) -> Trip:
    best = list(trip)
    best_km = trip_km(inst, best)
    improved = True
    while improved:
        improved = False
        n = len(best)
        for i in range(n - 1):
            for j in range(i + 1, n):
                cand = best[:i] + best[i : j + 1][::-1] + best[j + 1 :]
                km = trip_km(inst, cand)
                if km < best_km - IMPROVE and _fits(inst, fleet, cand):
                    best, best_km, improved = cand, km, True
                    break
            if improved:
                break
    return best


def or_opt(inst: Instance, fleet: Fleet, trip: Trip, max_chain: int = 3) -> Trip:
    best = list(trip)
    best_km = trip_km(inst, best)
    improved = True
    while improved:
        improved = False
        n = len(best)
        for size in range(1, min(max_chain, n - 1) + 1):
            for i in range(n - size + 1):
                chain = best[i : i + size]
                rest = best[:i] + best[i + size :]
                for k in range(len(rest) + 1):
                    if k == i:
                        continue
                    cand = rest[:k] + chain + rest[k:]
                    km = trip_km(inst, cand)
                    if km < best_km - IMPROVE and _fits(inst, fleet, cand):
                        best, best_km, improved = cand, km, True
                        break
                if improved:
                    break
            if improved:
                break
    return best


def _relocate_pass(inst: Instance, fleet: Fleet, trips: list[Trip]) -> bool:
    if fleet.mixed_cost:
        return _relocate_pass_cost(inst, fleet, trips)
    d, dem = inst.dist, inst.demand
    capacity = fleet.max_capacity
    loads = [trip_load(inst, t) for t in trips]
    moved = False
    for a in range(len(trips)):
        i = 0
        while i < len(trips[a]):
            ta = trips[a]
            u = ta[i]
            p = ta[i - 1] if i > 0 else 0
            q = ta[i + 1] if i + 1 < len(ta) else 0
            gain = d[p][u] + d[u][q] - d[p][q]
            done = False
            for b in range(len(trips)):
                if b == a or not trips[b] or loads[b] + dem[u] > capacity:
                    continue
                tb = trips[b]
                for k in range(len(tb) + 1):
                    x = tb[k - 1] if k > 0 else 0
                    y = tb[k] if k < len(tb) else 0
                    if d[x][u] + d[u][y] - d[x][y] - gain < -IMPROVE:
                        nb = tb[:k] + [u] + tb[k:]
                        na = ta[:i] + ta[i + 1 :]
                        if _fits(inst, fleet, nb) and _fits(inst, fleet, na):
                            trips[a], trips[b] = na, nb
                            loads[a] -= dem[u]
                            loads[b] += dem[u]
                            moved = done = True
                            break
                if done:
                    break
            if not done:
                i += 1
    trips[:] = [t for t in trips if t]
    return moved


def _swap_pass(inst: Instance, fleet: Fleet, trips: list[Trip]) -> bool:
    if fleet.mixed_cost:
        return _swap_pass_cost(inst, fleet, trips)
    d, dem = inst.dist, inst.demand
    capacity = fleet.max_capacity
    loads = [trip_load(inst, t) for t in trips]
    moved = False
    for a in range(len(trips)):
        for i in range(len(trips[a])):
            for b in range(a + 1, len(trips)):
                for j in range(len(trips[b])):
                    ta, tb = trips[a], trips[b]
                    u, v = ta[i], tb[j]
                    if loads[a] - dem[u] + dem[v] > capacity:
                        continue
                    if loads[b] - dem[v] + dem[u] > capacity:
                        continue
                    p = ta[i - 1] if i > 0 else 0
                    q = ta[i + 1] if i + 1 < len(ta) else 0
                    x = tb[j - 1] if j > 0 else 0
                    y = tb[j + 1] if j + 1 < len(tb) else 0
                    delta = (
                        d[p][v]
                        + d[v][q]
                        - d[p][u]
                        - d[u][q]
                        + d[x][u]
                        + d[u][y]
                        - d[x][v]
                        - d[v][y]
                    )
                    if delta < -IMPROVE:
                        na = ta[:i] + [v] + ta[i + 1 :]
                        nb = tb[:j] + [u] + tb[j + 1 :]
                        if _fits(inst, fleet, na) and _fits(inst, fleet, nb):
                            trips[a], trips[b] = na, nb
                            loads[a] += dem[v] - dem[u]
                            loads[b] += dem[u] - dem[v]
                            moved = True
    return moved


def _relocate_pass_cost(inst: Instance, fleet: Fleet, trips: list[Trip]) -> bool:
    """Relocate when per-km rates differ.

    A move is screened with the O(1) km delta times each trip's new rate, and
    only accepted after the cost of both new trips is recomputed in full.
    """
    d, dem = inst.dist, inst.demand
    capacity = fleet.max_capacity
    loads = [trip_load(inst, t) for t in trips]
    kms = [trip_km(inst, t) for t in trips]
    costs = [trip_cost(inst, fleet, t) for t in trips]
    moved = False
    for a in range(len(trips)):
        i = 0
        while i < len(trips[a]):
            ta = trips[a]
            u = ta[i]
            p = ta[i - 1] if i > 0 else 0
            q = ta[i + 1] if i + 1 < len(ta) else 0
            gain = d[p][u] + d[u][q] - d[p][q]
            est_a = (kms[a] - gain) * fleet.rate(loads[a] - dem[u])
            done = False
            for b in range(len(trips)):
                if b == a or not trips[b] or loads[b] + dem[u] > capacity:
                    continue
                tb = trips[b]
                rate_b = fleet.rate(loads[b] + dem[u])
                for k in range(len(tb) + 1):
                    x = tb[k - 1] if k > 0 else 0
                    y = tb[k] if k < len(tb) else 0
                    est_b = (kms[b] + d[x][u] + d[u][y] - d[x][y]) * rate_b
                    if est_a + est_b - costs[a] - costs[b] >= -IMPROVE:
                        continue
                    na = ta[:i] + ta[i + 1 :]
                    nb = tb[:k] + [u] + tb[k:]
                    cost_na, cost_nb = trip_cost(inst, fleet, na), trip_cost(inst, fleet, nb)
                    if cost_na + cost_nb - costs[a] - costs[b] < -IMPROVE:
                        if _fits(inst, fleet, nb) and _fits(inst, fleet, na):
                            trips[a], trips[b] = na, nb
                            loads[a] -= dem[u]
                            loads[b] += dem[u]
                            kms[a], kms[b] = trip_km(inst, na), trip_km(inst, nb)
                            costs[a], costs[b] = cost_na, cost_nb
                            moved = done = True
                            break
                if done:
                    break
            if not done:
                i += 1
    trips[:] = [t for t in trips if t]
    return moved


def _swap_pass_cost(inst: Instance, fleet: Fleet, trips: list[Trip]) -> bool:
    """Swap when per-km rates differ: O(1) screen, full recompute to accept."""
    d, dem = inst.dist, inst.demand
    capacity = fleet.max_capacity
    loads = [trip_load(inst, t) for t in trips]
    kms = [trip_km(inst, t) for t in trips]
    costs = [trip_cost(inst, fleet, t) for t in trips]
    moved = False
    for a in range(len(trips)):
        for i in range(len(trips[a])):
            for b in range(a + 1, len(trips)):
                for j in range(len(trips[b])):
                    ta, tb = trips[a], trips[b]
                    u, v = ta[i], tb[j]
                    load_a = loads[a] - dem[u] + dem[v]
                    load_b = loads[b] - dem[v] + dem[u]
                    if load_a > capacity or load_b > capacity:
                        continue
                    p = ta[i - 1] if i > 0 else 0
                    q = ta[i + 1] if i + 1 < len(ta) else 0
                    x = tb[j - 1] if j > 0 else 0
                    y = tb[j + 1] if j + 1 < len(tb) else 0
                    km_a = kms[a] + d[p][v] + d[v][q] - d[p][u] - d[u][q]
                    km_b = kms[b] + d[x][u] + d[u][y] - d[x][v] - d[v][y]
                    est = km_a * fleet.rate(load_a) + km_b * fleet.rate(load_b)
                    if est - costs[a] - costs[b] >= -IMPROVE:
                        continue
                    na = ta[:i] + [v] + ta[i + 1 :]
                    nb = tb[:j] + [u] + tb[j + 1 :]
                    cost_na, cost_nb = trip_cost(inst, fleet, na), trip_cost(inst, fleet, nb)
                    if cost_na + cost_nb - costs[a] - costs[b] < -IMPROVE:
                        if _fits(inst, fleet, na) and _fits(inst, fleet, nb):
                            trips[a], trips[b] = na, nb
                            loads[a], loads[b] = load_a, load_b
                            kms[a], kms[b] = trip_km(inst, na), trip_km(inst, nb)
                            costs[a], costs[b] = cost_na, cost_nb
                            moved = True
    return moved


def improve(inst: Instance, fleet: Fleet, trips: list[Trip], max_rounds: int = 50) -> list[Trip]:
    """Run all four moves until none improves. Returns a new list of trips."""
    trips = [list(t) for t in trips if t]
    for _ in range(max_rounds):
        before = trips_objective(inst, fleet, trips)
        trips = [or_opt(inst, fleet, two_opt(inst, fleet, t)) for t in trips]
        _relocate_pass(inst, fleet, trips)
        _swap_pass(inst, fleet, trips)
        after = trips_objective(inst, fleet, trips)
        if after > before - IMPROVE:
            break
    return trips
