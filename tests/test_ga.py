import itertools
import random

import pytest

from routeopt import farthest_first, ga
from routeopt.evaluate import Fleet, check, flatten, total_km, trip_ok
from routeopt.instance import generate


def all_cuts_best(inst, fleet, tour):
    """Best km over every way to cut the tour into feasible consecutive trips."""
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
            best = min(best, total_km(inst, trips))
    return best


@pytest.mark.parametrize("seed", range(5))
def test_split_is_optimal_for_the_tour(seed):
    inst = generate(9, seed=seed, asymmetric=0.2)
    fleet = Fleet(capacity=25, max_hours=5, service_min=10)
    tour = inst.stores
    random.Random(seed).shuffle(tour)
    km, trips = ga.split(inst, fleet, tour)
    assert km == pytest.approx(all_cuts_best(inst, fleet, tour))
    assert [s for t in trips for s in t] == tour
    assert all(trip_ok(inst, fleet, t) for t in trips)


def test_split_raises_when_a_store_cannot_fit(tiny):
    with pytest.raises(ValueError):
        ga.split(tiny, Fleet(capacity=3, max_hours=8), tiny.stores)


def test_order_crossover_keeps_a_permutation():
    rng = random.Random(0)
    p1, p2 = list(range(1, 21)), list(range(20, 0, -1))
    for _ in range(200):
        child = ga.order_crossover(p1, p2, rng)
        assert sorted(child) == p1


def test_order_crossover_copies_a_slice_of_parent_one():
    class FixedCut(random.Random):
        def sample(self, population, k):
            return [2, 5]

    child = ga.order_crossover([1, 2, 3, 4, 5, 6, 7], [7, 6, 5, 4, 3, 2, 1], FixedCut())
    assert child[2:5] == [3, 4, 5]
    # p2 read from just after the slice, wrapping: 2, 1, 7, 6 (5, 4, 3 already taken),
    # written into the free slots also starting just after the slice.
    assert child == [7, 6, 3, 4, 5, 2, 1]


@pytest.mark.parametrize("op", [ga.swap_mutation, ga.inversion_mutation])
def test_mutations_keep_a_permutation(op):
    rng = random.Random(1)
    tour = list(range(1, 16))
    for _ in range(100):
        out = op(tour, rng)
        assert sorted(out) == tour


def test_ga_finds_the_optimum_on_tiny(tiny, tiny_fleet, brute_force_km):
    res = ga.solve(tiny, tiny_fleet, pop_size=20, generations=40, seed=0)
    assert res.km == pytest.approx(brute_force_km(tiny, tiny_fleet))
    assert check(tiny, tiny_fleet, res.plan(tiny, tiny_fleet)).feasible


def test_ga_never_worse_than_its_farthest_first_seed(inst40, fleet):
    seed_km = total_km(inst40, flatten(farthest_first.solve(inst40, fleet).plan))
    res = ga.solve(inst40, fleet, pop_size=12, generations=15, p_educate=0.0, seed=2)
    assert res.km <= seed_km + 1e-9
    assert check(inst40, fleet, res.plan(inst40, fleet)).feasible


def test_history_never_gets_worse(inst40, fleet):
    res = ga.solve(inst40, fleet, pop_size=12, generations=20, seed=3)
    assert all(b <= a + 1e-9 for a, b in itertools.pairwise(res.history))
    assert res.km == pytest.approx(res.history[-1])


def test_same_seed_same_answer(inst40, fleet):
    a = ga.solve(inst40, fleet, pop_size=10, generations=8, seed=5)
    b = ga.solve(inst40, fleet, pop_size=10, generations=8, seed=5)
    assert a.trips == b.trips


def test_asymmetric_feasible():
    inst = generate(35, seed=4, asymmetric=0.25)
    fleet = Fleet(capacity=40, max_hours=5, reload_min=15)
    res = ga.solve(inst, fleet, pop_size=10, generations=10, seed=0)
    assert check(inst, fleet, res.plan(inst, fleet)).feasible


def test_bad_parameters(tiny, tiny_fleet):
    with pytest.raises(ValueError):
        ga.solve(tiny, tiny_fleet, pop_size=1)
