import pytest

from routeopt.evaluate import (
    Fleet,
    check,
    pack_trips,
    shift_minutes,
    trip_km,
    trip_load,
    trip_minutes,
)


def test_trip_km_and_minutes(tiny, tiny_fleet):
    trip = [1, 2]
    assert trip_km(tiny, trip) == 12 + 7 + 18
    assert trip_minutes(tiny, tiny_fleet, trip) == 2 * 37 + 2 * 5
    assert trip_load(tiny, trip) == 7
    assert trip_km(tiny, []) == 0


def test_shift_counts_reload(tiny):
    f = Fleet(capacity=10, max_hours=8, service_min=5, reload_min=30)
    truck = [[1], [4]]
    assert (
        shift_minutes(tiny, f, truck)
        == trip_minutes(tiny, f, [1]) + trip_minutes(tiny, f, [4]) + 30
    )


def test_feasible_plan_passes(tiny, tiny_fleet):
    plan = [[[1, 2]], [[3, 6]], [[4, 5]]]
    rep = check(tiny, tiny_fleet, plan)
    assert rep.feasible, rep.problems
    assert rep.trucks == 3 and rep.trips == 3


def test_missing_and_duplicate_store(tiny, tiny_fleet):
    rep = check(tiny, tiny_fleet, [[[1, 2]], [[2, 3]], [[4, 6]]])  # 5 missing, 2 twice
    assert not rep.feasible
    assert any("store 5 not served" in p for p in rep.problems)
    assert any("store 2 served 2 times" in p for p in rep.problems)


def test_unknown_node(tiny, tiny_fleet):
    rep = check(tiny, tiny_fleet, [[[1, 2, 3, 4, 5, 6, 99]]])
    assert any("unknown node 99" in p for p in rep.problems)


def test_capacity_violation(tiny, tiny_fleet):
    rep = check(tiny, tiny_fleet, [[[3, 5]], [[1, 2, 4, 6]]])  # loads 11 and 13
    assert any("capacity" in p for p in rep.problems)


def test_hours_violation(tiny):
    f = Fleet(capacity=100, max_hours=1.0, service_min=5)
    rep = check(tiny, f, [[[1, 2, 3, 4, 5, 6]]])
    assert any("shift" in p for p in rep.problems)


def test_multi_trip_shift_violation(tiny):
    f = Fleet(capacity=10, max_hours=2.5, service_min=5)
    rep = check(tiny, f, [[[1, 2], [4, 6]], [[3]], [[5]]])  # 84 + 98 min on one truck
    assert any("truck 0: shift" in p for p in rep.problems)


def test_fleet_size_violation(tiny):
    f = Fleet(capacity=10, max_hours=2.5, service_min=5, num_trucks=2)
    rep = check(tiny, f, [[[1, 2]], [[3, 6]], [[4, 5]]])
    assert any("trucks used" in p for p in rep.problems)


def test_pack_trips_respects_shift(inst40):
    f = Fleet(reload_min=20)
    trips = [[s] for s in inst40.stores]
    plan = pack_trips(inst40, f, trips)
    assert sum(len(t) for t in plan) == 40
    assert len(plan) < 40
    assert all(shift_minutes(inst40, f, truck) <= f.max_min + 1e-9 for truck in plan)
    assert check(inst40, f, plan).feasible


@pytest.mark.parametrize(
    "kwargs",
    [dict(capacity=0), dict(max_hours=0), dict(service_min=-1), dict(num_trucks=0)],
)
def test_fleet_validation(kwargs):
    with pytest.raises(ValueError):
        Fleet(**kwargs)


@pytest.mark.parametrize(
    "plan, msg",
    [
        ([[1, 2, 3]], "must be a list of store ids"),
        ([[[1.0, 2]]], "is not an integer"),
        ([[[True]]], "is not an integer"),
        ({"a": 1}, "list of trucks"),
        ([5], "list of trips"),
    ],
)
def test_malformed_plan_is_reported_not_crashed(tiny, tiny_fleet, plan, msg):
    rep = check(tiny, tiny_fleet, plan)
    assert not rep.feasible
    assert msg in rep.problems[0]
