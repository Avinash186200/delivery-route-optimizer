import json

import pytest

from routeopt.instance import Instance, build_matrices, generate, haversine_km, tiny_instance


def test_same_seed_same_instance():
    a, b = generate(25, seed=3), generate(25, seed=3)
    assert a.to_dict() == b.to_dict()


def test_different_seed_differs():
    assert generate(25, seed=3).coords != generate(25, seed=4).coords


def test_shape_and_demand():
    inst = generate(50, seed=1, demand_range=(2, 9))
    assert inst.n_stores == 50
    assert inst.demand[0] == 0
    assert all(2 <= q <= 9 for q in inst.demand[1:])
    assert len(inst.dist) == len(inst.time) == 51


def test_symmetric_by_default():
    inst = generate(20, seed=2)
    n = len(inst.demand)
    for i in range(n):
        assert inst.dist[i][i] == 0 and inst.time[i][i] == 0
        for j in range(n):
            assert inst.dist[i][j] == inst.dist[j][i]
            assert inst.time[i][j] == inst.time[j][i]


def test_asymmetric_times_keep_symmetric_km():
    inst = generate(20, seed=2, asymmetric=0.2)
    n = len(inst.demand)
    asym = sum(inst.time[i][j] != inst.time[j][i] for i in range(n) for j in range(i + 1, n))
    assert asym > 0
    for i in range(n):
        for j in range(n):
            assert inst.dist[i][j] == inst.dist[j][i]
            if i != j:
                base = inst.dist[i][j] / 35.0 * 60
                assert 0.8 * base - 1e-3 <= inst.time[i][j] <= 1.2 * base + 1e-3


def test_time_is_km_over_speed():
    dist, time = build_matrices([(19.0, 73.0), (19.1, 73.1)], winding=1.3, speed_kmh=30)
    assert time[0][1] == pytest.approx(dist[0][1] / 30 * 60, abs=1e-2)
    assert dist[0][1] == pytest.approx(haversine_km((19.0, 73.0), (19.1, 73.1)) * 1.3, abs=1e-2)


def test_haversine_one_degree_latitude():
    assert haversine_km((0.0, 0.0), (1.0, 0.0)) == pytest.approx(111.19, abs=0.05)


def test_json_round_trip(tmp_path):
    inst = generate(12, seed=5, asymmetric=0.1)
    path = tmp_path / "inst.json"
    inst.save(path)
    back = Instance.load(path)
    assert back.to_dict() == inst.to_dict()


def test_tiny_instance_is_valid():
    inst = tiny_instance()
    assert inst.n_stores == 6
    assert inst.time[0][1] == 2 * inst.dist[0][1]


@pytest.mark.parametrize(
    "kwargs",
    [dict(n_stores=0), dict(n_stores=5, demand_range=(0, 3)), dict(n_stores=5, asymmetric=1.0)],
)
def test_generate_rejects_bad_input(kwargs):
    with pytest.raises(ValueError):
        generate(**kwargs)


def test_instance_validates_matrices():
    with pytest.raises(ValueError):
        Instance("x", [0, 1], [[0.0]], [[0.0, 1.0], [1.0, 0.0]])
    with pytest.raises(ValueError):
        Instance("x", [3, 1], [[0, 1], [1, 0]], [[0, 1], [1, 0]])


def test_winding_below_one_rejected():
    with pytest.raises(ValueError):
        build_matrices([(0, 0), (0, 1)], winding=0.9)


def test_negative_values_rejected():
    with pytest.raises(ValueError):
        Instance("x", [0, -1], [[0, 1], [1, 0]], [[0, 1], [1, 0]])
    with pytest.raises(ValueError):
        Instance("x", [0, 1], [[0, -1], [1, 0]], [[0, 1], [1, 0]])


# ------------------------------------------------------------ time windows

OPEN_ALL_DAY = (0.0, 1000.0)


@pytest.mark.parametrize(
    "windows, msg",
    [
        ([OPEN_ALL_DAY] * 6, "7 entries"),
        ([OPEN_ALL_DAY] * 6 + [(50, 40)], "earliest 50 > latest 40"),
        ([OPEN_ALL_DAY] * 6 + [(-1, 40)], ">= 0"),
        ([OPEN_ALL_DAY] * 6 + [(1, 2, 3)], "(earliest, latest)"),
        ([OPEN_ALL_DAY] * 6 + [(0, float("inf"))], "finite"),
    ],
)
def test_instance_validates_windows(windows, msg):
    t = tiny_instance()
    with pytest.raises(ValueError, match=msg.replace("(", r"\(").replace(")", r"\)")):
        Instance(t.name, t.demand, t.dist, t.time, windows=windows)


def test_windows_json_round_trip(tmp_path):
    inst = generate(15, seed=2, windows=0.5)
    path = tmp_path / "inst.json"
    inst.save(path)
    back = Instance.load(path)
    assert back.windows == inst.windows
    assert back.to_dict() == inst.to_dict()


def test_old_json_without_windows_still_loads(tmp_path):
    inst = generate(10, seed=1)
    d = inst.to_dict()
    assert "windows" not in d
    path = tmp_path / "old.json"
    path.write_text(json.dumps(d))
    assert Instance.load(path).windows is None


def test_generated_windows_leave_everything_else_unchanged():
    plain = generate(60, seed=9)
    tw = generate(60, seed=9, windows=0.4)
    assert (tw.demand, tw.dist, tw.time, tw.coords) == (
        plain.demand,
        plain.dist,
        plain.time,
        plain.coords,
    )
    assert tw.name == plain.name + "-tw40"
    assert generate(60, seed=9, windows=0.4).windows == tw.windows  # deterministic
    assert generate(60, seed=10, windows=0.4).windows != tw.windows


def test_generated_windows_shape():
    inst = generate(50, seed=4, windows=0.4, day_hours=8)
    assert inst.windows[0] == (0.0, 480.0)
    slots = [w for w in inst.windows[1:] if w != (0.0, 480.0)]
    assert len(slots) == 20
    for e, lt in slots:
        assert 0 <= e <= lt <= 480
        assert lt - e <= 240 + 1e-6
    # Each slot can be reached in time, and served with time to drive back.
    for s in inst.stores:
        e, lt = inst.windows[s]
        assert lt >= inst.time[0][s]
        assert e + 15 + inst.time[s][0] <= 480


@pytest.mark.parametrize("kwargs", [dict(windows=1.5), dict(windows=-0.1), dict(day_hours=0)])
def test_generate_rejects_bad_window_input(kwargs):
    with pytest.raises(ValueError):
        generate(5, **kwargs)
