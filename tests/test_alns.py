import itertools
import math
import random

import pytest

from routeopt import alns, savings
from routeopt.evaluate import Fleet, TruckType, check, total_km, trip_ok
from routeopt.instance import Instance, generate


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


def _shortcut_instance():
    # Times: store 1 is a shortcut to stores 2 and 3, so [1, 2, 3] takes 40
    # minutes but [2, 3] takes 70. Km: store 1 is out of the way, so dropping it
    # looks cheaper. Each store alone fits the 1 h shift.
    t = [[0, 10, 50, 40], [10, 0, 10, 99], [10, 99, 0, 10], [10, 99, 99, 0]]
    d = [[0, 1, 3, 3], [1, 0, 10, 10], [3, 10, 0, 1], [3, 10, 1, 0]]
    return Instance("shortcut", [0, 1, 1, 1], d, t), Fleet(capacity=10, max_hours=1, service_min=0)


def test_drop_broken_trips_returns_their_stores():
    inst, fleet = _shortcut_instance()
    partial, removed = [[2, 3], [1]], [4]
    alns.drop_broken_trips(inst, fleet, partial, removed)
    assert partial == [[], [1]]
    assert removed == [4, 2, 3]


@pytest.mark.parametrize("seed", range(10))
def test_destroy_never_leaves_a_broken_trip_behind(seed):
    # Without re-checking after destroy, removing store 1 leaves [2, 3], which
    # is cheaper in km and is kept although it breaks the shift.
    inst, fleet = _shortcut_instance()
    res = alns.solve(inst, fleet, iterations=30, seed=seed, initial=[[1, 2, 3]], polish=False)
    assert all(trip_ok(inst, fleet, t) for t in res.trips)


# A random case where a destroy step used to leave a trip whose shift grew past
# the limit (windows, asymmetric times, 3 h shift).
FUZZ_1126 = {
    "name": "synthetic-n6-s21461-asym-tw50",
    "demand": [0, 12, 5, 9, 7, 3, 10],
    "dist_km": [
        [0.0, 43.687, 41.141, 37.435, 45.64, 42.129, 49.229],
        [43.687, 0.0, 81.965, 78.574, 85.641, 85.121, 92.877],
        [41.141, 81.965, 0.0, 3.767, 5.099, 11.114, 22.185],
        [37.435, 78.574, 3.767, 0.0, 8.737, 10.939, 22.35],
        [45.64, 85.641, 5.099, 8.737, 0.0, 14.493, 24.568],
        [42.129, 85.121, 11.114, 10.939, 14.493, 0.0, 11.411],
        [49.229, 92.877, 22.185, 22.35, 24.568, 11.411, 0.0],
    ],
    "time_min": [
        [0.0, 78.384, 74.9, 47.878, 78.504, 52.56, 82.034],
        [60.794, 0.0, 132.262, 151.838, 123.274, 189.041, 125.248],
        [58.084, 121.036, 0.0, 6.607, 6.275, 19.365, 36.317],
        [81.041, 136.194, 5.17, 0.0, 19.053, 16.344, 27.094],
        [92.59, 162.139, 6.63, 18.51, 0.0, 18.521, 30.036],
        [78.485, 152.934, 22.929, 24.014, 17.455, 0.0, 19.508],
        [67.264, 195.156, 32.961, 41.892, 52.115, 25.33, 0.0],
    ],
    "coords": [
        [19.0, 73.0],
        [18.700849, 72.954611],
        [19.264423, 72.888565],
        [19.242222, 72.903024],
        [19.286414, 72.859349],
        [19.289617, 72.965519],
        [19.33934, 73.030489],
    ],
    "windows": [
        [0.0, 480.0],
        [179.7, 403.9],
        [256.8, 388.4],
        [0.0, 480.0],
        [0.0, 480.0],
        [229.4, 354.4],
        [0.0, 480.0],
    ],
}


@pytest.mark.parametrize("polish", [False, True])
def test_fuzz_case_1126_stays_feasible(polish):
    inst = Instance.from_dict(FUZZ_1126)
    fleet = Fleet(
        capacity=60,
        max_hours=3,
        service_min=5,
        reload_min=20,
        types=(TruckType("s", 20, None, 0, 0.7), TruckType("l", 80, None, 40, 1.3)),
    )
    res = alns.solve(inst, fleet, iterations=400, seed=126, polish=polish)
    assert all(trip_ok(inst, fleet, t) for t in res.trips)
    assert check(inst, fleet, res.plan(inst, fleet)).feasible
