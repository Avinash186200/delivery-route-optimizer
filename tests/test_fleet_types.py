"""Mixed truck sizes: types, parsing, trip cost, type assignment, packing, checker."""

import itertools
import random

import pytest

from routeopt.evaluate import (
    Fleet,
    TruckType,
    assign_types,
    check,
    pack_trips,
    parse_truck_types,
    trip_cost,
    trip_km,
)
from routeopt.instance import Instance

SMALL = TruckType("small", capacity=8, fixed_cost=10.0, cost_per_km=0.5)
BIG = TruckType("big", capacity=10, fixed_cost=20.0, cost_per_km=2.0)


def typed(*types, **kw):
    kw.setdefault("max_hours", 8)
    kw.setdefault("service_min", 5)
    return Fleet(types=types, **kw)


# ---------------------------------------------------------------- the types


@pytest.mark.parametrize(
    "kwargs",
    [
        dict(name="", capacity=10),
        dict(name="x", capacity=0),
        dict(name="x", capacity=10, count=0),
        dict(name="x", capacity=10, fixed_cost=-1),
        dict(name="x", capacity=10, cost_per_km=-0.1),
        dict(name="x", capacity=True),
        dict(name="x", capacity=40.5),
        dict(name="x", capacity=10, count=2.5),
        dict(name="x", capacity=10, count=True),
        dict(name="x", capacity=10, fixed_cost=float("nan")),
        dict(name="x", capacity=10, cost_per_km=float("inf")),
        dict(name="x", capacity=10, fixed_cost="5"),
    ],
)
def test_truck_type_validation(kwargs):
    with pytest.raises(ValueError):
        TruckType(**kwargs)


def test_fleet_validates_types():
    with pytest.raises(ValueError, match="unique"):
        Fleet(types=(SMALL, SMALL))
    with pytest.raises(ValueError, match="TruckType"):
        Fleet(types=("small",))
    assert Fleet(types=[SMALL, BIG]).types == (SMALL, BIG)  # a list is accepted


def test_default_fleet_is_one_implicit_type():
    f = Fleet(capacity=55)
    assert f.max_capacity == 55
    assert [t.capacity for t in f.type_list] == [55]
    assert not f.mixed_cost
    assert f.truck_limit() is None
    assert f.unlimited() == f


def test_type_limits_and_overall_cap():
    f = Fleet(types=(TruckType("a", 10, count=2), TruckType("b", 20, count=3)))
    assert f.max_capacity == 20
    assert f.truck_limit() == 5
    assert Fleet(types=f.types, num_trucks=4).truck_limit() == 4
    assert Fleet(types=(TruckType("a", 10, count=2), TruckType("b", 20))).truck_limit() is None
    u = Fleet(types=f.types, num_trucks=4).unlimited()
    assert u.num_trucks is None and all(t.count is None for t in u.types)


def test_parse_truck_types():
    small, large = parse_truck_types("small:40:6:0:0.8, large:80::50:1.2")
    assert small == TruckType("small", 40, 6, 0.0, 0.8)
    assert large == TruckType("large", 80, None, 50.0, 1.2)
    assert parse_truck_types("van:30") == (TruckType("van", 30),)


@pytest.mark.parametrize(
    "spec, msg",
    [
        ("", "no truck types"),
        ("small", "name:capacity"),
        ("small:forty", "integers"),
        ("small:40:1.5", "integers"),
        ("small:40:2:x", "numbers"),
        ("a:10,a:20", "unique"),
        ("small:40:0", "count"),
        ("small:-5", "capacity"),
        ("a:1:2:3:4:5", "name:capacity"),
    ],
)
def test_parse_truck_types_rejects_bad_specs(spec, msg):
    with pytest.raises(ValueError, match=msg):
        parse_truck_types(spec)


# ---------------------------------------------------------------- trip cost


def test_trip_cost_uses_smallest_type_that_fits(tiny):
    f = typed(SMALL, BIG)
    assert trip_cost(tiny, f, [1, 2]) == 37 * 0.5  # load 7 fits small
    assert trip_cost(tiny, f, [3, 6]) == 64 * 2.0  # load 9 needs big
    assert f.mixed_cost


def test_trip_cost_equals_km_with_the_default_fleet(inst40):
    f = Fleet()
    for trip in ([1, 2, 3], [7], list(range(10, 20))):
        assert trip_cost(inst40, f, trip) == trip_km(inst40, trip)


# ------------------------------------------------------------- assign_types


def test_assign_types_largest_load_first(tiny):
    f = typed(SMALL, BIG)
    plan = [[[1, 2]], [[3, 6]], [[4, 5]]]  # peak loads 7, 9, 8
    assert [t.name for t in assign_types(tiny, f, plan)] == ["small", "big", "small"]


def test_assign_types_respects_counts(tiny):
    f = typed(TruckType("small", 8, count=1), TruckType("big", 10))
    plan = [[[1, 2]], [[3, 6]], [[4, 5]]]  # peaks 7, 9, 8: the 8 goes first and takes the small
    assert [t.name for t in assign_types(tiny, f, plan)] == ["big", "big", "small"]


def test_assign_types_uses_the_heaviest_trip_and_skips_empty_trucks(tiny):
    f = typed(SMALL, BIG)
    plan = [[[1], [3, 6]], [], [[4]]]  # truck 0 peaks at 9
    out = assign_types(tiny, f, plan)
    assert out[0].name == "big" and out[1] is None and out[2].name == "small"


