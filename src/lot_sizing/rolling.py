"""Rolling-horizon re-planning with a frozen window, and plan nervousness.

Each week k the planner sees a forecast for weeks k .. k+H-1, keeps the first F weeks of last
week's plan (the frozen window), re-plans the rest, and executes week k against actual demand.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from lot_sizing.baseline import planner_plan
from lot_sizing.data import Instance
from lot_sizing.model import build_model
from lot_sizing.solve import Plan, evaluate, solve

HORIZON = 12
FORECAST_CV = 0.25  # forecast error (coefficient of variation) at long lead times
FULL_ERROR_LEAD = 8  # error grows with lead time and reaches FORECAST_CV at 8 weeks
SAFETY_Z = 1.65  # safety stock factor (about 95% cycle service over the protection period)

Planner = Callable[[Instance, np.ndarray | None], np.ndarray]


def forecast(
    actual: np.ndarray, week: int, horizon: int, cv: float = FORECAST_CV, seed: int = 0
) -> np.ndarray:
    """Forecast made in ``week`` for the next ``horizon`` weeks.

    The current week is known (firm orders). Further out, the error is multiplicative and
    grows with the square root of lead time, like a random walk.
    """
    rng = np.random.default_rng([seed, week])
    lead = np.arange(horizon)
    sigma = cv * np.sqrt(np.minimum(lead, FULL_ERROR_LEAD) / FULL_ERROR_LEAD)
    noise = rng.normal(0.0, 1.0, size=(actual.shape[0], horizon)) * sigma[None, :]
    return np.round(np.maximum(actual[:, week : week + horizon] * (1 + noise), 0.0))


def safety_stock(
    actual: Instance, frozen_weeks: int, cv: float = FORECAST_CV, z: float = SAFETY_Z
) -> np.ndarray:
    """Buffer per item against forecast error over the weeks the plan cannot react to.

    Production is fixed for the frozen weeks plus the week being made, so the buffer covers
    F + 1 weeks of error, each with the forecast's CV at that lead time (errors independent).
    """
    leads = np.arange(1, frozen_weeks + 2)
    sigma = cv * np.sqrt(np.minimum(leads, FULL_ERROR_LEAD) / FULL_ERROR_LEAD)
    return np.round(z * actual.demand.mean(axis=1) * np.sqrt((sigma**2).sum()))


def milp_planner(time_limit: float = 20.0, mip_gap: float = 0.005) -> Planner:
    def plan(inst: Instance, frozen: np.ndarray | None) -> np.ndarray:
        model = build_model(inst, "fl", fixed_production=frozen)
        return solve(model, inst, time_limit=time_limit, mip_gap=mip_gap).plan.production

    return plan


def rule_planner(inst: Instance, frozen: np.ndarray | None) -> np.ndarray:
    """ERP planner: frozen lots act as scheduled receipts, MRP + repair re-plans the rest."""
    if frozen is None or frozen.shape[1] == 0:
        return planner_plan(inst)
    f = frozen.shape[1]
    projected = inst.initial_inventory + frozen.sum(axis=1) - inst.demand[:, :f].sum(axis=1)
    rest = inst.window(f, inst.n_weeks - f)
    demand = rest.demand.copy()
    demand[:, 0] += np.maximum(-projected, 0.0)  # backlog carried into the free weeks
    free = Instance(
        **{
            **rest.__dict__,
            "demand": demand,
            "initial_inventory": np.maximum(projected, 0.0),
        }
    )
    return np.concatenate([frozen, planner_plan(free)], axis=1)


@dataclass
class RollingResult:
    plan: Plan  # what was actually executed, costed on actual demand
    fill_rate: float  # share of demand shipped in the week it was due
    nervousness: float  # share of setup decisions changed between consecutive plans
    near_nervousness: float  # the same, for the next 4 weeks only (what the floor feels)
    seconds: float


def fill_rate(inst: Instance, production: np.ndarray) -> float:
    """Units shipped on time over units demanded; old backlog is served first."""
    on_hand = inst.initial_inventory.copy()
    backlog = np.zeros(inst.n_items)
    on_time = 0.0
    for t in range(production.shape[1]):
        available = on_hand + production[:, t]
        to_backlog = np.minimum(available, backlog)
        available -= to_backlog
        backlog -= to_backlog
        ship = np.minimum(available, inst.demand[:, t])
        on_time += ship.sum()
        backlog += inst.demand[:, t] - ship
        on_hand = available - ship
    return float(on_time / inst.demand[:, : production.shape[1]].sum())


def simulate(
    actual: Instance,
    planner: Planner,
    frozen_weeks: int,
    weeks: int = 52,
    horizon: int = HORIZON,
    cv: float = FORECAST_CV,
    seed: int = 0,
    near_weeks: int = 4,
    safety_z: float = SAFETY_Z,
) -> RollingResult:
    """Re-plan every week for ``weeks`` weeks; ``actual`` must cover weeks + horizon - 1."""
    import time

    if actual.n_weeks < weeks + horizon - 1:
        raise ValueError("actual demand must cover the last plan's horizon")
    start = time.perf_counter()
    executed = np.zeros((actual.n_items, weeks))
    net = actual.initial_inventory.copy()  # on hand minus backlog
    previous: np.ndarray | None = None
    buffer = safety_stock(actual, frozen_weeks, cv=cv, z=safety_z)  # held back, as MRP does
    changes, decisions, near_changes, near_decisions = 0, 0, 0, 0
    for k in range(weeks):
        window = actual.window(k, horizon)
        demand = forecast(actual.demand, k, horizon, cv=cv, seed=seed)
        free = net - buffer  # stock above the safety stock is what planning may use
        demand[:, 0] += np.maximum(-free, 0.0)  # backlog and any safety-stock shortfall
        inst = Instance(
            **{**window.__dict__, "demand": demand, "initial_inventory": np.maximum(free, 0.0)}
        )
        frozen = None
        if previous is not None and frozen_weeks > 0:
            frozen = previous[:, 1 : 1 + frozen_weeks]
        plan = planner(inst, frozen)
        if previous is not None:
            changed = (previous[:, 1:] > 1e-6) != (plan[:, : horizon - 1] > 1e-6)
            near = min(near_weeks, horizon - 1)
            changes += int(changed.sum())
            decisions += changed.size
            near_changes += int(changed[:, :near].sum())
            near_decisions += changed[:, :near].size
        executed[:, k] = plan[:, 0]
        net = net + plan[:, 0] - actual.demand[:, k]
        previous = plan
    history = actual.window(0, weeks)
    return RollingResult(
        plan=evaluate(history, executed),
        fill_rate=fill_rate(history, executed),
        nervousness=changes / max(decisions, 1),
        near_nervousness=near_changes / max(near_decisions, 1),
        seconds=time.perf_counter() - start,
    )
