"""Optional route plots. Needs matplotlib; everything else in the package does not."""

from __future__ import annotations

from pathlib import Path

from .evaluate import Plan, trip_km
from .instance import Instance


def have_matplotlib() -> bool:
    try:
        import matplotlib  # noqa: F401
    except ImportError:
        return False
    return True


def _draw(ax, inst: Instance, plan: Plan, title: str) -> None:
    import matplotlib.pyplot as plt

    xy = [(lon, lat) for lat, lon in inst.coords]
    cmap = plt.get_cmap("tab20")
    colour = 0
    for truck in plan:
        for n, trip in enumerate(truck):
            if not trip:
                continue
            path = [xy[0]] + [xy[s] for s in trip] + [xy[0]]
            xs, ys = zip(*path, strict=True)
            ax.plot(
                xs,
                ys,
                color=cmap(colour % 20),
                lw=1.4,
                ls="-" if n == 0 else "--",
                alpha=0.9,
            )
        colour += 1
    sx, sy = zip(*xy[1:], strict=True)
    ax.scatter(sx, sy, s=10, color="#333333", zorder=3)
    ax.scatter([xy[0][0]], [xy[0][1]], s=120, marker="s", color="#d62728", zorder=4)
    km = sum(trip_km(inst, t) for tr in plan for t in tr)
    ax.set_title(f"{title}\n{km:.0f} km", fontsize=10)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_aspect("equal", adjustable="datalim")


def save_plans(inst: Instance, plans: dict[str, Plan], out_dir: Path, stem: str) -> Path | None:
    """Save the farthest-first plan next to the best plan. Returns the file path.

    One colour per truck; solid line = first trip, dashed = secondary trips.
    Returns None (and does nothing) if matplotlib is not installed or the
    instance has no coordinates.
    """
    if not have_matplotlib() or not inst.coords or not plans:
        return None
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    original = "Farthest-first + secondary trips"
    best = min(plans, key=lambda k: sum(trip_km(inst, t) for tr in plans[k] for t in tr))
    chosen = [k for k in (original, best) if k in plans]
    chosen = list(dict.fromkeys(chosen))
    fig, axes = plt.subplots(1, len(chosen), figsize=(5.5 * len(chosen), 5.2))
    if len(chosen) == 1:
        axes = [axes]
    for ax, name in zip(axes, chosen, strict=True):
        _draw(ax, inst, plans[name], name)
    fig.suptitle(f"{inst.n_stores} stores, warehouse = red square", fontsize=11)
    fig.tight_layout()
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{stem}.png"
    fig.savefig(path, dpi=90)
    plt.close(fig)
    return path
