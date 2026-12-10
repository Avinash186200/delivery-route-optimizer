import pytest

from routeopt import farthest_first, local_search, savings
from routeopt.evaluate import Fleet, check, flatten, pack_trips, total_km, trip_km
from routeopt.instance import Instance, generate


def line_instance():
    # Warehouse at 0 and four stores on a line at 1, 2, 3, 4 km.
    pos = [0, 1, 2, 3, 4]
    d = [[float(abs(a - b)) for b in pos] for a in pos]
    return Instance("line", [0, 1, 1, 1, 1], d, [[2 * x for x in row] for row in d])


def test_two_opt_untangles():
    inst = line_instance()
    fleet = Fleet(capacity=10, max_hours=8, service_min=0)
    trip = local_search.two_opt(inst, fleet, [1, 3, 2, 4])
    assert trip_km(inst, trip) == 8.0


def test_or_opt_moves_a_chain():
    inst = line_instance()
    fleet = Fleet(capacity=10, max_hours=8, service_min=0)
    trip = local_search.or_opt(inst, fleet, [2, 3, 1, 4])
    assert trip_km(inst, trip) == 8.0


def test_relocate_and_swap_merge_trips():
    inst = line_instance()
    fleet = Fleet(capacity=10, max_hours=8, service_min=0)
    trips = local_search.improve(inst, fleet, [[1, 4], [2, 3]])
    assert total_km(inst, trips) == 8.0


def test_moves_respect_capacity():
    inst = line_instance()
    fleet = Fleet(capacity=2, max_hours=8, service_min=0)
    trips = local_search.improve(inst, fleet, [[1, 4], [2, 3]])
    assert all(len(t) <= 2 for t in trips)
    assert total_km(inst, trips) == 12.0  # best with two stores per trip: [1,2] and [3,4]


def test_moves_respect_time():
    inst = line_instance()
    # 20 minutes per trip: [3, 4] (16 min) fits, [1, 2, 3, 4] (16 min + service) does not.
    fleet = Fleet(capacity=10, max_hours=20 / 60, service_min=2)
    trips = local_search.improve(inst, fleet, [[1], [2], [3], [4]])
    assert check(inst, fleet, [[t] for t in trips]).feasible


@pytest.mark.parametrize("asym", [0.0, 0.25])
@pytest.mark.parametrize("seed", range(3))
def test_never_worse_and_feasible(seed, asym):
    inst = generate(60, seed=seed, asymmetric=asym)
    fleet = Fleet(capacity=45, max_hours=5, service_min=10)
    for start in (
        flatten(farthest_first.solve(inst, fleet).plan),
        savings.solve_trips(inst, fleet),
    ):
        out = local_search.improve(inst, fleet, start)
        assert total_km(inst, out) <= total_km(inst, start) + 1e-9
        assert check(inst, fleet, pack_trips(inst, fleet, out)).feasible


def test_improves_farthest_first(inst40, fleet):
    start = flatten(farthest_first.solve(inst40, fleet).plan)
    out = local_search.improve(inst40, fleet, start)
    assert total_km(inst40, out) < total_km(inst40, start)
