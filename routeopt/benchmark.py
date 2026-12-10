"""Run every method on seeded instances and write a markdown table.

All methods use fixed seeds and fixed iteration counts, so km, hours,
trucks and trips are the same on every run. Only the runtime column depends
on the machine.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from . import alns, farthest_first, ga, local_search, savings
from .evaluate import Fleet, Plan, Report, check, flatten, pack_trips
from .instance import Instance, generate

DEFAULT_SIZES = (30, 80, 150)


@dataclass
class Row:
    size: int
    method: str
    report: Report
    seconds: float


def methods(ga_generations: int = 150, alns_iterations: int = 3000) -> dict[str, Callable]:
    def ff_single(inst: Instance, fleet: Fleet) -> Plan:
        return farthest_first.solve(inst, fleet, multi_trip=False).plan

    def ff_multi(inst: Instance, fleet: Fleet) -> Plan:
        return farthest_first.solve(inst, fleet, multi_trip=True).plan

    def ff_ls(inst: Instance, fleet: Fleet) -> Plan:
        trips = flatten(farthest_first.solve(inst, fleet).plan)
        return pack_trips(inst, fleet, local_search.improve(inst, fleet, trips))

    def cw(inst: Instance, fleet: Fleet) -> Plan:
        return savings.solve(inst, fleet)

    def cw_ls(inst: Instance, fleet: Fleet) -> Plan:
        trips = savings.solve_trips(inst, fleet)
        return pack_trips(inst, fleet, local_search.improve(inst, fleet, trips))

    def run_ga(inst: Instance, fleet: Fleet) -> Plan:
        return ga.solve(inst, fleet, generations=ga_generations, seed=1).plan(inst, fleet)

    def run_alns(inst: Instance, fleet: Fleet) -> Plan:
        return alns.solve(inst, fleet, iterations=alns_iterations, seed=1).plan(inst, fleet)

    return {
        "Farthest-first, one trip per truck": ff_single,
        "Farthest-first + secondary trips": ff_multi,
        "Farthest-first + local search": ff_ls,
        "Clarke-Wright savings": cw,
        "Savings + local search": cw_ls,
        "Genetic algorithm (split + education)": run_ga,
        "ALNS": run_alns,
    }


def run(
    sizes: tuple[int, ...] = DEFAULT_SIZES,
    fleet: Fleet | None = None,
    ga_generations: int = 150,
    alns_iterations: int = 3000,
    only: list[str] | None = None,
    plot_dir: str | Path | None = None,
) -> list[Row]:
    fleet = fleet or Fleet()
    fleet = replace(fleet, num_trucks=None)
    rows: list[Row] = []
    for n in sizes:
        inst = generate(n, seed=n)
        plans: dict[str, Plan] = {}
        for name, fn in methods(ga_generations, alns_iterations).items():
            if only and not any(o.lower() in name.lower() for o in only):
                continue
            t0 = time.perf_counter()
            plan = fn(inst, fleet)
            secs = time.perf_counter() - t0
            rep = check(inst, fleet, plan)
            if not rep.feasible:
                raise AssertionError(f"{name} on n={n} is infeasible: {rep.problems[:3]}")
            rows.append(Row(n, name, rep, secs))
            plans[name] = plan
        if plot_dir is not None:
            from .plot import save_plans

            save_plans(inst, plans, Path(plot_dir), f"routes_n{n}")
    return rows


def to_markdown(rows: list[Row], fleet: Fleet | None = None) -> str:
    fleet = fleet or Fleet()
    out = []
    for n in sorted({r.size for r in rows}):
        group = [r for r in rows if r.size == n]
        best = min(r.report.km for r in group)
        out.append(f"### {n} stores (seed {n})\n")
        out.append(
            "| Method | Total km | Total hours | Trucks | Trips | Runtime (s) | Gap vs best |"
        )
        out.append("|---|---:|---:|---:|---:|---:|---:|")
        for r in group:
            gap = (r.report.km - best) / best * 100 if best else 0.0
            out.append(
                f"| {r.method} | {r.report.km:.1f} | {r.report.hours:.1f} | "
                f"{r.report.trucks} | {r.report.trips} | {r.seconds:.2f} | {gap:.1f}% |"
            )
        out.append("")
    return "\n".join(out)


def header(fleet: Fleet, ga_generations: int, alns_iterations: int) -> str:
    return (
        "# Benchmark results\n\n"
        "Synthetic data only. Stores are generated with `routeopt.instance.generate(n, seed=n)`; "
        "km = haversine x 1.3 winding factor, minutes = km at 35 km/h.\n\n"
        f"Fleet: capacity {fleet.capacity} units, shift limit {fleet.max_hours:g} h, "
        f"{fleet.service_min:g} min service per store, {fleet.reload_min:g} min reload "
        "between trips, unlimited trucks. Every plan below passed the feasibility checker.\n\n"
        f"GA: 30 individuals, {ga_generations} generations, seed 1. "
        f"ALNS: {alns_iterations} iterations, seed 1. "
        "Gap is total km vs the best method on that instance. "
        "Runtime is wall-clock on one laptop core and will differ on your machine; "
        "all other columns are deterministic.\n\n"
        "Reproduce: `python -m routeopt benchmark --out docs/results.md`\n\n"
    )
