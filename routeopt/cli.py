"""Command line: ``python -m routeopt <command>`` (or ``routeopt <command>``).

Commands:
  generate   write a synthetic instance to JSON
  solve      solve one instance with one method, print the plan and its cost
  check      check a saved plan against an instance (feasibility + cost)
  benchmark  run all methods on seeded instances, print / save a markdown table
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import replace
from pathlib import Path

from . import alns, benchmark, farthest_first, ga, local_search, savings
from .evaluate import Fleet, Plan, check, flatten, pack_trips
from .instance import Instance, generate

METHODS = ("farthest", "savings", "farthest-ls", "savings-ls", "ga", "alns")


def _fleet_args(p: argparse.ArgumentParser, trucks: bool = True) -> None:
    g = p.add_argument_group("fleet")
    g.add_argument("--capacity", type=int, default=60, help="units per truck (default 60)")
    g.add_argument("--max-hours", type=float, default=8.0, help="shift limit (default 8)")
    g.add_argument("--service-min", type=float, default=10.0, help="minutes per store (default 10)")
    g.add_argument(
        "--reload-min", type=float, default=0.0, help="minutes between trips (default 0)"
    )
    if trucks:
        g.add_argument("--trucks", type=int, default=None, help="fleet size (default unlimited)")


def _instance_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--instance", type=Path, help="instance JSON (else generate one)")
    p.add_argument("--stores", type=int, default=30, help="stores to generate (default 30)")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--asymmetric", type=float, default=0.0, help="time asymmetry, e.g. 0.15")


def _fleet(a: argparse.Namespace) -> Fleet:
    return Fleet(a.capacity, a.max_hours, a.service_min, a.reload_min, getattr(a, "trucks", None))


def _instance(a: argparse.Namespace) -> Instance:
    if a.instance:
        return Instance.load(a.instance)
    return generate(a.stores, seed=a.seed, asymmetric=a.asymmetric)


def solve_plan(inst: Instance, fleet: Fleet, method: str, seed: int = 0, **kw) -> Plan:
    if method == "farthest":
        res = farthest_first.solve(inst, fleet, multi_trip=not kw.get("single_trip", False))
        return res.plan
    unlimited = replace(fleet, num_trucks=None)
    if method == "savings":
        return savings.solve(inst, unlimited)
    if method == "farthest-ls":
        trips = flatten(farthest_first.solve(inst, unlimited).plan)
        return pack_trips(inst, fleet, local_search.improve(inst, fleet, trips))
    if method == "savings-ls":
        trips = savings.solve_trips(inst, unlimited)
        return pack_trips(inst, fleet, local_search.improve(inst, fleet, trips))
    if method == "ga":
        return ga.solve(inst, fleet, generations=kw.get("generations", 150), seed=seed).plan(
            inst, fleet
        )
    if method == "alns":
        return alns.solve(inst, fleet, iterations=kw.get("iterations", 3000), seed=seed).plan(
            inst, fleet
        )
    raise ValueError(f"unknown method {method!r}; choose from {METHODS}")


def cmd_generate(a: argparse.Namespace) -> int:
    inst = generate(a.stores, seed=a.seed, asymmetric=a.asymmetric)
    inst.save(a.out)
    print(f"wrote {a.out}: {inst.n_stores} stores, total demand {sum(inst.demand)}")
    return 0


def cmd_solve(a: argparse.Namespace) -> int:
    inst, fleet = _instance(a), _fleet(a)
    plan = solve_plan(
        inst,
        fleet,
        a.method,
        seed=a.seed,
        single_trip=a.single_trip,
        generations=a.generations,
        iterations=a.iterations,
    )
    rep = check(inst, fleet, plan)
    for k, truck in enumerate(plan, 1):
        for n, trip in enumerate(truck, 1):
            route = " -> ".join(["W"] + [str(s) for s in trip] + ["W"])
            print(f"truck {k} trip {n}: {route}")
    if a.method == "farthest":
        print("\ncluster profile (km from warehouse per trip):")
        for row in farthest_first.cluster_profile(inst, plan):
            print(
                f"  truck {row['truck']} {row['kind']:<9} stores={row['stores']:<3} "
                f"load={row['load']:<3} first_stop_km={row['first_stop_km']:<5} "
                f"mean_km={row['mean_km_from_warehouse']}"
            )
    print("\n" + json.dumps(rep.as_row()))
    for p in rep.problems:
        print("PROBLEM:", p)
    if a.out:
        Path(a.out).write_text(json.dumps({"plan": plan}, indent=1), encoding="utf-8")
    return 0 if rep.feasible else 1


def cmd_check(a: argparse.Namespace) -> int:
    inst, fleet = Instance.load(a.instance), _fleet(a)
    plan = json.loads(Path(a.plan).read_text(encoding="utf-8"))["plan"]
    rep = check(inst, fleet, plan)
    print(json.dumps(rep.as_row()))
    for p in rep.problems:
        print("PROBLEM:", p)
    return 0 if rep.feasible else 1


def cmd_benchmark(a: argparse.Namespace) -> int:
    fleet = _fleet(a)
    rows = benchmark.run(
        tuple(a.sizes),
        fleet,
        ga_generations=a.generations,
        alns_iterations=a.iterations,
        only=a.only,
        plot_dir=a.plots,
    )
    text = benchmark.header(fleet, a.generations, a.iterations) + benchmark.to_markdown(rows)
    print(text)
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(text, encoding="utf-8")
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="routeopt", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="write a synthetic instance to JSON")
    g.add_argument("--stores", type=int, default=30)
    g.add_argument("--seed", type=int, default=0)
    g.add_argument("--asymmetric", type=float, default=0.0)
    g.add_argument("--out", type=Path, required=True)
    g.set_defaults(func=cmd_generate)

    s = sub.add_parser("solve", help="solve one instance with one method")
    _instance_args(s)
    _fleet_args(s)
    s.add_argument("--method", choices=METHODS, default="farthest")
    s.add_argument("--single-trip", action="store_true", help="farthest: no secondary trips")
    s.add_argument("--generations", type=int, default=150, help="GA generations")
    s.add_argument("--iterations", type=int, default=3000, help="ALNS iterations")
    s.add_argument("--out", type=Path, help="save the plan as JSON")
    s.set_defaults(func=cmd_solve)

    c = sub.add_parser("check", help="check a saved plan")
    c.add_argument("--instance", type=Path, required=True)
    c.add_argument("--plan", type=Path, required=True)
    _fleet_args(c)
    c.set_defaults(func=cmd_check)

    b = sub.add_parser("benchmark", help="run all methods on seeded instances")
    b.add_argument("--sizes", type=int, nargs="+", default=list(benchmark.DEFAULT_SIZES))
    b.add_argument("--generations", type=int, default=150, help="GA generations")
    b.add_argument("--iterations", type=int, default=3000, help="ALNS iterations")
    b.add_argument("--only", nargs="*", help="run only methods whose name contains these words")
    b.add_argument("--out", type=Path, help="write the markdown here, e.g. docs/results.md")
    b.add_argument("--plots", type=Path, help="save route plots here (needs matplotlib)")
    _fleet_args(b, trucks=False)  # the benchmark always uses unlimited trucks
    b.set_defaults(func=cmd_benchmark)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