def _brute_force_feasible(peaks, types):
    for combo in itertools.product(types, repeat=len(peaks)):
        if any(t.capacity < q for t, q in zip(combo, peaks, strict=True)):
            continue
        if all(t.count is None or sum(c is t for c in combo) <= t.count for t in types):
            return True
    return False


@pytest.mark.parametrize("seed", range(40))
def test_assign_types_finds_a_count_feasible_assignment_whenever_one_exists(seed):
    rng = random.Random(seed)
    caps = sorted(rng.sample(range(2, 12), 3))
    types = tuple(
        TruckType(f"t{c}", c, count=rng.choice([None, 1, 2])) for c in caps
    )  # largest may be limited too
    n = rng.randint(2, 5)
    demand = [0] + [rng.randint(1, 11) for _ in range(n)]
    d = [[0.0 if i == j else 1.0 for j in range(n + 1)] for i in range(n + 1)]
    inst = Instance("r", demand, d, d)
    plan = [[[s]] for s in range(1, n + 1)]
    f = Fleet(types=types)
    got = assign_types(inst, f, plan)
    ok = all(t.capacity >= demand[k + 1] for k, t in enumerate(got)) and all(
        t.count is None or sum(g is t for g in got) <= t.count for t in types
    )
    assert ok == _brute_force_feasible(demand[1:], types)
    assert check(inst, f, plan).feasible == ok


# ----------------------------------------------------------------- packing


def test_pack_opens_the_smallest_type_with_count_left(tiny):
    f = typed(TruckType("small", 8, count=1), TruckType("big", 10), max_hours=2.5)
    plan = pack_trips(tiny, f, [[1, 2], [4, 6], [3], [5]])  # loads 7, 6, 5, 6
    rep = check(tiny, f, plan)
    assert rep.feasible, rep.problems
    assert rep.type_counts["small"] == 1 and rep.type_counts["big"] >= 1


def test_pack_does_not_put_a_heavy_trip_on_a_small_truck(tiny):
    # Long shift: by time alone everything fits on one truck, but the first truck
    # opened is small (the longest trip is light), so the heavy trip needs a big one.
    f = typed(TruckType("small", 6), TruckType("big", 10))
    plan = pack_trips(tiny, f, [[5], [1, 2, 4], [3], [6]])  # loads 6 (125 min), 9, 5, 4
    rep = check(tiny, f, plan)
    assert rep.feasible, rep.problems
    assert plan[0][0] == [5]
    assert [1, 2, 4] not in plan[0]
    assert rep.type_counts == {"small": 1, "big": 1}


# ----------------------------------------------------------------- checker


def test_report_cost_and_type_counts(tiny):
    f = typed(SMALL, BIG)
    rep = check(tiny, f, [[[1, 2]], [[3, 6]], [[4, 5]]])
    assert rep.feasible, rep.problems
    # small: 10 + 0.5 x 37; big: 20 + 2 x 64; small: 10 + 0.5 x 63
    assert rep.cost == pytest.approx(218.0)
    assert rep.km == 37 + 64 + 63
    assert rep.type_counts == {"small": 2, "big": 1}
    row = rep.as_row()
    assert row["cost"] == 218.0 and row["types"] == {"small": 2, "big": 1}


def test_check_reports_load_over_the_largest_type(tiny):
    f = typed(SMALL, BIG)
    rep = check(tiny, f, [[[1, 2, 4]], [[3]], [[5]], [[6]]])  # load 9 fits big
    assert rep.feasible
    rep = check(tiny, f, [[[1, 2, 3]], [[4, 5, 6]]])  # loads 12 and 12
    assert "truck 0 (big): trip load 12 > capacity 10" in rep.problems


def test_check_reports_count_overrun(tiny):
    f = typed(TruckType("small", 8, count=1), TruckType("big", 10, count=1))
    # Peaks 9, 8, 7: big, small, then nothing left, so the 7 gets the smallest
    # type that fits and the overrun is reported there.
    rep = check(tiny, f, [[[1, 2]], [[3, 6]], [[4, 5]]])
    assert rep.problems == ["2 small trucks used > count 1"]
    f = typed(TruckType("small", 10, count=2))
    rep = check(tiny, f, [[[1, 2]], [[3, 6]], [[4, 5]]])
    assert "3 small trucks used > count 2" in rep.problems


def test_check_reports_overall_cap_with_types(tiny):
    f = typed(SMALL, BIG, num_trucks=2)
    rep = check(tiny, f, [[[1, 2]], [[3, 6]], [[4, 5]]])
    assert "3 trucks used > fleet of 2" in rep.problems


def test_truck_with_only_unknown_ids_does_not_crash(tiny):
    rep = check(tiny, typed(SMALL, BIG), [[[1, 2, 3, 4, 5, 6]], [[99]]])
    assert any("unknown node 99" in p for p in rep.problems)


def test_default_fleet_report_is_unchanged(inst40):
    f = Fleet()
    plan = pack_trips(inst40, f, [[s] for s in inst40.stores])
    rep = check(inst40, f, plan)
    assert rep.cost == rep.km
    assert rep.type_counts is None
    assert list(rep.as_row()) == ["km", "hours", "trucks", "trips", "feasible"]


def test_single_type_with_a_rate_prices_km(tiny):
    f = typed(TruckType("only", 10, fixed_cost=5, cost_per_km=2.0))
    assert not f.mixed_cost  # one rate: km decides, cost is a multiple
    rep = check(tiny, f, [[[1, 2]], [[3, 6]], [[4, 5]]])
    assert rep.cost == pytest.approx(3 * 5 + 2.0 * rep.km)
