"""Every solver with time windows and mixed truck sizes.

Property tests: on random small instances with windows and two truck types,
every method returns a plan that passes the checker, or raises a clear error
when the instance cannot be solved at all.
"""

import random

import pytest

from routeopt import alns, farthest_first, ga, local_search, savings
from routeopt.evaluate import (
    Fleet,
    TruckType,
    check,
    flatten,
    pack_trips,
    total_km,
    trip_cost,
    trip_ok,
    trips_objective,
)
from routeopt.instance import generate

TYPES = (
    TruckType("small", capacity=25, count=3, fixed_cost=0.0, cost_per_km=0.8),
    TruckType("large", capacity=45, count=None, fixed_cost=30.0, cost_per_km=1.3),
)


def all_methods(inst, fleet):
    return {
        "farthest": farthest_first.solve(inst, fleet).plan,
        "farthest-relaxed-time": farthest_first.solve(inst, fleet, strict=False, by="time").plan,
        "farthest-single": farthest_first.solve(inst, fleet, multi_trip=False).plan,
        "savings": savings.solve(inst, fleet),
        "farthest-ls": pack_trips(
            inst,
            fleet,
            local_search.improve(inst, fleet, flatten(farthest_first.solve(inst, fleet).plan)),
        ),
        "savings-ls": pack_trips(
            inst, fleet, local_search.improve(inst, fleet, savings.solve_trips(inst, fleet))
        ),
        "ga": ga.solve(inst, fleet, pop_size=8, generations=6, seed=1).plan(inst, fleet),
        "alns": alns.solve(inst, fleet, iterations=120, seed=1).plan(inst, fleet),
    }


@pytest.mark.parametrize("seed", range(12))
def test_every_solver_is_feasible_with_windows_and_types(seed):
    rng = random.Random(seed)
    inst = generate(
        rng.randint(10, 22),
        seed=seed,
        windows=rng.choice([0.3, 0.6, 1.0]),
        asymmetric=rng.choice([0.0, 0.2]),
        day_hours=rng.choice([8.0, 10.0]),
    )
    fleet = Fleet(max_hours=rng.choice([6.0, 8.0]), reload_min=rng.choice([0.0, 20.0]), types=TYPES)
    for name, plan in all_methods(inst, fleet).items():
        rep = check(inst, fleet, plan)
        assert rep.feasible, (name, rep.problems)
        assert rep.cost > 0 and rep.waiting_min is not None


@pytest.mark.parametrize("seed", range(3))
def test_every_solver_is_feasible_with_windows_only(seed):
    inst = generate(18, seed=seed, windows=0.5)
    fleet = Fleet(capacity=35, reload_min=15)
    for name, plan in all_methods(inst, fleet).items():
        rep = check(inst, fleet, plan)
        assert rep.feasible, (name, rep.problems)


@pytest.mark.parametrize("seed", range(3))
def test_every_solver_is_feasible_with_types_only(seed):
    inst = generate(18, seed=seed)
    fleet = Fleet(max_hours=6, types=TYPES)
    for name, plan in all_methods(inst, fleet).items():
        rep = check(inst, fleet, plan)
        assert rep.feasible, (name, rep.problems)


def test_impossible_window_raises_a_clear_error():
    inst = generate(10, seed=1, windows=0.0)
    s = 3
    inst.windows[s] = (0.0, inst.time[0][s] / 2)  # cannot be reached in time
    fleet = Fleet(types=TYPES)
    with pytest.raises(ValueError, match=f"store {s}"):
        farthest_first.solve(inst, fleet)
    with pytest.raises(ValueError, match=f"store {s}"):
        savings.solve_trips(inst, fleet)
    with pytest.raises(ValueError):
        ga.solve(inst, fleet, pop_size=4, generations=1)
    with pytest.raises(ValueError):
        alns.solve(inst, fleet, iterations=5)


def test_store_heavier_than_every_type_raises():
    inst = generate(8, seed=2)
    inst.demand[4] = 50  # larger than the large type (45)
    fleet = Fleet(types=TYPES)
    with pytest.raises(ValueError, match="store 4"):
        farthest_first.solve(inst, fleet)
    with pytest.raises(ValueError, match="store 4"):
        savings.solve_trips(inst, fleet)


