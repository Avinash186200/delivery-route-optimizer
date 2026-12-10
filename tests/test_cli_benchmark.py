import json

import pytest

from routeopt import benchmark, cli, plot
from routeopt.evaluate import Fleet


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
