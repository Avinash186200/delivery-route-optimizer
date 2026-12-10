"""Fleet rules, feasibility checks and cost.

Vocabulary used everywhere in this package:

* a **trip** is one loop warehouse -> stores -> warehouse, stored as a list
  of store ids without the warehouse, e.g. ``[7, 3, 12]``;
* a **truck** is the list of trips one truck drives in one shift;
* a **plan** is the list of trucks.

A trip must fit the truck's capacity. A truck's shift (all its trips, plus a
reload stop at the warehouse between trips) must fit the driving-hours limit.
Shift time counts driving plus the service time spent at each store.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import pairwise

from .instance import Instance

Trip = list[int]
Truck = list[Trip]
Plan = list[Truck]


@dataclass(frozen=True)
class Fleet:
    """Truck rules. ``num_trucks=None`` means as many trucks as needed."""

    capacity: int = 60
    max_hours: float = 8.0
    service_min: float = 10.0
    reload_min: float = 0.0
    num_trucks: int | None = None

    def __post_init__(self) -> None:
        if self.capacity <= 0:
            raise ValueError("capacity must be positive")
        if self.max_hours <= 0:
            raise ValueError("max_hours must be positive")
        if self.service_min < 0 or self.reload_min < 0:
            raise ValueError("service_min and reload_min must be >= 0")
        if self.num_trucks is not None and self.num_trucks < 1:
            raise ValueError("num_trucks must be >= 1 or None")

    @property
    def max_min(self) -> float:
        return self.max_hours * 60.0


EPS = 1e-9


def trip_km(inst: Instance, trip: Trip) -> float:
    if not trip:
        return 0.0
    d = inst.dist
    total = d[0][trip[0]] + d[trip[-1]][0]
    for a, b in pairwise(trip):
        total += d[a][b]
    return total


def trip_minutes(inst: Instance, fleet: Fleet, trip: Trip) -> float:
    """Driving minutes plus service minutes for one trip."""
    if not trip:
        return 0.0
    t = inst.time
    total = t[0][trip[0]] + t[trip[-1]][0]
    for a, b in pairwise(trip):
        total += t[a][b]
    return total + fleet.service_min * len(trip)


def trip_load(inst: Instance, trip: Trip) -> int:
    return sum(inst.demand[s] for s in trip)


def trip_ok(inst: Instance, fleet: Fleet, trip: Trip) -> bool:
    """A single trip on its own fits capacity and the full shift."""
    return (
        trip_load(inst, trip) <= fleet.capacity
        and trip_minutes(inst, fleet, trip) <= fleet.max_min + EPS
    )


def shift_minutes(inst: Instance, fleet: Fleet, truck: Truck) -> float:
    trips = [t for t in truck if t]
    if not trips:
        return 0.0
    return sum(trip_minutes(inst, fleet, t) for t in trips) + fleet.reload_min * (len(trips) - 1)


def pack_trips(inst: Instance, fleet: Fleet, trips: list[Trip]) -> Plan:
    """Assign trips to trucks (multi-trip) with first-fit decreasing on time.

    Each truck can take several trips as long as the shift fits. This is a
    bin-packing step; first-fit decreasing is a standard, near-optimal
    heuristic for it. Trips that do not fit even alone are still placed in
    their own truck so the checker can report them.
    """
    trips = [t for t in trips if t]
    durations = [trip_minutes(inst, fleet, t) for t in trips]
    order = sorted(range(len(trips)), key=lambda i: (-durations[i], trips[i]))
    trucks: list[Truck] = []
    used: list[float] = []
    for i in order:
        dur = durations[i]
        for k in range(len(trucks)):
            if used[k] + fleet.reload_min + dur <= fleet.max_min + EPS:
                trucks[k].append(trips[i])
                used[k] += fleet.reload_min + dur
                break
        else:
            trucks.append([trips[i]])
            used.append(dur)
    return trucks


def flatten(plan: Plan) -> list[Trip]:
    return [trip for truck in plan for trip in truck if trip]


@dataclass
class Report:
    km: float
    hours: float
    trucks: int
    trips: int
    feasible: bool
    problems: list[str] = field(default_factory=list)

    def as_row(self) -> dict:
        return {
            "km": round(self.km, 1),
            "hours": round(self.hours, 1),
            "trucks": self.trucks,
            "trips": self.trips,
            "feasible": self.feasible,
        }


def check(inst: Instance, fleet: Fleet, plan: Plan) -> Report:
    """Full feasibility check and cost of a plan.

    Checks: every store served exactly once, no unknown nodes, every trip
    within capacity, every truck shift within the hours limit, and the truck
    count within the fleet size if one is set.
    """
    shape = _shape_problem(plan)
    if shape:
        return Report(km=0.0, hours=0.0, trucks=0, trips=0, feasible=False, problems=[shape])
    problems: list[str] = []
    seen: dict[int, int] = {}
    valid = set(inst.stores)
    for truck in plan:
        for trip in truck:
            for s in trip:
                if s not in valid:
                    problems.append(f"unknown node {s} in a trip")
                seen[s] = seen.get(s, 0) + 1
    for s in inst.stores:
        c = seen.get(s, 0)
        if c == 0:
            problems.append(f"store {s} not served")
        elif c > 1:
            problems.append(f"store {s} served {c} times")

    trucks_used = [tr for tr in plan if any(tr)]
    for k, truck in enumerate(trucks_used):
        for trip in truck:
            if not trip:
                continue
            load = trip_load(inst, [s for s in trip if s in valid])
            if load > fleet.capacity:
                problems.append(f"truck {k}: trip load {load} > capacity {fleet.capacity}")
        mins = shift_minutes(inst, fleet, [[s for s in t if s in valid] for t in truck])
        if mins > fleet.max_min + 1e-6:
            problems.append(f"truck {k}: shift {mins:.1f} min > limit {fleet.max_min:.1f} min")
    if fleet.num_trucks is not None and len(trucks_used) > fleet.num_trucks:
        problems.append(f"{len(trucks_used)} trucks used > fleet of {fleet.num_trucks}")

    clean = [[[s for s in t if s in valid] for t in tr] for tr in trucks_used]
    trips = flatten(clean)
    return Report(
        km=sum(trip_km(inst, t) for t in trips),
        hours=sum(shift_minutes(inst, fleet, tr) for tr in clean) / 60.0,
        trucks=len(trucks_used),
        trips=len(trips),
        feasible=not problems,
        problems=problems,
    )


def _shape_problem(plan: object) -> str | None:
    """A plan must be a list of trucks, each a list of trips, each a list of int ids."""
    if not isinstance(plan, list):
        return "plan must be a list of trucks"
    for k, truck in enumerate(plan):
        if not isinstance(truck, list):
            return f"truck {k} must be a list of trips"
        for n, trip in enumerate(truck):
            if not isinstance(trip, list):
                return f"truck {k} trip {n} must be a list of store ids"
            for s in trip:
                if isinstance(s, bool) or not isinstance(s, int):
                    return f"truck {k} trip {n}: store id {s!r} is not an integer"
    return None


def total_km(inst: Instance, trips: list[Trip]) -> float:
    return sum(trip_km(inst, t) for t in trips if t)
