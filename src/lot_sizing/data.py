"""Instances: a documented synthetic generator for a single bottleneck filling line.

Every number below is a stated assumption (see data/README.md). The generator is seeded, so
the same seed always gives the same instance.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np

PROCESSED_DIR = Path("data/processed")

HOURS_PER_WEEK = 80.0  # two 8-hour shifts, five days
MAX_OVERTIME = 16.0  # one Saturday, two shifts
OVERTIME_COST = 150.0  # $/h: crew premium plus line overhead
CREW_COST = 60.0  # $/h of changeover labour
CARRYING_RATE = 0.25  # per year, share of unit cost
BACKLOG_RATE = 0.10  # per week, share of unit cost (late-delivery penalty, lost goodwill)


@dataclass(frozen=True)
class Instance:
    """One lot-sizing instance. Arrays are (items,) or (items, weeks)."""

    items: list[str]
    demand: np.ndarray  # d[i, t], cases
    capacity: np.ndarray  # C[t], h
    max_overtime: np.ndarray  # O_bar[t], h
    process_time: np.ndarray  # a[i], h / case
    setup_time: np.ndarray  # b[i], h
    setup_cost: np.ndarray  # f[i], $
    holding_cost: np.ndarray  # h[i], $ / case / week
    backlog_cost: np.ndarray  # p[i], $ / case / week
    overtime_cost: float  # c_O, $ / h
    initial_inventory: np.ndarray  # s[i, 0], cases

    @property
    def n_items(self) -> int:
        return len(self.items)

    @property
    def n_weeks(self) -> int:
        return self.demand.shape[1]

    def window(self, start: int, length: int) -> Instance:
        """Weeks start .. start+length-1 as a new instance (same items and costs)."""
        stop = start + length
        if start < 0 or stop > self.n_weeks:
            raise ValueError(f"window {start}..{stop - 1} outside 0..{self.n_weeks - 1}")
        return Instance(
            items=self.items,
            demand=self.demand[:, start:stop].copy(),
            capacity=self.capacity[start:stop].copy(),
            max_overtime=self.max_overtime[start:stop].copy(),
            process_time=self.process_time,
            setup_time=self.setup_time,
            setup_cost=self.setup_cost,
            holding_cost=self.holding_cost,
            backlog_cost=self.backlog_cost,
            overtime_cost=self.overtime_cost,
            initial_inventory=self.initial_inventory.copy(),
        )

    def utilisation(self) -> float:
        """Average processing load (no setups) as a share of regular hours."""
        load = self.process_time @ self.demand
        return float(load.sum() / self.capacity.sum())

    def big_m(self) -> np.ndarray:
        """Tight big-M per item and week: line capacity that week, capped by net total demand."""
        line = (self.capacity + self.max_overtime)[None, :] - self.setup_time[:, None]
        line = line / self.process_time[:, None]
        net = np.maximum(self.demand.sum(axis=1) - self.initial_inventory, 0.0)
        return np.maximum(np.minimum(line, net[:, None]), 0.0)


def generate_instance(
    seed: int = 7,
    n_items: int = 10,
    n_weeks: int = 12,
    utilisation: float = 0.70,
    seasonality: float = 0.15,
    noise_cv: float = 0.20,
    initial_weeks: float = 1.0,
) -> Instance:
    """Synthetic consumer-goods filling line.

    Volumes follow an ABC-like lognormal mix, each item has its own annual season, and demand is
    scaled so that processing (without setups) uses ``utilisation`` of regular hours on average.
    """
    rng = np.random.default_rng(seed)
    items = [f"P{i + 1:02d}" for i in range(n_items)]

    base = rng.lognormal(mean=0.0, sigma=0.8, size=n_items)
    phase = rng.uniform(0, 2 * np.pi, size=n_items)
    weeks = np.arange(n_weeks)
    season = 1 + seasonality * np.sin(2 * np.pi * weeks[None, :] / 52 + phase[:, None])
    noise = rng.gamma(shape=1 / noise_cv**2, scale=noise_cv**2, size=(n_items, n_weeks))
    shape = base[:, None] * season * noise

    rate = rng.uniform(100, 250, size=n_items)  # cases per hour
    process_time = 1 / rate
    capacity = np.full(n_weeks, HOURS_PER_WEEK)
    scale = utilisation * capacity.sum() / (process_time @ shape).sum()
    demand = np.round(shape * scale)

    setup_time = np.round(rng.uniform(2, 6, size=n_items) * 2) / 2  # half-hour steps
    scrap = rng.uniform(100, 400, size=n_items)
    setup_cost = np.round(CREW_COST * setup_time + scrap)
    unit_cost = rng.uniform(20, 60, size=n_items)
    holding_cost = np.round(unit_cost * CARRYING_RATE / 52, 3)
    backlog_cost = np.round(unit_cost * BACKLOG_RATE, 2)
    initial_inventory = np.round(initial_weeks * demand.mean(axis=1))

    return Instance(
        items=items,
        demand=demand,
        capacity=capacity,
        max_overtime=np.full(n_weeks, MAX_OVERTIME),
        process_time=process_time,
        setup_time=setup_time,
        setup_cost=setup_cost,
        holding_cost=holding_cost,
        backlog_cost=backlog_cost,
        overtime_cost=OVERTIME_COST,
        initial_inventory=initial_inventory,
    )


def save_instance(inst: Instance, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {k: (v.tolist() if isinstance(v, np.ndarray) else v) for k, v in asdict(inst).items()}
    path.write_text(json.dumps(data, indent=1))


def load_instance(path: Path) -> Instance:
    raw = json.loads(Path(path).read_text())
    return Instance(
        **{
            k: (np.asarray(v, dtype=float) if isinstance(v, list) and k != "items" else v)
            for k, v in raw.items()
        }
    )


def main() -> None:
    """Write the base case (64 weeks: 52 simulated + a 12-week look-ahead) and print a summary."""
    inst = generate_instance(n_weeks=64)
    path = PROCESSED_DIR / "base_case.json"
    save_instance(inst, path)
    print(f"wrote {path}: {inst.n_items} items x {inst.n_weeks} weeks")
    print(f"utilisation without setups: {inst.utilisation():.1%}")
    setup_share = inst.setup_time.sum() / HOURS_PER_WEEK
    print(f"one setup of every item would take {setup_share:.0%} of a regular week")


if __name__ == "__main__":
    main()
