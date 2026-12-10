"""Farthest-first sweep with nearest-neighbour trips and secondary trips.

This is the original constructive method, rebuilt from memory:

1. A new truck starts at the warehouse and drives to the FARTHEST unserved
   store.
2. From there it keeps going to the NEAREST unserved store, until the next
   store would break capacity or the driving-hours limit (counting the drive
   back to the warehouse). Then it returns to the warehouse.
3. Secondary trip: if that truck still has hours left (it filled up on
   capacity first), the same truck reloads and does another trip. This time
   it starts with the NEAREST unserved store to the warehouse and again goes
   nearest-neighbour, with a fresh load and only the hours it has left.
4. When the truck cannot do another trip, the next truck starts at step 1.

Why it works: the far stores are the expensive, awkward ones. Serving them
first gives them a fresh truck with full hours. Nearest-neighbour from the
far end sweeps up the stores around it, so each truck ends up with a tight
cluster. Every later cluster sits a bit closer to the warehouse. The
secondary trips then soak up the cheap stores near the warehouse with time
a truck would otherwise waste.

``strict=True`` (the default) is the method as described: a trip stops at the
first nearest store that does not fit. ``strict=False`` is a small variant
that skips that store and tries the next-nearest one that fits.

With **time windows**, "fits" also means the next store's window is kept at
the time the truck would really get there, and the truck can still get back
before the warehouse closes and within its shift. The first trip leaves as
late as it can without waiting at its first store; a secondary trip leaves
when the truck is back, plus the reload time.

With **mixed truck sizes**, each new truck is the largest type that still has
trucks left, so the sweep can fill it; :func:`routeopt.evaluate.assign_types`
later gives lightly loaded trucks a smaller type. When every type has run
out the sweep stops, as it does when ``num_trucks`` is reached.
"""

from __future__ import annotations

from dataclasses import dataclass

from .evaluate import (
    EPS,
    Fleet,
    Plan,
    Trip,
    TruckType,
    first_departure,
    simulate,
    trip_fits_time,
    trip_minutes,
)
from .instance import Instance


@dataclass
class SweepResult:
    plan: Plan
    unserved: list[int]


def _build_trip(
    inst: Instance,
    fleet: Fleet,
    start: int,
    unserved: set[int],
    minutes_left: float,
    key: list[list[float]],
    strict: bool,
    capacity: int,
) -> Trip:
    """Nearest-neighbour trip from ``start``; empty if ``start`` does not fit."""
    t, dem = inst.time, inst.demand
    if dem[start] > capacity:
        return []
    used = t[0][start] + fleet.service_min
    if used + t[start][0] > minutes_left + EPS:
        return []
    trip = [start]
    unserved.discard(start)
    load = dem[start]
    cur = start
    while unserved:
        candidates = sorted(unserved, key=lambda j: (key[cur][j], j))
        if strict:
            candidates = candidates[:1]
        nxt = None
        for j in candidates:
            fits_load = load + dem[j] <= capacity
            fits_time = used + t[cur][j] + fleet.service_min + t[j][0] <= minutes_left + EPS
            if fits_load and fits_time:
                nxt = j
                break
        if nxt is None:
            break
        used += t[cur][nxt] + fleet.service_min
        load += dem[nxt]
        trip.append(nxt)
        unserved.discard(nxt)
        cur = nxt
    return trip


def _build_timed_trip(
    inst: Instance,
    fleet: Fleet,
    start: int,
    unserved: set[int],
    depart: float,
    shift_end: float,
    key: list[list[float]],
    strict: bool,
    capacity: int,
    alone_too: bool = False,
) -> tuple[Trip, float]:
    """Time-window version of :func:`_build_trip`.

    The truck leaves at ``depart`` and must be back by ``shift_end``. Every
    candidate is checked with :func:`simulate` on the trip as it would be,
    so windows are judged at the real arrival time. Returns (trip, return
    time); the trip is empty if ``start`` does not fit.

    ``alone_too`` (used for secondary trips) also requires the trip to fit
    as a truck's first trip, the rule the other solvers and the packing use.
    It rarely binds, but without it a trip that only works late in the day
    could not be handed on to local search or ALNS.
    """
    dem = inst.demand

    def back_if_fits(trip: Trip) -> float | None:
        end = simulate(inst, fleet, trip, depart)
        if end is None or end > shift_end + EPS:
            return None
        if alone_too and not trip_fits_time(inst, fleet, trip):
            return None
        return end

    if dem[start] > capacity:
        return [], depart
    end = back_if_fits([start])
    if end is None:
        return [], depart
    trip = [start]
    unserved.discard(start)
    load = dem[start]
    cur = start
    while unserved:
        candidates = sorted(unserved, key=lambda j: (key[cur][j], j))
        if strict:
            candidates = candidates[:1]
        nxt = None
        for j in candidates:
            if load + dem[j] > capacity:
                continue
            e = back_if_fits(trip + [j])
            if e is not None:
                nxt, end = j, e
                break
        if nxt is None:
            break
        load += dem[nxt]
        trip.append(nxt)
        unserved.discard(nxt)
        cur = nxt
    return trip, end


