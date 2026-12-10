"""Fleet rules, feasibility checks and cost.

Vocabulary used everywhere in this package:

* a **trip** is one loop warehouse -> stores -> warehouse, stored as a list
  of store ids without the warehouse, e.g. ``[7, 3, 12]``;
* a **truck** is the list of trips one truck drives in one shift;
* a **plan** is the list of trucks.

A trip must fit the truck's capacity. A truck's shift (all its trips, plus a
reload stop at the warehouse between trips) must fit the driving-hours limit.
Shift time counts driving plus the service time spent at each store.

Two optional extensions (both off by default, and then nothing here behaves
any differently from a plain capacity-and-hours check):

* **Time windows** on the instance (``Instance.windows``). A truck that
  arrives early waits; starting service after a store's latest time is not
  allowed; the truck leaves the warehouse no earlier than it opens and must
  be back before it closes. A truck leaves as late as its windows allow
  (:func:`truck_departure`), which also gives it the shortest shift. All
  timing goes through one simulator, :func:`simulate` (and
  :func:`trip_times`, which records the details).
* **Mixed truck sizes** on the fleet (``Fleet.types``). A trip may carry up to
  the largest type's capacity, and is priced at the per-km rate of the
  smallest type that can carry it (:func:`trip_cost`). After solving,
  :func:`assign_types` gives every truck a concrete type.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from functools import cached_property
from itertools import pairwise

from .instance import Instance

Trip = list[int]
Truck = list[Trip]
Plan = list[Truck]


@dataclass(frozen=True)
class TruckType:
    """One kind of truck. ``count=None`` means as many of this type as needed.

    ``fixed_cost`` is paid once for every truck of this type that is used;
    ``cost_per_km`` for every km it drives. Units are whatever you price in.
    """

    name: str
    capacity: int
    count: int | None = None
    fixed_cost: float = 0.0
    cost_per_km: float = 1.0

    def __post_init__(self) -> None:
        if not self.name or not isinstance(self.name, str):
            raise ValueError("truck type needs a name")

        def whole(x: object) -> bool:
            return isinstance(x, int) and not isinstance(x, bool)

        if not whole(self.capacity) or self.capacity <= 0:
            raise ValueError(f"truck type {self.name}: capacity must be a positive integer")
        if self.count is not None and (not whole(self.count) or self.count < 1):
            raise ValueError(f"truck type {self.name}: count must be an integer >= 1 or None")
        for cost in (self.fixed_cost, self.cost_per_km):
            if isinstance(cost, bool) or not isinstance(cost, int | float):
                raise ValueError(f"truck type {self.name}: costs must be numbers")
            if not math.isfinite(cost) or cost < 0:
                raise ValueError(f"truck type {self.name}: costs must be finite and >= 0")


@dataclass(frozen=True)
class Fleet:
    """Truck rules. ``num_trucks=None`` means as many trucks as needed.

    ``types`` lists the truck sizes for a mixed fleet. Empty (the default)
    means one implicit type with ``capacity``, no fixed cost and a cost of 1
    per km, so cost equals km. When ``types`` is given, ``capacity`` is
    ignored; each type's ``count`` limits that type, and ``num_trucks`` (if
    set) limits the total over all types. ``max_hours``, ``service_min`` and
    ``reload_min`` apply to every type.
    """

    capacity: int = 60
    max_hours: float = 8.0
    service_min: float = 10.0
    reload_min: float = 0.0
    num_trucks: int | None = None
    types: tuple[TruckType, ...] = ()

    def __post_init__(self) -> None:
        if self.capacity <= 0:
            raise ValueError("capacity must be positive")
        if self.max_hours <= 0:
            raise ValueError("max_hours must be positive")
        if self.service_min < 0 or self.reload_min < 0:
            raise ValueError("service_min and reload_min must be >= 0")
        if self.num_trucks is not None and self.num_trucks < 1:
            raise ValueError("num_trucks must be >= 1 or None")
        if not isinstance(self.types, tuple):
            object.__setattr__(self, "types", tuple(self.types))
        if any(not isinstance(t, TruckType) for t in self.types):
            raise ValueError("types must be TruckType values")
        names = [t.name for t in self.types]
        if len(set(names)) != len(names):
            raise ValueError("truck type names must be unique")

    @property
    def max_min(self) -> float:
        return self.max_hours * 60.0

    @cached_property
    def type_list(self) -> tuple[TruckType, ...]:
        """Types from smallest to largest capacity (cheaper first on ties).

        With no ``types`` this is the one implicit type built from ``capacity``.
        """
        if not self.types:
            return (TruckType("standard", self.capacity),)
        return tuple(
            sorted(self.types, key=lambda t: (t.capacity, t.cost_per_km, t.fixed_cost, t.name))
        )

    @property
    def max_capacity(self) -> int:
        """The most one trip may carry: the largest type's capacity."""
        return self.type_list[-1].capacity

    @cached_property
    def mixed_cost(self) -> bool:
        """True when trips of different loads cost different amounts per km.

        Only then do the solvers optimise :func:`trip_cost` instead of km.
        """
        return len({t.cost_per_km for t in self.types}) > 1

    def truck_limit(self) -> int | None:
        """Most trucks in total: ``num_trucks`` and, if every type is counted,
        the sum of the counts. None means no limit."""
        limits = []
        if self.num_trucks is not None:
            limits.append(self.num_trucks)
        if self.types and all(t.count is not None for t in self.types):
            limits.append(sum(t.count for t in self.types))  # type: ignore[misc]
        return min(limits) if limits else None

    def unlimited(self) -> Fleet:
        """The same fleet with no limit on the number of trucks of any type."""
        return replace(
            self, num_trucks=None, types=tuple(replace(t, count=None) for t in self.types)
        )

    @cached_property
    def _rates(self) -> dict[int, float]:
        return {}

    def rate(self, load: int) -> float:
        """Per-km rate of the smallest type that can carry ``load`` (cached)."""
        r = self._rates.get(load)
        if r is None:
            r = self._rates[load] = self.type_for_load(load).cost_per_km
        return r

    def type_for_load(self, load: int, used: dict[str, int] | None = None) -> TruckType:
        """Smallest type that can carry ``load`` and, if ``used`` is given, still
        has trucks left. Falls back to the smallest type that fits (ignoring
        counts), and then to the largest type, so it always returns a type;
        :func:`check` reports any overrun."""
        fitting = [t for t in self.type_list if t.capacity >= load]
        if used is not None:
            for t in fitting:
                if t.count is None or used.get(t.name, 0) < t.count:
                    return t
        return fitting[0] if fitting else self.type_list[-1]


