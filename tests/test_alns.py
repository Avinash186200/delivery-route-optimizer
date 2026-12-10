import itertools
import math
import random

import pytest

from routeopt import alns, savings
from routeopt.evaluate import Fleet, check, total_km, trip_ok
from routeopt.instance import generate


@pytest.mark.parametrize("name", sorted(alns.DESTROY))
def test_destroy_returns_distinct_stores(name, inst40, fleet):
    trips = savings.solve_trips(inst40, fleet)
    removed = alns.DESTROY[name](inst40, trips, 8, random.Random(0))
    assert len(removed) == len(set(removed)) == 8
    assert set(removed) <= set(inst40.stores)


def test_worst_removal_prefers_expensive_stores(inst40, fleet):
    trips = savings.solve_trips(inst40, fleet)
    d = inst40.dist

    def gain(u):
        for t in trips:
            if u in t:
                k = t.index(u)
                a = t[k - 1] if k else 0
                b = t[k + 1] if k + 1 < len(t) else 0
                return d[a][u] + d[u][b] - d[a][b]

    worst = alns.destroy_worst(inst40, trips, 5, random.Random(0), p=50.0)
    others = [s for s in inst40.stores if s not in worst]
    assert sum(map(gain, worst)) / 5 > sum(map(gain, others)) / len(others)


def test_related_removal_picks_nearby_stores(inst40, fleet):
    trips = savings.solve_trips(inst40, fleet)
    removed = alns.destroy_related(inst40, trips, 6, random.Random(1), p=50.0)
    d = inst40.dist
    within = sum(d[a][b] for a in removed for b in removed if a != b) / 30
    overall = sum(d[a][b] for a in inst40.stores for b in inst40.stores if a != b) / (40 * 39)
    assert within < overall


@pytest.mark.parametrize("name", sorted(alns.REPAIR))
def test_repair_reinserts_everything_feasibly(name, inst40):
    fleet = Fleet(capacity=40, max_hours=5)
    trips = savings.solve_trips(inst40, fleet)
    rng = random.Random(2)
    removed = alns.destroy_random(inst40, trips, 12, rng)
    partial = [[s for s in t if s not in removed] for t in trips]
    state = alns._State(inst40, fleet, partial)
    alns.REPAIR[name](state, removed, rng)
    assert sorted(s for t in state.trips for s in t) == inst40.stores
    assert all(trip_ok(inst40, fleet, t) for t in state.trips)


def test_regret_handles_tight_capacity_and_hours(tiny):
    # Store 5 fits in few places; regret-2 must still place every store feasibly.
    fleet = Fleet(capacity=10, max_hours=2.5, service_min=5)
    state = alns._State(tiny, fleet, [[3], [1, 2]])
    alns.repair_regret2(state, [4, 5, 6], random.Random(0))
    assert all(trip_ok(tiny, fleet, t) for t in state.trips)
    assert sorted(s for t in state.trips for s in t) == tiny.stores


def test_alns_finds_the_optimum_on_tiny(tiny, tiny_fleet, brute_force_km):
    res = alns.solve(tiny, tiny_fleet, iterations=300, seed=0, polish=False)
    assert res.km == pytest.approx(brute_force_km(tiny, tiny_fleet))


def test_alns_improves_its_start_and_stays_feasible(inst40, fleet):
    start = savings.solve_trips(inst40, fleet)
    res = alns.solve(inst40, fleet, iterations=300, seed=1, initial=start, polish=False)
    assert res.km <= total_km(inst40, start) + 1e-9
    assert all(b <= a + 1e-9 for a, b in itertools.pairwise(res.history))
    assert check(inst40, fleet, res.plan(inst40, fleet)).feasible


def test_weights_adapt(inst40, fleet):
    res = alns.solve(inst40, fleet, iterations=400, seed=2, segment=50)
    assert set(res.weights) == {
        "destroy:random",
        "destroy:worst",
        "destroy:related",
        "repair:greedy",
        "repair:regret2",
    }
    assert len(set(res.weights.values())) > 1


def test_asymmetric_feasible_and_deterministic():
    inst = generate(35, seed=6, asymmetric=0.25)
    fleet = Fleet(capacity=40, max_hours=5, reload_min=15)
    a = alns.solve(inst, fleet, iterations=200, seed=3)
    b = alns.solve(inst, fleet, iterations=200, seed=3)
    assert a.trips == b.trips
    assert check(inst, fleet, a.plan(inst, fleet)).feasible


def _plane_instance(points):
    from routeopt.instance import Instance

    d = [[math.dist(a, b) for b in points] for a in points]
    return Instance("plane", [0] + [1] * (len(points) - 1), d, [list(r) for r in d])


@pytest.mark.parametrize("name, first", [("greedy", 3), ("regret2", 4)])
def test_insertion_order_greedy_vs_regret(name, first):
    # Store 3 sits by the warehouse: cheap anywhere, so its regret is near zero.
    # Store 4 sits next to store 1: cheap in trip [1], costly anywhere else.
    inst = _plane_instance([(0, 0), (10, 0), (-10, 0), (0, 1), (10, 3)])
    fleet = Fleet(capacity=10, max_hours=100, service_min=0)
    state = alns._State(inst, fleet, [[1], [2]])
    order = []
    real_insert = state.insert

    def spy(u, r, k):
        order.append(u)
        real_insert(u, r, k)

    state.insert = spy
    alns.REPAIR[name](state, [3, 4], random.Random(0))
    assert order[0] == first
    assert any(1 in t and 4 in t for t in state.trips)


def test_start_temperature_accepts_five_percent_worse_half_the_time():
    t0 = alns.start_temperature(1000.0, 0.05)
    assert math.exp(-50.0 / t0) == pytest.approx(0.5)
    assert alns.start_temperature(0.0, 0.05) == 1.0
