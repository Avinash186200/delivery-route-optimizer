import json
import re

import pytest

from routeopt import benchmark, cli, plot
from routeopt.evaluate import Fleet, TruckType
from routeopt.instance import Instance


def test_benchmark_rows_are_feasible_and_table_has_columns():
    rows = benchmark.run((20,), Fleet(), ga_generations=3, alns_iterations=30)
    assert len(rows) == len(benchmark.methods())
    assert all(r.report.feasible for r in rows)
    md = benchmark.to_markdown(rows)
    assert "| Method | Total km | Total hours | Trucks | Trips | Runtime (s) | Gap vs best |" in md
    assert md.count("| 0.0% |") >= 1


def test_benchmark_only_filter():
    rows = benchmark.run((15,), Fleet(), only=["savings"])
    assert {r.method for r in rows} == {"Clarke-Wright savings", "Savings + local search"}


def test_cli_generate_solve_check_round_trip(tmp_path, capsys):
    inst = tmp_path / "inst.json"
    plan = tmp_path / "plan.json"
    assert cli.main(["generate", "--stores", "25", "--seed", "1", "--out", str(inst)]) == 0
    for method in cli.METHODS:
        args = ["solve", "--instance", str(inst), "--method", method, "--out", str(plan)]
        assert cli.main(args + ["--generations", "3", "--iterations", "30"]) == 0
        assert cli.main(["check", "--instance", str(inst), "--plan", str(plan)]) == 0
    out = capsys.readouterr().out
    assert "cluster profile" in out
    assert '"feasible": true' in out


def test_cli_check_flags_a_bad_plan(tmp_path, capsys):
    inst = tmp_path / "inst.json"
    cli.main(["generate", "--stores", "10", "--out", str(inst)])
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"plan": [[[1, 2, 3]]]}))
    assert cli.main(["check", "--instance", str(inst), "--plan", str(bad)]) == 1
    assert "not served" in capsys.readouterr().out


def test_cli_limited_fleet_farthest_reports_unserved(capsys):
    code = cli.main(["solve", "--stores", "40", "--trucks", "1", "--max-hours", "4"])
    assert code == 1
    assert "not served" in capsys.readouterr().out


def test_cli_benchmark_writes_markdown(tmp_path):
    out = tmp_path / "results.md"
    args = ["benchmark", "--sizes", "12", "--generations", "2", "--iterations", "20"]
    assert cli.main(args + ["--out", str(out)]) == 0
    text = out.read_text()
    assert text.startswith("# Benchmark results")
    assert "### 12 stores" in text


@pytest.mark.skipif(not plot.have_matplotlib(), reason="matplotlib not installed")
def test_plot_saved(tmp_path):
    benchmark.run((15,), Fleet(), only=["farthest-first +", "savings"], plot_dir=tmp_path)
    assert (tmp_path / "routes_n15.png").stat().st_size > 1000


def test_cli_check_malformed_plan_file(tmp_path, capsys):
    inst = tmp_path / "inst.json"
    cli.main(["generate", "--stores", "5", "--out", str(inst)])
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"plan": [[1, 2, 3]]}))
    assert cli.main(["check", "--instance", str(inst), "--plan", str(bad)]) == 1
    assert "PROBLEM" in capsys.readouterr().out


def test_published_30_store_rows_reproduce():
    # Pinned to docs/results.md so a change in data or solvers shows up in CI.
    rows = benchmark.run((30,), Fleet(), only=["secondary", "Clarke-Wright"])
    got = {r.method: (round(r.report.km, 1), r.report.trucks, r.report.trips) for r in rows}
    assert got == {
        "Farthest-first + secondary trips": (619.5, 3, 5),
        "Clarke-Wright savings": (498.4, 4, 4),
    }


def test_published_80_and_150_store_rows_reproduce():
    # The fast rows of the larger tables, pinned to docs/results.md (km, hours, trucks, trips).
    rows = benchmark.run((80, 150), Fleet(), only=["secondary", "Clarke-Wright", "Savings +"])
    got = {
        (r.size, r.method): (
            round(r.report.km, 1),
            round(r.report.hours, 1),
            r.report.trucks,
            r.report.trips,
        )
        for r in rows
    }
    want = {
        (80, "Farthest-first + secondary trips"): (1432.2, 54.3, 7, 12),
        (80, "Clarke-Wright savings"): (1067.9, 43.8, 7, 10),
        (80, "Savings + local search"): (1063.0, 43.7, 7, 10),
        (150, "Farthest-first + secondary trips"): (2265.1, 89.7, 12, 23),
        (150, "Clarke-Wright savings"): (1821.5, 77.0, 12, 18),
        (150, "Savings + local search"): (1780.4, 75.9, 12, 18),
    }
    # km and hours are compared to within one rounding step: the 150-store savings + local
    # search total is 1780.4499..., and Python 3.12's more accurate float sum() lands on
    # 1780.45, which rounds to 1780.5. Trucks and trips must match exactly.
    assert got.keys() == want.keys()
    for key, (km, hours, trucks, trips) in want.items():
        g_km, g_hours, g_trucks, g_trips = got[key]
        assert (g_trucks, g_trips) == (trucks, trips), key
        assert abs(g_km - km) <= 0.1 + 1e-9, key
        assert abs(g_hours - hours) <= 0.1 + 1e-9, key