def parse_truck_types(spec: str) -> tuple[TruckType, ...]:
    """Parse ``"small:40:6:0:0.8,large:80::50:1.2"`` into truck types.

    Each comma-separated item is ``name:capacity[:count[:fixed_cost[:cost_per_km]]]``.
    A blank count means unlimited; blank costs mean 0 fixed and 1 per km.
    """
    out = []
    for item in spec.split(","):
        item = item.strip()
        if not item:
            continue
        parts = [x.strip() for x in item.split(":")]
        if len(parts) < 2 or len(parts) > 5:
            raise ValueError(f"truck type {item!r}: use name:capacity[:count[:fixed[:per_km]]]")
        parts += [""] * (5 - len(parts))
        name, cap, count, fixed, per_km = parts
        try:
            out.append(
                TruckType(
                    name=name,
                    capacity=int(cap),
                    count=int(count) if count else None,
                    fixed_cost=float(fixed) if fixed else 0.0,
                    cost_per_km=float(per_km) if per_km else 1.0,
                )
            )
        except ValueError as e:
            msg = str(e)
            if "invalid literal" in msg or "could not convert" in msg:
                msg = f"truck type {item!r}: capacity and count must be integers, costs numbers"
            raise ValueError(msg) from None
    if not out:
        raise ValueError("no truck types given")
    names = [t.name for t in out]
    if len(set(names)) != len(names):
        raise ValueError("truck type names must be unique")
    return tuple(out)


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


