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
"""

from __future__ import annotations

from dataclasses import dataclass

from .evaluate import EPS, Fleet, Plan, Trip, trip_minutes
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
) -> Trip:
    """Nearest-neighbour trip from ``start``; empty if ``start`` does not fit."""
    t, dem = inst.time, inst.demand
    if dem[start] > fleet.capacity:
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
            fits_load = load + dem[j] <= fleet.capacity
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
    while unserved and (fleet.num_trucks is None or len(plan) < fleet.num_trucks):
        far = max(unserved, key=lambda s: (key[0][s], -s))
        trip = _build_trip(inst, fleet, far, unserved, fleet.max_min, key, strict)
        if not trip:
            raise ValueError(
                f"store {far} cannot be served even by an empty truck with full hours"
            )
        truck = [trip]
        used = trip_minutes(inst, fleet, trip)
        while multi_trip and unserved:
            left = fleet.max_min - used - fleet.reload_min
            near = min(unserved, key=lambda s: (key[0][s], s))
            nxt = _build_trip(inst, fleet, near, unserved, left, key, strict)
            if not nxt:
                break
            truck.append(nxt)
            used += fleet.reload_min + trip_minutes(inst, fleet, nxt)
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
