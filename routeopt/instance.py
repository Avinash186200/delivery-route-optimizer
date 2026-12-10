"""Problem data: one warehouse, many stores, and travel matrices.

Node 0 is always the warehouse. Nodes 1..n are stores.

In real use the two matrices (km and minutes) come from a maps
distance-matrix service, queried once for every pair of locations and cached.
Here they are built from synthetic coordinates so that everything is
reproducible offline:

    km(i, j)      = haversine(i, j) * winding
    minutes(i, j) = km(i, j) / speed_kmh * 60

``winding`` turns straight-line distance into road distance (roads are not
straight). With ``asymmetric > 0`` each direction of a pair gets its own
random time factor, which mimics one-way streets and uphill/downhill legs.
"""

from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass, field
from pathlib import Path

EARTH_RADIUS_KM = 6371.0


@dataclass
class Instance:
    """A routing instance. ``dist[i][j]`` is km, ``time[i][j]`` is minutes."""

    name: str
    demand: list[int]
    dist: list[list[float]]
    time: list[list[float]]
    coords: list[tuple[float, float]] = field(default_factory=list)

    def __post_init__(self) -> None:
        n = len(self.demand)
        if n < 2:
            raise ValueError("need a warehouse and at least one store")
        if self.demand[0] != 0:
            raise ValueError("warehouse (node 0) must have zero demand")
        for name, m in (("dist", self.dist), ("time", self.time)):
            if len(m) != n or any(len(row) != n for row in m):
                raise ValueError(f"{name} matrix must be {n}x{n}")
        if any(q < 0 for q in self.demand):
            raise ValueError("demands must be >= 0")
        if any(x < 0 for m in (self.dist, self.time) for row in m for x in row):
            raise ValueError("distances and times must be >= 0")
        if self.coords and len(self.coords) != n:
            raise ValueError("coords length must match demand length")

    @property
    def n_stores(self) -> int:
        return len(self.demand) - 1

    @property
    def stores(self) -> list[int]:
        return list(range(1, len(self.demand)))

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "demand": self.demand,
            "dist_km": self.dist,
            "time_min": self.time,
            "coords": [list(c) for c in self.coords],
        }

    @classmethod
    def from_dict(cls, d: dict) -> Instance:
        return cls(
            name=d.get("name", "instance"),
            demand=[int(x) for x in d["demand"]],
            dist=[[float(x) for x in row] for row in d["dist_km"]],
            time=[[float(x) for x in row] for row in d["time_min"]],
            coords=[(float(a), float(b)) for a, b in d.get("coords", [])],
        )

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), indent=1), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> Instance:
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def haversine_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Great-circle distance in km between two (lat, lon) points in degrees."""
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(h)))


def build_matrices(
    coords: list[tuple[float, float]],
    winding: float = 1.3,
    speed_kmh: float = 35.0,
    asymmetric: float = 0.0,
    seed: int = 0,
) -> tuple[list[list[float]], list[list[float]]]:
    """Road km and drive minutes for every ordered pair of points.

    ``asymmetric`` is the half-width of a uniform factor applied to each
    direction's time separately, e.g. 0.15 means each leg is 85%-115% of the
    symmetric time. Distances stay symmetric.
    """
    if winding < 1.0:
        raise ValueError("winding must be >= 1 (roads are never shorter than a straight line)")
    if speed_kmh <= 0:
        raise ValueError("speed_kmh must be positive")
    if not 0.0 <= asymmetric < 1.0:
        raise ValueError("asymmetric must be in [0, 1)")
    rng = random.Random(seed)
    n = len(coords)
    dist = [[0.0] * n for _ in range(n)]
    time = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            km = round(haversine_km(coords[i], coords[j]) * winding, 3)
            dist[i][j] = dist[j][i] = km
            base = km / speed_kmh * 60.0
            if asymmetric:
                time[i][j] = round(base * rng.uniform(1 - asymmetric, 1 + asymmetric), 3)
                time[j][i] = round(base * rng.uniform(1 - asymmetric, 1 + asymmetric), 3)
            else:
                time[i][j] = time[j][i] = round(base, 3)
    return dist, time


def generate(
    n_stores: int,
    seed: int = 0,
    radius_km: float = 40.0,
    demand_range: tuple[int, int] = (2, 12),
    winding: float = 1.3,
    speed_kmh: float = 35.0,
    asymmetric: float = 0.0,
    center: tuple[float, float] = (19.0, 73.0),
) -> Instance:
    """Seeded synthetic instance: stores scattered around a central warehouse.

    Stores are placed in a few loose towns (Gaussian blobs) plus some
    scattered points, which is what a real store map tends to look like.
    ``center`` is an arbitrary (lat, lon); nothing depends on it being real.
    """
    if n_stores < 1:
        raise ValueError("n_stores must be >= 1")
    lo, hi = demand_range
    if lo < 1 or hi < lo:
        raise ValueError("demand_range must be (lo, hi) with 1 <= lo <= hi")
    rng = random.Random(seed)
    km_per_deg_lat = 111.0
    km_per_deg_lon = 111.0 * math.cos(math.radians(center[0]))

    def to_latlon(dx_km: float, dy_km: float) -> tuple[float, float]:
        return (
            round(center[0] + dy_km / km_per_deg_lat, 6),
            round(center[1] + dx_km / km_per_deg_lon, 6),
        )

    n_towns = max(2, n_stores // 20)
    towns = []
    for _ in range(n_towns):
        r = radius_km * math.sqrt(rng.uniform(0.15, 1.0))
        a = rng.uniform(0, 2 * math.pi)
        towns.append((r * math.cos(a), r * math.sin(a)))

    coords = [center]
    for _ in range(n_stores):
        if rng.random() < 0.7:
            tx, ty = rng.choice(towns)
            dx, dy = tx + rng.gauss(0, radius_km * 0.08), ty + rng.gauss(0, radius_km * 0.08)
        else:
            r = radius_km * math.sqrt(rng.random())
            a = rng.uniform(0, 2 * math.pi)
            dx, dy = r * math.cos(a), r * math.sin(a)
        coords.append(to_latlon(dx, dy))

    demand = [0] + [rng.randint(lo, hi) for _ in range(n_stores)]
    dist, time = build_matrices(coords, winding, speed_kmh, asymmetric, seed=seed + 1)
    return Instance(
        name=f"synthetic-n{n_stores}-s{seed}" + ("-asym" if asymmetric else ""),
        demand=demand,
        dist=dist,
        time=time,
        coords=coords,
    )


def tiny_instance() -> Instance:
    """A hand-written 6-store instance, small enough to check by hand.

    Distances are made up (km). Times assume 30 km/h, so minutes = 2 * km.
    """
    d = [
        [0, 12, 18, 25, 9, 30, 22],
        [12, 0, 7, 16, 10, 22, 19],
        [18, 7, 0, 10, 15, 16, 21],
        [25, 16, 10, 0, 20, 8, 17],
        [9, 10, 15, 20, 0, 24, 13],
        [30, 22, 16, 8, 24, 0, 14],
        [22, 19, 21, 17, 13, 14, 0],
    ]
    dist = [[float(x) for x in row] for row in d]
    time = [[2.0 * x for x in row] for row in d]
    return Instance(name="tiny-6", demand=[0, 4, 3, 5, 2, 6, 4], dist=dist, time=time)