def trip_cost(inst: Instance, fleet: Fleet, trip: Trip) -> float:
    """Km times the per-km rate of the smallest truck type that can carry the trip.

    With the default single type this is exactly :func:`trip_km`. Fixed costs
    are per truck, not per trip, so they are not included here.
    """
    if not fleet.types:
        return trip_km(inst, trip)
    return trip_km(inst, trip) * fleet.rate(trip_load(inst, trip))


def trips_objective(inst: Instance, fleet: Fleet, trips: list[Trip]) -> float:
    """What the trip-level solvers minimise: total km, or total trip cost when
    the fleet mixes per-km rates."""
    if fleet.mixed_cost:
        return sum(trip_cost(inst, fleet, t) for t in trips)
    return sum(trip_km(inst, t) for t in trips)


# ------------------------------------------------------------ time windows


@dataclass
class TripTimes:
    """When one trip happens, from :func:`trip_times`."""

    depart: float
    starts: list[float]  # service start at each store, in trip order
    end: float  # back at the warehouse
    wait: float  # minutes spent waiting for windows to open
    late: list[tuple[int, float, float]]  # (store, service start, latest)
    late_return: bool  # back after the warehouse closes


def _walk(inst: Instance, fleet: Fleet, trip: Trip, start: float, rec: TripTimes | None):
    """The one place that turns a trip and a departure time into times.

    Drive, wait if early, serve, and so on, then drive back. Without ``rec``
    it stops at the first broken window and returns None; with ``rec`` it
    writes everything into ``rec`` and carries on (service starts late).
    """
    w = inst.windows
    tm = inst.time
    t = start
    prev = 0
    for s in trip:
        t += tm[prev][s]
        if w is not None:
            earliest, latest = w[s]
            if t < earliest:
                if rec is not None:
                    rec.wait += earliest - t
                t = earliest
            if t > latest + EPS:
                if rec is None:
                    return None
                rec.late.append((s, t, latest))
        if rec is not None:
            rec.starts.append(t)
        t += fleet.service_min
        prev = s
    t += tm[prev][0]
    if w is not None and t > w[0][1] + EPS:
        if rec is None:
            return None
        rec.late_return = True
    if rec is not None:
        rec.end = t
    return t


def simulate(inst: Instance, fleet: Fleet, trip: Trip, start: float) -> float | None:
    """Time the truck is back at the warehouse if it leaves at ``start``, or
    None if a store's window or the warehouse's closing time is broken.

    Every window feasibility check in the package goes through here.
    """
    return _walk(inst, fleet, trip, start, None)


def trip_times(inst: Instance, fleet: Fleet, trip: Trip, start: float) -> TripTimes:
    """Like :func:`simulate`, but records service starts, waiting and violations."""
    rec = TripTimes(depart=start, starts=[], end=start, wait=0.0, late=[], late_return=False)
    _walk(inst, fleet, trip, start, rec)
    return rec


def opening(inst: Instance) -> tuple[float, float]:
    """Warehouse (open, close); (0, inf) with no windows."""
    if inst.windows is None:
        return 0.0, math.inf
    return inst.windows[0]


def _latest_departure(inst: Instance, fleet: Fleet, trips: list[Trip]) -> float:
    """Latest time a truck can leave and still meet every ``latest`` bound.

    One backward pass: the truck must be back by closing time, so it must
    start service at the last store by close - drive home - service, and so
    on back to the first store, through every trip (with ``reload_min``
    between trips). Waiting is ignored here because it only ever helps a
    late departure. This gives an upper bound, not a feasibility test: the
    truck is feasible at all if and only if :func:`simulate` accepts it when
    it leaves at max(open, this bound).
    """
    w, tm = inst.windows, inst.time
    z = w[0][1]  # type: ignore[index]
    for k, trip in enumerate(reversed(trips)):
        if k:
            z -= fleet.reload_min
        nxt = 0
        for s in reversed(trip):
            z = min(w[s][1], z - tm[s][nxt] - fleet.service_min)  # type: ignore[index]
            nxt = s
        z -= tm[0][trip[0]]
    return z


