"""Genetic algorithm on giant tours, with an optimal split.

Chromosome: a **giant tour**, i.e. a permutation of all stores with no
warehouse visits in it. It is turned into trips by :func:`split`, which
finds the best way to cut the tour into consecutive trips (Prins, 2004).
Split is a shortest path on a small DAG: node ``i`` means "the first ``i``
stores of the tour are served", and arc ``i -> j`` is one trip serving tour
positions ``i..j-1``, allowed only if it fits capacity and the shift limit.
So every chromosome decodes to a feasible set of trips, and the GA never
needs repair or penalties.

Operators: tournament selection, order crossover (OX), swap or inversion
mutation, elitism. The first individual is the farthest-first solution
written as a giant tour, so the GA starts no worse than the original method.
An optional **education** step (the memetic part) runs local search on some
children and writes the improved trips back into the chromosome.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field, replace

from . import farthest_first, local_search
from .evaluate import EPS, Fleet, Plan, Trip, pack_trips
from .instance import Instance


def split(inst: Instance, fleet: Fleet, tour: list[int]) -> tuple[float, list[Trip]]:
    """Optimal split of a giant tour into trips. Returns (km, trips).

    O(n * L) where L is the longest feasible trip. Raises if some store
    cannot be served even on its own trip.
    """
    d, t, dem = inst.dist, inst.time, inst.demand
    n = len(tour)
    best = [math.inf] * (n + 1)
    pred = [-1] * (n + 1)
    best[0] = 0.0
    for i in range(n):
        if best[i] == math.inf:
            continue
        load = 0
        km = 0.0
        mins = 0.0
        prev = 0
        for j in range(i, n):
            s = tour[j]
            load += dem[s]
            if load > fleet.capacity:
                break
            km += d[prev][s]
            mins += t[prev][s] + fleet.service_min
            if mins > fleet.max_min + EPS:
                break  # minutes so far only grow, so no longer trip can fit
            if mins + t[s][0] <= fleet.max_min + EPS:
                cost = best[i] + km + d[s][0]
                if cost < best[j + 1] - 1e-12:
                    best[j + 1] = cost
                    pred[j + 1] = i
            prev = s
    if best[n] == math.inf:
        raise ValueError("tour cannot be split: some store does not fit any trip")
    trips: list[Trip] = []
    j = n
    while j > 0:
        i = pred[j]
        trips.append(list(tour[i:j]))
        j = i
    trips.reverse()
    return best[n], trips


def order_crossover(p1: list[int], p2: list[int], rng: random.Random) -> list[int]:
    """OX: copy a slice of p1, fill the rest in p2's order after the slice."""
    n = len(p1)
    if n < 2:
        return list(p1)
    a, b = sorted(rng.sample(range(n + 1), 2))
    child: list[int | None] = [None] * n
    child[a:b] = p1[a:b]
    taken = set(p1[a:b])
    fill = [g for g in p2[b:] + p2[:b] if g not in taken]
    pos = b % n
    for g in fill:
        while child[pos] is not None:
            pos = (pos + 1) % n
        child[pos] = g
    return [int(g) for g in child]  # type: ignore[arg-type]


def swap_mutation(tour: list[int], rng: random.Random) -> list[int]:
    t = list(tour)
    if len(t) >= 2:
        i, j = rng.sample(range(len(t)), 2)
        t[i], t[j] = t[j], t[i]
    return t


def inversion_mutation(tour: list[int], rng: random.Random) -> list[int]:
    t = list(tour)
    if len(t) >= 2:
        i, j = sorted(rng.sample(range(len(t)), 2))
        t[i : j + 1] = t[i : j + 1][::-1]
    return t


@dataclass
class GAResult:
    trips: list[Trip]
    km: float
    history: list[float] = field(default_factory=list)

    def plan(self, inst: Instance, fleet: Fleet) -> Plan:
        return pack_trips(inst, fleet, self.trips)


def solve(
    inst: Instance,
    fleet: Fleet,
    pop_size: int = 30,
    generations: int = 150,
    tournament: int = 3,
    elite: int = 2,
    p_mutation: float = 0.3,
    p_educate: float = 0.1,
    seed: int = 0,
) -> GAResult:
    """Run the GA. ``p_educate=0`` gives a plain GA with no local search."""
    if pop_size < 2 or not 0 <= elite < pop_size:
        raise ValueError("need pop_size >= 2 and 0 <= elite < pop_size")
    rng = random.Random(seed)
    stores = inst.stores

    def evaluate(tour: list[int]) -> tuple[float, list[int]]:
        km, trips = split(inst, fleet, tour)
        if p_educate and rng.random() < p_educate:
            trips = local_search.improve(inst, fleet, trips)
            tour = [s for trip in trips for s in trip]
            km, _ = split(inst, fleet, tour)
        return km, tour

    seed_plan = farthest_first.solve(inst, replace(fleet, num_trucks=None))
    seed_tour = [s for truck in seed_plan.plan for trip in truck for s in trip]
    population: list[tuple[float, list[int]]] = [(split(inst, fleet, seed_tour)[0], seed_tour)]
    seen = {tuple(seed_tour)}
    attempts = 0
    while len(population) < pop_size and attempts < pop_size * 20:
        attempts += 1
        tour = list(stores)
        rng.shuffle(tour)
        if tuple(tour) in seen:
            continue
        seen.add(tuple(tour))
        population.append(evaluate(tour))
    population.sort(key=lambda x: x[0])

    def pick() -> list[int]:
        group = rng.sample(population, min(tournament, len(population)))
        return min(group, key=lambda x: x[0])[1]

    history = [population[0][0]]
    for _ in range(generations):
        nxt = population[:elite]
        keys = {tuple(t) for _, t in nxt}
        tries = 0
        while len(nxt) < pop_size and tries < pop_size * 10:
            tries += 1
            child = order_crossover(pick(), pick(), rng)
            if rng.random() < p_mutation:
                op = swap_mutation if rng.random() < 0.5 else inversion_mutation
                child = op(child, rng)
            km, child = evaluate(child)
            key = tuple(child)
            if key in keys:
                continue
            keys.add(key)
            nxt.append((km, child))
        population = sorted(nxt, key=lambda x: x[0])
        history.append(population[0][0])

    best_tour = population[0][1]
    km, trips = split(inst, fleet, best_tour)
    return GAResult(trips=trips, km=km, history=history)
