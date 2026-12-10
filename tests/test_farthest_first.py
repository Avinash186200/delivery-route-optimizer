import pytest

from routeopt import farthest_first
from routeopt.evaluate import Fleet, check, truck_times
from routeopt.instance import Instance, generate, tiny_instance


def test_tiny_matches_hand_trace(tiny, tiny_fleet):
    # Worked by hand in docs/method.md, section 2.
    res = farthest_first.solve(tiny, tiny_fleet)
    assert res.plan == [[[5]], [[3, 2]], [[6, 4, 1]]]
    assert res.unserved == []


def test_secondary_trips_on_same_truck(tiny):
    # Small capacity, long shift: one truck does three trips.
    fleet = Fleet(capacity=10, max_hours=8, service_min=5)
    res = farthest_first.solve(tiny, fleet)
    assert res.plan == [[[5], [4, 1, 2], [6, 3]]]
    assert check(tiny, fleet, res.plan).feasible


def test_single_trip_mode(tiny):
    fleet = Fleet(capacity=10, max_hours=8, service_min=5)
    res = farthest_first.solve(tiny, fleet, multi_trip=False)
    assert all(len(truck) == 1 for truck in res.plan)
    assert len(res.plan) > 1


def test_non_strict_skips_a_store_that_does_not_fit(tiny, tiny_fleet):
    res = farthest_first.solve(tiny, tiny_fleet, strict=False)
    assert res.plan[0][0] == [5, 6]  # 3 is nearer but would overload the truck
    assert check(tiny, tiny_fleet, res.plan).feasible


def test_first_trip_starts_at_farthest_store(inst40, fleet):
    res = farthest_first.solve(inst40, fleet)
    far = max(inst40.stores, key=lambda s: inst40.dist[0][s])
    assert res.plan[0][0][0] == far


def test_primary_trips_peel_from_outside_in(fleet):
    inst = generate(80, seed=80)
    rows = farthest_first.cluster_profile(inst, farthest_first.solve(inst, fleet).plan)
    starts = [r["first_stop_km"] for r in rows if r["kind"] == "primary"]
    assert starts == sorted(starts, reverse=True)


@pytest.mark.parametrize("seed", range(6))
@pytest.mark.parametrize("asym", [0.0, 0.2])
def test_always_feasible(seed, asym):
    inst = generate(60, seed=seed, asymmetric=asym)
    fleet = Fleet(capacity=50, max_hours=6, service_min=12, reload_min=20)
    for strict in (True, False):
        for by in ("km", "time"):
            res = farthest_first.solve(inst, fleet, strict=strict, by=by)
            assert res.unserved == []
            assert check(inst, fleet, res.plan).feasible


def test_multi_trip_needs_no_more_trucks(fleet):
    inst = generate(80, seed=3)
    multi = farthest_first.solve(inst, fleet, multi_trip=True).plan
    single = farthest_first.solve(inst, fleet, multi_trip=False).plan
    assert len(multi) <= len(single)


def test_limited_fleet_reports_unserved(inst40):
    fleet = Fleet(capacity=40, max_hours=4, num_trucks=2)
    res = farthest_first.solve(inst40, fleet)
    assert len(res.plan) == 2
    assert res.unserved
    served = {s for truck in res.plan for trip in truck for s in trip}
    assert served.isdisjoint(res.unserved)
    assert served | set(res.unserved) == set(inst40.stores)


def test_store_too_big_raises(tiny):
    with pytest.raises(ValueError):
        farthest_first.solve(tiny, Fleet(capacity=5, max_hours=8))


def test_bad_key_raises(tiny, tiny_fleet):
    with pytest.raises(ValueError):
        farthest_first.solve(tiny, tiny_fleet, by="miles")


def with_windows(**slots):
    """Tiny instance, every node open 0-1000 except the ones given, e.g. s3=(0, 70)."""
    t = tiny_instance()
    w = [(0.0, 1000.0)] * 7
    for key, value in slots.items():
        w[0 if key == "w" else int(key[1:])] = value
    return Instance(t.name, t.demand, t.dist, t.time, windows=w)


# ------------------------------------------------------------ time windows


def test_farthest_first_respects_windows_at_real_arrival_times():
    # Store 3 (nearest to 5) closes at 70; truck reaches it from 5 at 60 + 5 + 16 = 81.
    inst = with_windows(s3=(0, 70))
    fleet = Fleet(capacity=20, max_hours=8, service_min=5)
    res = farthest_first.solve(inst, fleet, strict=False)
    assert res.plan[0][0][:1] == [5]
    assert 3 not in res.plan[0][0]
    assert check(inst, fleet, res.plan).feasible
    strict = farthest_first.solve(inst, fleet, strict=True)
    assert strict.plan[0][0] == [5]  # strict: nearest does not fit, so the trip ends
    assert check(inst, fleet, strict.plan).feasible


def test_farthest_first_secondary_trip_starts_after_reload():
    inst = with_windows(w=(0, 480))
    fleet = Fleet(capacity=10, max_hours=8, service_min=5, reload_min=25)
    res = farthest_first.solve(inst, fleet)
    truck = res.plan[0]
    assert len(truck) > 1
    times = truck_times(inst, fleet, truck)
    assert times[1].depart == times[0].end + 25
    assert check(inst, fleet, res.plan).feasible


def test_farthest_first_impossible_store_raises():
    inst = with_windows(s5=(0, 30))  # store 5 is 60 min away
    with pytest.raises(ValueError, match="store 5"):
        farthest_first.solve(inst, Fleet(capacity=100, max_hours=8, service_min=5))