def truck_departure(inst: Instance, fleet: Fleet, truck: Truck) -> float:
    """When a truck leaves for its first trip: as late as it can while every
    window on every one of its trips can still be kept, but not before the
    warehouse opens.

    With hard windows, return time minus departure time never grows when the
    truck leaves later (arriving later only cuts waiting), so this latest
    departure also gives the shortest shift. Every part of the package that
    times a truck day (packing, the checker, the sweep, the GA split) uses
    this one rule. Without windows the truck leaves at 0.
    """
    open_ = opening(inst)[0]
    trips = [t for t in truck if t]
    if inst.windows is None or not trips:
        return open_
    return max(open_, _latest_departure(inst, fleet, trips))


def first_departure(inst: Instance, fleet: Fleet, trip: Trip) -> float:
    """Departure of a trip run as a truck's only trip (see :func:`truck_departure`)."""
    return truck_departure(inst, fleet, [trip])


def truck_span(inst: Instance, fleet: Fleet, truck: Truck) -> tuple[float, float] | None:
    """(departure, last return) of a truck day, or None if a window or the
    warehouse's closing time is broken. The truck leaves at
    :func:`truck_departure` and each later trip leaves on return plus reload.
    """
    depart = truck_departure(inst, fleet, truck)
    t: float | None = None
    for trip in truck:
        if not trip:
            continue
        t = simulate(inst, fleet, trip, depart if t is None else t + fleet.reload_min)
        if t is None:
            return None
    return depart, depart if t is None else t


def trip_span(inst: Instance, fleet: Fleet, trip: Trip) -> tuple[float, float] | None:
    """(departure, return) of a trip run as a truck's only trip, or None if no
    departure time keeps every window."""
    return truck_span(inst, fleet, [trip])


def trip_fits_time(inst: Instance, fleet: Fleet, trip: Trip) -> bool:
    """A trip on its own fits the shift (and, with windows, every window)."""
    if inst.windows is None:
        return trip_minutes(inst, fleet, trip) <= fleet.max_min + EPS
    span = trip_span(inst, fleet, trip)
    return span is not None and span[1] - span[0] <= fleet.max_min + EPS


def latest_start(inst: Instance, fleet: Fleet, trip: Trip) -> float:
    """Latest departure bound of one trip (see :func:`_latest_departure`);
    infinite with no windows. Used to order trips when packing them."""
    if inst.windows is None or not trip:
        return math.inf
    return _latest_departure(inst, fleet, [trip])


def truck_times(inst: Instance, fleet: Fleet, truck: Truck) -> list[TripTimes]:
    """Times for each non-empty trip of a truck, in order. The first trip
    leaves at :func:`truck_departure`; each later one leaves when the truck
    is back plus ``reload_min``."""
    out: list[TripTimes] = []
    t = None
    for trip in truck:
        if not trip:
            continue
        start = truck_departure(inst, fleet, truck) if t is None else t + fleet.reload_min
        tt = trip_times(inst, fleet, trip, start)
        out.append(tt)
        t = tt.end
    return out


# ------------------------------------------------------------- feasibility


def trip_ok(inst: Instance, fleet: Fleet, trip: Trip) -> bool:
    """A single trip on its own fits capacity and the full shift (and windows)."""
    return trip_load(inst, trip) <= fleet.max_capacity and trip_fits_time(inst, fleet, trip)


def shift_minutes(inst: Instance, fleet: Fleet, truck: Truck) -> float:
    """Minutes from a truck's first departure to its last return.

    With windows this includes any waiting, at stores or for a window to open.
    """
    if inst.windows is not None:
        times = truck_times(inst, fleet, truck)
        return times[-1].end - times[0].depart if times else 0.0
    trips = [t for t in truck if t]
    if not trips:
        return 0.0
    return sum(trip_minutes(inst, fleet, t) for t in trips) + fleet.reload_min * (len(trips) - 1)