def _next_type(fleet: Fleet, used: dict[str, int], n_trucks: int) -> TruckType | None:
    """Largest type with trucks left, or None when the fleet is used up."""
    limit = fleet.num_trucks
    if limit is not None and n_trucks >= limit:
        return None
    for t in reversed(fleet.type_list):
        if t.count is None or used.get(t.name, 0) < t.count:
            return t
    return None


def solve(
    inst: Instance,
    fleet: Fleet,
    multi_trip: bool = True,
    strict: bool = True,
    by: str = "km",
) -> SweepResult:
    """Run the sweep. ``by`` picks what "far" and "near" mean: 'km' or 'time'."""
    if by not in ("km", "time"):
        raise ValueError("by must be 'km' or 'time'")
    key = inst.dist if by == "km" else inst.time
    unserved = set(inst.stores)
    plan: Plan = []
    used_types: dict[str, int] = {}
    while unserved:
        ttype = _next_type(fleet, used_types, len(plan))
        if ttype is None:
            break
        cap = ttype.capacity
        far = max(unserved, key=lambda s: (key[0][s], -s))
        if inst.windows is None:
            trip = _build_trip(inst, fleet, far, unserved, fleet.max_min, key, strict, cap)
        else:
            depart = first_departure(inst, [far])
            shift_end = depart + fleet.max_min
            trip, end = _build_timed_trip(
                inst, fleet, far, unserved, depart, shift_end, key, strict, cap
            )
        if not trip:
            if cap < fleet.max_capacity:
                break  # the bigger trucks are used up; leave the rest unserved
            raise ValueError(f"store {far} cannot be served even by an empty truck with full hours")
        used_types[ttype.name] = used_types.get(ttype.name, 0) + 1
        truck = [trip]
        if inst.windows is None:
            used = trip_minutes(inst, fleet, trip)
            while multi_trip and unserved:
                left = fleet.max_min - used - fleet.reload_min
                near = min(unserved, key=lambda s: (key[0][s], s))
                nxt = _build_trip(inst, fleet, near, unserved, left, key, strict, cap)
                if not nxt:
                    break
                truck.append(nxt)
                used += fleet.reload_min + trip_minutes(inst, fleet, nxt)
        else:
            while multi_trip and unserved:
                near = min(unserved, key=lambda s: (key[0][s], s))
                nxt, nxt_end = _build_timed_trip(
                    inst,
                    fleet,
                    near,
                    unserved,
                    end + fleet.reload_min,
                    shift_end,
                    key,
                    strict,
                    cap,
                    alone_too=True,
                )
                if not nxt:
                    break
                truck.append(nxt)
                end = nxt_end
        plan.append(truck)
    return SweepResult(plan=plan, unserved=sorted(unserved))


def cluster_profile(inst: Instance, plan: Plan) -> list[dict]:
    """One row per trip: which truck, primary or secondary, mean km from warehouse.

    Printing this shows the clustering effect. The first stop of each primary
    trip is, by construction, no closer than the next truck's first stop, so
    trucks peel off clusters from the outside in. The mean distance of a
    cluster follows the same trend but not strictly, because nearest-neighbour
    can drift inwards. Secondary trips start at the store nearest the
    warehouse.
    """
    rows = []
    for k, truck in enumerate(plan):
        for n, trip in enumerate(truck):
            if not trip:
                continue
            mean_km = sum(inst.dist[0][s] for s in trip) / len(trip)
            rows.append(
                {
                    "truck": k + 1,
                    "trip": n + 1,
                    "kind": "primary" if n == 0 else "secondary",
                    "stores": len(trip),
                    "load": sum(inst.demand[s] for s in trip),
                    "first_stop_km": round(inst.dist[0][trip[0]], 1),
                    "mean_km_from_warehouse": round(mean_km, 1),
                }
            )
    return rows
