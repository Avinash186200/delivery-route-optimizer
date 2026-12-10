"""Clarke-Wright savings (parallel version), the classic VRP baseline.

Start with one trip per store (warehouse -> store -> warehouse). Joining the
trip that ends at ``i`` with the trip that starts at ``j`` saves
``d(i,0) + d(0,j) - d(i,j)`` km. Go through all pairs from the biggest saving
down and join whenever the joined trip still fits capacity and the shift
limit. Distances are usually symmetric, so a trip may be flipped to make the
join; the time check uses the actual direction, so asymmetric times are
respected. Trips are then packed into trucks.

With time windows the same direction-aware check also keeps every window
(:func:`routeopt.evaluate.trip_fits_time`). With mixed truck sizes the
capacity limit is the largest type, and when per-km rates differ a join is
only made if it lowers trip cost: two light trips on cheap small trucks can
cost less than one heavy trip on a dear big truck.
"""

from __future__ import annotations

from .evaluate import Fleet, Plan, Trip, pack_trips, trip_cost, trip_fits_time, trip_km, trip_ok
from .instance import Instance


def solve_trips(inst: Instance, fleet: Fleet) -> list[Trip]:
    d, dem = inst.dist, inst.demand
    stores = inst.stores
    capacity = fleet.max_capacity
    for s in stores:
        if not trip_ok(inst, fleet, [s]):
            raise ValueError(f"store {s} cannot be served even on its own trip")
    trip_of = {s: s for s in stores}  # store -> trip id
    trips: dict[int, Trip] = {s: [s] for s in stores}
    loads = {s: dem[s] for s in stores}

    pairs = []
    for i in stores:
        for j in stores:
            if i < j:
                sav = max(d[i][0] + d[0][j] - d[i][j], d[j][0] + d[0][i] - d[j][i])
                pairs.append((sav, i, j))
    pairs.sort(key=lambda x: (-x[0], x[1], x[2]))

    for sav, i, j in pairs:
        if sav <= 0:
            break
        ti, tj = trip_of[i], trip_of[j]
        if ti == tj or loads[ti] + loads[tj] > capacity:
            continue
        a, b = trips[ti], trips[tj]
        # i and j must be at an end of their trips to be joined.
        if i not in (a[0], a[-1]) or j not in (b[0], b[-1]):
            continue
        ends = {(i, j), (j, i)}
        best = None
        for x in (a, a[::-1]):
            for y in (b, b[::-1]):
                for first, second in ((x, y), (y, x)):
                    if (first[-1], second[0]) not in ends:
                        continue
                    cand = first + second
                    if trip_fits_time(inst, fleet, cand):
                        km = trip_km(inst, cand)
                        if best is None or km < best[0] - 1e-12:
                            best = (km, cand)
        if best is None:
            continue
        merged = best[1]
        if fleet.mixed_cost and trip_cost(inst, fleet, merged) >= trip_cost(
            inst, fleet, a
        ) + trip_cost(inst, fleet, b):
            continue
        trips[ti] = merged
        loads[ti] += loads[tj]
        del trips[tj], loads[tj]
        for s in merged:
            trip_of[s] = ti
    return [trips[k] for k in sorted(trips)]


def solve(inst: Instance, fleet: Fleet) -> Plan:
    return pack_trips(inst, fleet, solve_trips(inst, fleet))