def assign_types(inst: Instance, fleet: Fleet, plan: Plan) -> list[TruckType | None]:
    """Give each truck a type: largest load first, smallest type that fits.

    Trucks are taken in order of their heaviest trip, biggest first, and each
    gets the smallest-capacity type that can carry that trip and still has
    trucks left. Because a truck that fits a type also fits every bigger
    type, this finds an assignment within the counts whenever one exists.
    If none is left, the truck gets the smallest type that fits anyway (or
    the largest type if nothing fits) and :func:`check` reports the overrun.
    Returns one entry per truck in plan order; empty trucks get None.
    """
    peak = [max((trip_load(inst, t) for t in truck if t), default=0) for truck in plan]
    order = sorted((k for k, truck in enumerate(plan) if any(truck)), key=lambda k: (-peak[k], k))
    used: dict[str, int] = {}
    out: list[TruckType | None] = [None] * len(plan)
    for k in order:
        t = fleet.type_for_load(peak[k], used)
        used[t.name] = used.get(t.name, 0) + 1
        out[k] = t
    return out


def pack_trips(inst: Instance, fleet: Fleet, trips: list[Trip]) -> Plan:
    """Assign trips to trucks (multi-trip) with first-fit decreasing on time.

    Each truck can take several trips as long as the shift fits. This is a
    bin-packing step; first-fit decreasing is a standard, near-optimal
    heuristic for it. Trips that do not fit even alone are still placed in
    their own truck so the checker can report them.

    With time windows or truck types the packing simulates each truck's day
    instead (see :func:`_pack_timed`).
    """
    if inst.windows is not None or fleet.types:
        return _pack_timed(inst, fleet, trips)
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


def _pack_timed(inst: Instance, fleet: Fleet, trips: list[Trip]) -> Plan:
    """Packing with windows and/or truck types.

    Trips are taken in order of their latest departure, earliest first (with
    no windows every trip ties, and the order falls back to longest first, as
    in the plain packing). A trip goes at the end of the first truck where it
    still fits: the truck's type can carry it, and the truck day with the
    trip added, timed by :func:`truck_span`, keeps every window and stays
    within the shift. Otherwise a new truck opens, of the smallest type that
    can carry the trip and still has trucks left. A trip that does not fit
    any truck goes alone, as before.
    """
    trips = [t for t in trips if t]
    loads = [trip_load(inst, t) for t in trips]
    durations = [trip_minutes(inst, fleet, t) for t in trips]
    latest = [latest_start(inst, fleet, t) for t in trips]
    order = sorted(range(len(trips)), key=lambda i: (latest[i], -durations[i], trips[i]))
    trucks: list[Truck] = []
    caps: list[int] = []
    used: dict[str, int] = {}
    for i in order:
        trip = trips[i]
        for k in range(len(trucks)):
            if loads[i] > caps[k]:
                continue
            span = truck_span(inst, fleet, trucks[k] + [trip])
            if span is not None and span[1] - span[0] <= fleet.max_min + EPS:
                trucks[k].append(trip)
                break
        else:
            t = fleet.type_for_load(loads[i], used)
            used[t.name] = used.get(t.name, 0) + 1
            trucks.append([trip])
            caps.append(t.capacity)
    return trucks


def flatten(plan: Plan) -> list[Trip]:
    return [trip for truck in plan for trip in truck if trip]


