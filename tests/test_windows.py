"""Time windows: the simulator, hand-checked timings, the checker and the generator.

The tiny instance has minutes = 2 x km. From the warehouse: store 1 is 24 min,
store 2 is 36 min, store 4 is 18 min. Store 1 to store 2 is 14 min.
"""

import pytest

from routeopt.evaluate import (
    Fleet,
    check,
    first_departure,
    latest_start,
    pack_trips,
    shift_minutes,
    simulate,
    trip_fits_time,
    trip_minutes,
    trip_ok,
    trip_times,
    truck_times,
)
from routeopt.instance import Instance, generate, tiny_instance

OPEN_ALL_DAY = (0.0, 1000.0)


def with_windows(**slots):
    """Tiny instance, every node open 0-1000 except the ones given, e.g. s2=(100, 200)."""
    inst = tiny_instance()
    w = [OPEN_ALL_DAY] * 7
    for key, value in slots.items():
        w[0 if key == "w" else int(key[1:])] = value
    inst.windows = w
    Instance.__post_init__(inst)  # validate
    return inst


FLEET = Fleet(capacity=100, max_hours=8, service_min=5)


# ------------------------------------------------------- hand-checked timings


def test_waiting_for_a_window_to_open():
    inst = with_windows(s2=(100, 200))
    # Leave 0, store 1 at 24, leave 29, store 2 at 43, wait to 100, leave 105, back 141.
    assert simulate(inst, FLEET, [1, 2], 0.0) == 141.0
    tt = trip_times(inst, FLEET, [1, 2], 0.0)
    assert tt.starts == [24.0, 100.0]
    assert tt.wait == 57.0
    assert tt.late == [] and not tt.late_return


def test_late_arrival_makes_the_trip_infeasible():
    inst = with_windows(s2=(0, 40))
    assert simulate(inst, FLEET, [1, 2], 0.0) is None  # store 2 reached at 43 > 40
    assert simulate(inst, FLEET, [2, 1], 0.0) is not None  # store 2 first: reached at 36
    tt = trip_times(inst, FLEET, [1, 2], 0.0)
    assert tt.late == [(2, 43.0, 40.0)]
    assert not trip_fits_time(inst, FLEET, [1, 2])
    assert not trip_ok(inst, FLEET, [1, 2])


def test_warehouse_close():
    inst = with_windows(w=(0, 140), s2=(100, 200))
    assert simulate(inst, FLEET, [1, 2], 0.0) is None  # back at 141 > 140
    assert trip_times(inst, FLEET, [1, 2], 0.0).late_return
    inst = with_windows(w=(0, 141), s2=(100, 200))
    assert simulate(inst, FLEET, [1, 2], 0.0) == 141.0


def test_delayed_departure_avoids_waiting_at_the_first_store():
    inst = with_windows(s2=(100, 200))
    # Store 2 opens at 100 and is 36 min away: leave at 64, not at 0.
    assert first_departure(inst, [2, 1]) == 64.0
    # 64 -> store 2 at 100, leave 105 -> store 1 at 119, leave 124 -> back 148.
    tt = truck_times(inst, FLEET, [[2, 1]])[0]
    assert (tt.depart, tt.end, tt.wait) == (64.0, 148.0, 0.0)
    assert shift_minutes(inst, FLEET, [[2, 1]]) == 84.0 == trip_minutes(inst, FLEET, [2, 1])
    # Never earlier than the warehouse opens.
    inst = with_windows(w=(70, 1000), s2=(100, 200))
    assert first_departure(inst, [2, 1]) == 70.0


