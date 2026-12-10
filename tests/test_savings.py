import pytest

from routeopt import savings
from routeopt.evaluate import Fleet, check, total_km
from routeopt.instance import generate


@pytest.mark.parametrize("asym", [0.0, 0.2])
@pytest.mark.parametrize("seed", range(4))
def test_feasible(seed, asym):
    inst = generate(60, seed=seed, asymmetric=asym)
    fleet = Fleet(capacity=50, max_hours=6, service_min=12, reload_min=15)
    plan = savings.solve(inst, fleet)
    assert check(inst, fleet, plan).feasible


def test_beats_one_trip_per_store(inst40, fleet):
    trips = savings.solve_trips(inst40, fleet)
    singles = [[s] for s in inst40.stores]
    assert total_km(inst40, trips) < 0.6 * total_km(inst40, singles)
    assert len(trips) < len(singles)


def test_tiny_respects_capacity(tiny, tiny_fleet):
    trips = savings.solve_trips(tiny, tiny_fleet)
    assert sorted(s for t in trips for s in t) == tiny.stores
    assert check(tiny, tiny_fleet, [[t] for t in trips]).feasible


def test_huge_capacity_and_hours_gives_one_trip(inst40):
    fleet = Fleet(capacity=10_000, max_hours=1000)
    assert len(savings.solve_trips(inst40, fleet)) == 1


def test_deterministic(inst40, fleet):
    assert savings.solve_trips(inst40, fleet) == savings.solve_trips(inst40, fleet)


def test_unservable_store_raises(tiny):
    with pytest.raises(ValueError):
        savings.solve_trips(tiny, Fleet(capacity=100, max_hours=1.0))