@dataclass
class Report:
    """Cost and feasibility of a plan.

    ``cost`` is the fixed cost of each truck used plus each trip's km times its
    truck's per-km rate; with the default fleet it equals ``km``.
    ``waiting_min`` (total minutes spent waiting for windows) is None when the
    instance has no windows; ``type_counts`` (trucks used per type) is None
    when the fleet has no types. ``as_row`` only shows the extra fields when
    they apply, so default rows look exactly as they always did.
    """

    km: float
    hours: float
    trucks: int
    trips: int
    feasible: bool
    problems: list[str] = field(default_factory=list)
    cost: float = 0.0
    waiting_min: float | None = None
    type_counts: dict[str, int] | None = None

    def as_row(self) -> dict:
        row = {
            "km": round(self.km, 1),
            "hours": round(self.hours, 1),
            "trucks": self.trucks,
            "trips": self.trips,
            "feasible": self.feasible,
        }
        if self.type_counts is not None:
            row["cost"] = round(self.cost, 1)
            row["types"] = dict(self.type_counts)
        if self.waiting_min is not None:
            row["wait_h"] = round(self.waiting_min / 60.0, 1)
        return row


def check(inst: Instance, fleet: Fleet, plan: Plan) -> Report:
    """Full feasibility check and cost of a plan.

    Checks: every store served exactly once, no unknown nodes, every trip
    within capacity, every truck shift within the hours limit, and the truck
    count within the fleet size if one is set.

    With time windows each truck's trips are simulated in order (first trip
    leaves at :func:`truck_departure`, later ones on return plus reload) and
    every late service start or late return is reported. With truck types,
    trucks get types from :func:`assign_types`; a trip heavier than its
    truck's type, and more trucks of a type than its count, are reported.
    Truck and trip numbers in messages count from 0.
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
    clean = [[[s for s in t if s in valid] for t in tr] for tr in trucks_used]
    types: list[TruckType] | None = None
    if fleet.types:
        # A truck holding only unknown ids has no load; give it the smallest type.
        types = [t or fleet.type_list[0] for t in assign_types(inst, fleet, clean)]
    waiting = 0.0
    for k, truck in enumerate(trucks_used):
        cap = fleet.capacity if types is None else types[k].capacity
        label = "" if types is None else f" ({types[k].name})"
        for trip in truck:
            if not trip:
                continue
            load = trip_load(inst, [s for s in trip if s in valid])
            if load > cap:
                problems.append(f"truck {k}{label}: trip load {load} > capacity {cap}")
        if inst.windows is not None:
            close = opening(inst)[1]
            for n, tt in enumerate(truck_times(inst, fleet, clean[k])):
                waiting += tt.wait
                for s, start, latest in tt.late:
                    problems.append(
                        f"truck {k} trip {n}: store {s} service starts {start:.1f} "
                        f"> latest {latest:.1f}"
                    )
                if tt.late_return:
                    problems.append(
                        f"truck {k} trip {n}: back at warehouse {tt.end:.1f} > close {close:.1f}"
                    )
        mins = shift_minutes(inst, fleet, clean[k])
        if mins > fleet.max_min + 1e-6:
            problems.append(f"truck {k}: shift {mins:.1f} min > limit {fleet.max_min:.1f} min")
    if fleet.num_trucks is not None and len(trucks_used) > fleet.num_trucks:
        problems.append(f"{len(trucks_used)} trucks used > fleet of {fleet.num_trucks}")

    trips = flatten(clean)
    km = sum(trip_km(inst, t) for t in trips)
    cost = km
    type_counts = None
    if types is not None:
        type_counts = {t.name: 0 for t in fleet.types}
        cost = 0.0
        for truck, tt in zip(clean, types, strict=True):
            type_counts[tt.name] += 1
            cost += tt.fixed_cost + tt.cost_per_km * sum(trip_km(inst, t) for t in truck)
        for t in fleet.types:
            if t.count is not None and type_counts[t.name] > t.count:
                problems.append(f"{type_counts[t.name]} {t.name} trucks used > count {t.count}")
    return Report(
        km=km,
        hours=sum(shift_minutes(inst, fleet, tr) for tr in clean) / 60.0,
        trucks=len(trucks_used),
        trips=len(trips),
        feasible=not problems,
        problems=problems,
        cost=cost,
        waiting_min=waiting if inst.windows is not None else None,
        type_counts=type_counts,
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
