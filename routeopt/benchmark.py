"""Run every method on seeded instances and write a markdown table.

All methods use fixed seeds and fixed iteration counts, so km, hours,
trucks and trips are the same on every run. Only the runtime column depends
on the machine.

Besides the main tables there is one extra scenario (:func:`run_scenario`):
the 80-store instance with delivery slots at 40% of the stores and a fleet
of two truck sizes. The main tables do not change because of it.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

from . import alns, farthest_first, ga, local_search, savings
from .evaluate import Fleet, Plan, Report, TruckType, check, flatten, pack_trips
from .instance import Instance, generate

DEFAULT_SIZES = (30, 80, 150)

# The extra scenario: same 80 stores as the main table, 40% with a delivery
# slot, small trucks (limited, cheaper per km) and big trucks (fixed cost,
# dearer per km), 20 minutes to reload between trips.
SCENARIO_STORES = 80
SCENARIO_WINDOWS = 0.4
SCENARIO_FLEET = Fleet(
    max_hours=8.0,
    service_min=10.0,
    reload_min=20.0,
    types=(
        TruckType("small", capacity=40, count=6, fixed_cost=0.0, cost_per_km=0.8),
        TruckType("large", capacity=80, count=None, fixed_cost=50.0, cost_per_km=1.2),
    ),
)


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
        trips = flatten(farthest_first.solve(inst, fleet.unlimited()).plan)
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


def run_scenario(
    ga_generations: int = 150,
    alns_iterations: int = 3000,
    only: list[str] | None = None,
) -> list[Row]:
    """All methods on the time-window, mixed-fleet scenario. Every plan is checked."""
    inst = generate(SCENARIO_STORES, seed=SCENARIO_STORES, windows=SCENARIO_WINDOWS)
    fleet = SCENARIO_FLEET
    rows: list[Row] = []
    for name, fn in methods(ga_generations, alns_iterations).items():
        if only and not any(o.lower() in name.lower() for o in only):
            continue
        t0 = time.perf_counter()
        plan = fn(inst, fleet)
        secs = time.perf_counter() - t0
        rep = check(inst, fleet, plan)
        if not rep.feasible:
            raise AssertionError(f"{name} on the scenario is infeasible: {rep.problems[:3]}")
        rows.append(Row(SCENARIO_STORES, name, rep, secs))
    return rows


def _types_text(fleet: Fleet) -> str:
    parts = []
    for t in fleet.types:
        count = "unlimited" if t.count is None else f"at most {t.count}"
        parts.append(
            f"{t.name} ({t.capacity} units, {count}, fixed {t.fixed_cost:g}, "
            f"{t.cost_per_km:g} per km)"
        )
    return ", ".join(parts)


def _type_cell(rep: Report, fleet: Fleet) -> str:
    counts = rep.type_counts or {}
    return " + ".join(f"{counts.get(t.name, 0)} {t.name}" for t in fleet.types)


def scenario_markdown(rows: list[Row]) -> str:
    fleet = SCENARIO_FLEET
    out = [
        f"## Scenario: {SCENARIO_STORES} stores, delivery slots and two truck sizes\n",
        f"Same stores as the {SCENARIO_STORES}-store table, from "
        f"`generate({SCENARIO_STORES}, seed={SCENARIO_STORES}, "
        f"windows={SCENARIO_WINDOWS:g})`: {SCENARIO_WINDOWS:.0%} of the stores have a 2-4 h "
        "morning or afternoon slot, the rest take deliveries any time the warehouse is open "
        f"(0-{fleet.max_hours:g} h). Trucks: {_types_text(fleet)}. Shift limit "
        f"{fleet.max_hours:g} h, {fleet.service_min:g} min per store, {fleet.reload_min:g} min "
        "reload. Cost = fixed cost per truck + km x that truck's rate. Every plan passed the "
        "checker (windows, counts, capacity per type, shift).\n",
        "The trip-level solvers minimise trip cost (km x the rate of the smallest truck that "
        "fits); fixed costs and waiting are only seen when trips are packed onto trucks. "
        "Gap is cost vs the cheapest method.\n",
        "| Method | Cost | Total km | Total hours | Waiting (h) | Trucks | Trips "
        "| Runtime (s) | Gap vs best |",
        "|---|---:|---:|---:|---:|---|---:|---:|---:|",
    ]
    best = min(r.report.cost for r in rows) if rows else 0.0
    for r in rows:
        rep = r.report
        gap = (rep.cost - best) / best * 100 if best else 0.0
        out.append(
            f"| {r.method} | {rep.cost:.1f} | {rep.km:.1f} | {rep.hours:.1f} | "
            f"{(rep.waiting_min or 0.0) / 60:.1f} | {_type_cell(rep, fleet)} | {rep.trips} | "
            f"{r.seconds:.2f} | {gap:.1f}% |"
        )
    out.append("")
    return "\n".join(out)


def to_markdown(rows: list[Row], fleet: Fleet | None = None) -> str:
    """Main tables. With a mixed fleet a Cost column and per-type truck counts
    are added; with the default fleet the tables are exactly as in 1.0.0."""
    fleet = fleet or Fleet()
    typed = bool(fleet.types)
    out = []
    for n in sorted({r.size for r in rows}):
        group = [r for r in rows if r.size == n]
        best = min(r.report.km for r in group)
        out.append(f"### {n} stores (seed {n})\n")
        if typed:
            out.append(
                "| Method | Total km | Cost | Total hours | Trucks | Trips | Runtime (s) "
                "| Gap vs best |"
            )
            out.append("|---|---:|---:|---:|---|---:|---:|---:|")
        else:
            out.append(
                "| Method | Total km | Total hours | Trucks | Trips | Runtime (s) | Gap vs best |"
            )
            out.append("|---|---:|---:|---:|---:|---:|---:|")
        for r in group:
            gap = (r.report.km - best) / best * 100 if best else 0.0
            if typed:
                out.append(
                    f"| {r.method} | {r.report.km:.1f} | {r.report.cost:.1f} | "
                    f"{r.report.hours:.1f} | {_type_cell(r.report, fleet)} | {r.report.trips} | "
                    f"{r.seconds:.2f} | {gap:.1f}% |"
                )
            else:
                out.append(
                    f"| {r.method} | {r.report.km:.1f} | {r.report.hours:.1f} | "
                    f"{r.report.trucks} | {r.report.trips} | {r.seconds:.2f} | {gap:.1f}% |"
                )
        out.append("")
    return "\n".join(out)


def header(fleet: Fleet, ga_generations: int, alns_iterations: int) -> str:
    limit = "unlimited trucks"
    if fleet.types:
        trucks = f"Fleet: {_types_text(fleet)}, shift limit {fleet.max_hours:g} h, "
        limit = "no overall truck limit"
    else:
        trucks = f"Fleet: capacity {fleet.capacity} units, shift limit {fleet.max_hours:g} h, "
    return (
        "# Benchmark results\n\n"
        "Synthetic data only. Stores are generated with `routeopt.instance.generate(n, seed=n)`; "
        "km = haversine x 1.3 winding factor, minutes = km at 35 km/h.\n\n"
        f"{trucks}"
        f"{fleet.service_min:g} min service per store, {fleet.reload_min:g} min reload "
        f"between trips, {limit}. Every plan below passed the feasibility checker.\n\n"
        f"GA: 30 individuals, {ga_generations} generations, seed 1. "
        f"ALNS: {alns_iterations} iterations, seed 1. "
        "Gap is total km vs the best method on that instance. "
        "Runtime is wall-clock on one laptop core and will differ on your machine; "
        "all other columns are deterministic.\n\n"
        "Reproduce: `python -m routeopt benchmark --out docs/results.md`\n\n"
    )