def _all_cuts_best(inst, fleet, tour):
    n = len(tour)
    best = float("inf")
    for mask in range(1 << (n - 1)):
        trips, start = [], 0
        for k in range(n - 1):
            if mask >> k & 1:
                trips.append(tour[start : k + 1])
                start = k + 1
        trips.append(tour[start:])
        if all(trip_ok(inst, fleet, t) for t in trips):
            best = min(best, sum(trip_cost(inst, fleet, t) for t in trips))
    return best


@pytest.mark.parametrize("seed", range(6))
def test_split_is_optimal_with_windows_and_mixed_rates(seed):
    inst = generate(9, seed=seed, windows=0.7, asymmetric=0.2)
    fleet = Fleet(max_hours=4, service_min=10, types=TYPES)
    tour = inst.stores
    random.Random(seed).shuffle(tour)
    cost, trips = ga.split(inst, fleet, tour)
    assert cost == pytest.approx(_all_cuts_best(inst, fleet, tour))
    assert [s for t in trips for s in t] == tour
    assert all(trip_ok(inst, fleet, t) for t in trips)


def test_mixed_rates_make_solvers_optimise_cost_not_km():
    # Cheap small trucks, expensive big ones: the cost-optimal trips are smaller.
    inst = generate(25, seed=5)
    cheap_small = Fleet(
        types=(TruckType("small", 20, cost_per_km=0.5), TruckType("big", 60, cost_per_km=3.0))
    )
    km_only = Fleet(capacity=60)
    by_cost = local_search.improve(inst, cheap_small, savings.solve_trips(inst, cheap_small))
    by_km = local_search.improve(inst, km_only, savings.solve_trips(inst, km_only))
    assert trips_objective(inst, cheap_small, by_cost) < trips_objective(inst, cheap_small, by_km)
    assert total_km(inst, by_cost) > total_km(inst, by_km)


def test_ga_and_alns_report_km_and_cost():
    inst = generate(15, seed=3, windows=0.4)
    fleet = Fleet(types=TYPES)
    g = ga.solve(inst, fleet, pop_size=6, generations=4, seed=0)
    a = alns.solve(inst, fleet, iterations=60, seed=0)
    for res in (g, a):
        assert res.km == pytest.approx(total_km(inst, res.trips))
        assert res.cost == pytest.approx(trips_objective(inst, fleet, res.trips))
        assert res.history[-1] == pytest.approx(min(res.history))
    plain = ga.solve(generate(15, seed=3), Fleet(), pop_size=6, generations=4, seed=0)
    assert plain.cost == plain.km


def test_local_search_never_worse_in_cost_and_feasible():
    inst = generate(30, seed=8, windows=0.5)
    fleet = Fleet(reload_min=10, types=TYPES)
    start = savings.solve_trips(inst, fleet)
    out = local_search.improve(inst, fleet, start)
    assert trips_objective(inst, fleet, out) <= trips_objective(inst, fleet, start) + 1e-9
    assert all(trip_ok(inst, fleet, t) for t in out)
    assert sorted(s for t in out for s in t) == inst.stores


def test_farthest_first_stops_when_every_type_is_used_up():
    inst = generate(40, seed=7)
    fleet = Fleet(types=(TruckType("a", 30, count=1), TruckType("b", 50, count=1)), max_hours=4)
    res = farthest_first.solve(inst, fleet)
    assert len(res.plan) <= 2
    assert res.unserved
    served = {s for truck in res.plan for trip in truck for s in trip}
    assert served | set(res.unserved) == set(inst.stores)


@pytest.mark.parametrize("multi_trip", [False, True])
def test_farthest_first_skips_stores_too_heavy_for_the_trucks_left(multi_trip):
    # One large truck and many small ones. Once the large truck is used, the
    # sweep must go on serving the stores a small truck can carry.
    inst = generate(30, seed=0, demand_range=(5, 40))
    fleet = Fleet(types=(TruckType("small", 30, count=20), TruckType("large", 80, count=1)))
    res = farthest_first.solve(inst, fleet, multi_trip=multi_trip)
    assert res.unserved
    assert all(inst.demand[s] > 30 for s in res.unserved)
    rep = check(inst, fleet, res.plan)
    assert [p for p in rep.problems if "not served" not in p] == []
    assert rep.type_counts["large"] == 1