def test_second_trip_starts_on_return_plus_reload():
    fleet = Fleet(capacity=100, max_hours=8, service_min=5, reload_min=30)
    inst = with_windows(s1=(110, 120))
    # Trip 1: [4] leaves 0, back 18 + 5 + 18 = 41. Trip 2 leaves 41 + 30 = 71,
    # reaches store 1 at 95, waits to 110, leaves 115, back 139.
    first, second = truck_times(inst, fleet, [[4], [1]])
    assert (first.depart, first.end) == (0.0, 41.0)
    assert (second.depart, second.starts, second.end, second.wait) == (71.0, [110.0], 139.0, 15.0)
    assert shift_minutes(inst, fleet, [[4], [1]]) == 139.0


def test_shift_includes_waiting():
    fleet = Fleet(capacity=100, max_hours=135 / 60, service_min=5, reload_min=30)
    inst = with_windows(s1=(110, 120))
    plan = [[[4], [1]], [[2]], [[3]], [[5]], [[6]]]
    rep = check(inst, fleet, plan)
    assert "truck 0: shift 139.0 min > limit 135.0 min" in rep.problems
    assert rep.waiting_min == 15.0


def test_latest_start():
    inst = with_windows(s2=(0, 40))
    # [2, 1]: store 2 must be reached by 40, so leave by 4.
    assert latest_start(inst, FLEET, [2, 1]) == pytest.approx(4.0, abs=1e-5)
    assert latest_start(tiny_instance(), FLEET, [2, 1]) == float("inf")


# ----------------------------------------------------------------- checker


def test_check_reports_a_late_store():
    inst = with_windows(s2=(0, 40))
    rep = check(inst, FLEET, [[[3, 5, 6, 4]], [[1, 2]]])
    assert not rep.feasible
    assert "truck 1 trip 0: store 2 service starts 43.0 > latest 40.0" in rep.problems


def test_check_reports_a_late_return():
    inst = with_windows(w=(0, 140), s2=(100, 200))
    rep = check(inst, FLEET, [[[4], [1, 2]], [[3]], [[5]], [[6]]])
    assert any(p.startswith("truck 0 trip 1: back at warehouse") for p in rep.problems)
    assert any("> close 140.0" in p for p in rep.problems)


def test_check_with_windows_accepts_a_good_plan_and_counts_waiting():
    inst = with_windows(s2=(100, 200))
    rep = check(inst, FLEET, [[[1, 2]], [[3, 5]], [[4, 6]]])
    assert rep.feasible, rep.problems
    assert rep.waiting_min == 57.0
    assert rep.as_row()["wait_h"] == round(57 / 60, 1)
    assert rep.hours == pytest.approx(
        sum(shift_minutes(inst, FLEET, t) for t in [[[1, 2]], [[3, 5]], [[4, 6]]]) / 60
    )


def test_no_windows_report_has_no_wait_field():
    rep = check(tiny_instance(), FLEET, [[[1, 2, 3, 4, 5, 6]]])
    assert rep.waiting_min is None
    assert "wait_h" not in rep.as_row()


# ----------------------------------------------------------------- packing


def test_pack_orders_trips_by_latest_start():
    inst = with_windows(w=(0, 480), s1=(0, 50), s4=(300, 320))
    # [1] must leave by 26; [4] can leave as late as 302. One truck does both:
    # [1] back at 53, then [4] leaves 53, waits at store 4 until 300, back 323.
    for trips in ([[4], [1]], [[1], [4]]):
        plan = pack_trips(inst, FLEET, trips)
        assert plan == [[[1], [4]]]
    short = Fleet(capacity=100, max_hours=4, service_min=5)  # 323 min > 240
    assert len(pack_trips(inst, short, [[4], [1]])) == 2


def test_pack_with_windows_is_always_feasible():
    inst = generate(40, seed=3, windows=0.6)
    fleet = Fleet(capacity=40, reload_min=20)
    plan = pack_trips(inst, fleet, [[s] for s in inst.stores])
    assert check(inst, fleet, plan).feasible


def test_every_generated_store_fits_alone_with_the_default_fleet():
    for seed in range(5):
        inst = generate(60, seed=seed, windows=1.0)
        assert all(trip_ok(inst, Fleet(), [s]) for s in inst.stores)
