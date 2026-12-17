"""MIP heuristics for the MLCLSP (P&W §3.6): relax-and-fix, then fix-and-optimize.

Both work on the facility-location model of ``multilevel.py`` and only change which setup
variables are integer, fixed or free; every plan they return is re-costed by ``evaluate``.

- **Relax-and-fix** (construction): weeks are taken in blocks. The current block's setups are
  binary, earlier blocks are fixed at the values already chosen, later ones are relaxed to
  [0, 1]. Solve, fix the block, move on. The last solve is a complete plan.
- **Fix-and-optimize** (improvement, Helber and Sahling 2010): from a plan, free the setups of
  one resource (or one block of weeks), fix all others at the incumbent, and re-solve. Keep the
  result if it is cheaper. Repeat over resources and blocks until a pass finds nothing better or
  the time budget runs out.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import numpy as np
import pyomo.environ as pyo
from pyomo.contrib.appsi.solvers import Highs

from lot_sizing import multilevel as ml
from lot_sizing.bom import Plant

TOL = 1e-6


@dataclass
class HeuristicResult:
    plan: ml.MLPlan
    seconds: float
    history: list[tuple[float, float]] = field(default_factory=list)  # (seconds, cost)


def _solve(model: pyo.ConcreteModel, time_limit: float, mip_gap: float = 1e-3):
    solver = Highs()
    solver.config.time_limit = max(time_limit, 1.0)
    solver.config.mip_gap = mip_gap
    solver.config.load_solution = False
    solver.highs_options = dict(ml.HIGHS_OPTIONS)
    res = solver.solve(model)
    best = res.best_feasible_objective
    if best is None or best != best:
        return None
    res.solution_loader.load_vars()
    return float(best)


def _setups(model: pyo.ConcreteModel) -> np.ndarray:
    return np.array([[pyo.value(model.y[i, t]) for t in model.T] for i in model.I])


def relax_and_fix(
    plant: Plant,
    external: np.ndarray,
    block: int = 3,
    sub_limit: float = 10.0,
    formulation: ml.Formulation = "fl",
) -> HeuristicResult:
    """Construct a plan block by block; ``block`` weeks are integer at a time."""
    start = time.perf_counter()
    model = ml.build_model(plant, external, formulation, backlog=False)
    n = external.shape[1]
    for i in model.I:
        for t in model.T:
            model.y[i, t].domain = pyo.UnitInterval
    for first in range(0, n, block):
        weeks = range(first, min(first + block, n))
        for i in model.I:
            for t in weeks:
                model.y[i, t].domain = pyo.Binary
        if _solve(model, sub_limit) is None:
            raise RuntimeError(f"relax-and-fix found no plan at weeks {first}..{weeks[-1]}")
        for i in model.I:
            for t in weeks:
                model.y[i, t].fix(round(pyo.value(model.y[i, t])))
    plan = ml.evaluate(plant, external, ml.production_of(model))
    seconds = time.perf_counter() - start
    return HeuristicResult(plan, seconds, [(seconds, plan.total_cost)])


def neighbourhoods(plant: Plant, n_weeks: int, block: int = 4) -> list[np.ndarray]:
    """Boolean (items x weeks) masks of setups to free: one per resource, one per week block."""
    out = []
    for k in range(len(plant.resources)):
        mask = np.zeros((plant.n_items, n_weeks), dtype=bool)
        mask[plant.resource == k] = True
        out.append(mask)
    for first in range(0, n_weeks, block):
        mask = np.zeros((plant.n_items, n_weeks), dtype=bool)
        mask[:, first : first + block] = True
        out.append(mask)
    return out


def fix_and_optimize(
    plant: Plant,
    external: np.ndarray,
    start_setups: np.ndarray,
    budget: float = 60.0,
    sub_limit: float = 10.0,
    formulation: ml.Formulation = "fl",
) -> HeuristicResult:
    """Improve a plan given by its setup pattern (items x weeks, 0/1)."""
    t0 = time.perf_counter()
    model = ml.build_model(plant, external, formulation, backlog=False)
    incumbent = np.round(start_setups).astype(int)
    for i in model.I:
        for t in model.T:
            model.y[i, t].fix(int(incumbent[i, t]))
    best = _solve(model, sub_limit)
    if best is None:
        raise RuntimeError("the starting setup pattern has no feasible plan")
    best_x = ml.production_of(model)
    history = [(time.perf_counter() - t0, best)]
    improved = True
    while improved and time.perf_counter() - t0 < budget:
        improved = False
        for mask in neighbourhoods(plant, external.shape[1]):
            left = budget - (time.perf_counter() - t0)
            if left <= 1.0:
                break
            for i in model.I:
                for t in model.T:
                    if mask[i, t]:
                        model.y[i, t].unfix()
                        model.y[i, t].value = int(incumbent[i, t])  # warm start
                    else:
                        model.y[i, t].fix(int(incumbent[i, t]))
            value = _solve(model, min(sub_limit, left))
            if value is not None and value < best - 1e-6 * max(1.0, abs(best)):
                best = value
                best_x = ml.production_of(model)
                incumbent = np.round(_setups(model)).astype(int)
                improved = True
                history.append((time.perf_counter() - t0, best))
    plan = ml.evaluate(plant, external, best_x)
    return HeuristicResult(plan, time.perf_counter() - t0, history)


def relax_fix_optimize(
    plant: Plant, external: np.ndarray, budget: float = 60.0, block: int = 3
) -> HeuristicResult:
    """Relax-and-fix for a start, then fix-and-optimize for the rest of the budget."""
    t0 = time.perf_counter()
    first = relax_and_fix(plant, external, block=block, sub_limit=budget / 8)
    rest = budget - (time.perf_counter() - t0)
    second = fix_and_optimize(plant, external, first.plan.setups, budget=max(rest, 1.0))
    seconds = time.perf_counter() - t0
    history = first.history + [(first.seconds + s, c) for s, c in second.history]
    plan = second.plan if second.plan.total_cost <= first.plan.total_cost else first.plan
    return HeuristicResult(plan, seconds, history)