def test_default_table_layout_is_unchanged():
    rows = benchmark.run((12,), Fleet(), only=["Clarke-Wright"])
    lines = benchmark.to_markdown(rows, Fleet()).splitlines()
    assert lines[2] == (
        "| Method | Total km | Total hours | Trucks | Trips | Runtime (s) | Gap vs best |"
    )
    assert lines[3] == "|---|---:|---:|---:|---:|---:|---:|"


def test_scenario_plans_are_all_feasible():
    rows = benchmark.run_scenario(ga_generations=2, alns_iterations=30)
    assert len(rows) == len(benchmark.methods())
    for r in rows:
        assert r.report.feasible
        assert r.report.type_counts is not None and r.report.waiting_min is not None
    md = benchmark.scenario_markdown(rows)
    assert md.startswith("## Scenario: 80 stores")
    assert "| Method | Cost | Total km |" in md
    assert md.count("| 0.0% |") >= 1


def test_typed_main_table_gains_a_cost_column():
    fleet = Fleet(types=(TruckType("s", 30, cost_per_km=0.8), TruckType("l", 60, fixed_cost=20)))
    rows = benchmark.run((12,), fleet, only=["Clarke-Wright"])
    md = benchmark.to_markdown(rows, fleet)
    assert "| Method | Total km | Cost |" in md
    assert re.search(r"\| \d+ s \+ \d+ l \|", md)


def test_cli_windows_and_truck_types_round_trip(tmp_path, capsys):
    inst = tmp_path / "inst.json"
    plan = tmp_path / "plan.json"
    args = ["generate", "--stores", "20", "--seed", "4", "--windows", "0.4", "--out", str(inst)]
    assert cli.main(args) == 0
    assert "8 with a delivery slot" in capsys.readouterr().out
    loaded = Instance.load(inst)
    assert loaded.windows is not None and len(loaded.windows) == 21
    types = ["--truck-types", "small:30:3:0:0.8,large:60::40:1.2", "--reload-min", "15"]
    for method in cli.METHODS:
        solve = ["solve", "--instance", str(inst), "--method", method, "--out", str(plan)]
        assert cli.main(solve + types + ["--generations", "3", "--iterations", "30"]) == 0
        out = capsys.readouterr().out
        assert "(large)" in out or "(small)" in out
        assert "[leave" in out
        assert '"cost"' in out and '"wait_h"' in out
        assert cli.main(["check", "--instance", str(inst), "--plan", str(plan)] + types) == 0
        assert '"feasible": true' in capsys.readouterr().out


def test_cli_check_reports_count_overrun(tmp_path, capsys):
    inst = tmp_path / "inst.json"
    plan = tmp_path / "plan.json"
    cli.main(["generate", "--stores", "20", "--seed", "4", "--out", str(inst)])
    cli.main(["solve", "--instance", str(inst), "--method", "savings", "--out", str(plan)])
    capsys.readouterr()
    code = cli.main(
        ["check", "--instance", str(inst), "--plan", str(plan), "--truck-types", "only:60:1"]
    )
    assert code == 1
    assert "only trucks used > count 1" in capsys.readouterr().out


def test_cli_solve_generates_windows_on_the_fly(capsys):
    assert cli.main(["solve", "--stores", "15", "--windows", "0.5", "--method", "savings"]) == 0
    assert '"wait_h"' in capsys.readouterr().out


@pytest.mark.parametrize(
    "args, msg",
    [
        (["solve", "--truck-types", "small"], "name:capacity"),
        (["solve", "--truck-types", "small:big"], "integers"),
        (["solve", "--truck-types", "a:10,a:20"], "unique"),
        (["check", "--instance", "x", "--plan", "y", "--truck-types", "v:0"], "capacity"),
        (["generate", "--windows", "1.5", "--out", "x.json"], "fraction"),
        (["generate", "--windows", "lots", "--out", "x.json"], "not a number"),
    ],
)
def test_cli_rejects_bad_fleet_and_window_options(args, msg, capsys):
    with pytest.raises(SystemExit) as e:
        cli.main(args)
    assert e.value.code == 2
    err = capsys.readouterr().err
    assert msg in err
    assert "Traceback" not in err


def test_cli_benchmark_can_skip_the_scenario(tmp_path):
    out = tmp_path / "results.md"
    args = ["benchmark", "--sizes", "12", "--generations", "2", "--iterations", "20"]
    assert cli.main(args + ["--no-scenario", "--out", str(out)]) == 0
    assert "## Scenario" not in out.read_text()
    assert cli.main(args + ["--out", str(out)]) == 0
    assert "## Scenario: 80 stores" in out.read_text()
