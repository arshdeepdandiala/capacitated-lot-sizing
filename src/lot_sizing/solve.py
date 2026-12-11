"""Solve a model with HiGHS, and cost any production plan with the same objective."""

from __future__ import annotations

import time
from dataclasses import dataclass

import numpy as np
import pyomo.environ as pyo
from pyomo.contrib.appsi.solvers import Highs

from lot_sizing.data import Instance

TOL = 1e-6


@dataclass
class Plan:
    """A production plan and its cost, split the way a plant controller would read it."""

    production: np.ndarray  # x[i, t]
    setups: np.ndarray  # y[i, t] (0/1)
    inventory: np.ndarray  # s[i, t]
    backlog: np.ndarray  # r[i, t]
    overtime: np.ndarray  # o[t]
    setup_cost: float
    holding_cost: float
    backlog_cost: float
    overtime_cost: float
    excess_hours: float = 0.0  # load above regular + overtime (infeasible if > 0)

    @property
    def total_cost(self) -> float:
        return self.setup_cost + self.holding_cost + self.backlog_cost + self.overtime_cost

    @property
    def feasible(self) -> bool:
        return self.excess_hours <= 1e-6 and float(self.backlog[:, -1].sum()) <= 1e-6


def evaluate(inst: Instance, production: np.ndarray) -> Plan:
    """Cost a production plan: inventory and backlog follow from the balance equation."""
    x = np.where(production > TOL, production, 0.0)
    y = (x > TOL).astype(float)
    net = np.cumsum(x - inst.demand, axis=1) + inst.initial_inventory[:, None]
    s = np.maximum(net, 0.0)
    r = np.maximum(-net, 0.0)
    load = inst.process_time @ x + inst.setup_time @ y
    over = np.maximum(load - inst.capacity, 0.0)
    o = np.minimum(over, inst.max_overtime)
    return Plan(
        production=x,
        setups=y,
        inventory=s,
        backlog=r,
        overtime=o,
        setup_cost=float(inst.setup_cost @ y.sum(axis=1)),
        holding_cost=float(inst.holding_cost @ s.sum(axis=1)),
        backlog_cost=float(inst.backlog_cost @ r.sum(axis=1)),
        overtime_cost=float(inst.overtime_cost * o.sum()),
        excess_hours=float((over - o).sum()),
    )


@dataclass
class SolveResult:
    plan: Plan
    objective: float
    bound: float
    seconds: float

    @property
    def gap(self) -> float:
        return (self.objective - self.bound) / max(abs(self.objective), 1e-9)


def solve(
    model: pyo.ConcreteModel,
    inst: Instance,
    time_limit: float = 60.0,
    mip_gap: float = 1e-4,
) -> SolveResult:
    """Solve with HiGHS through Pyomo's APPSI interface and re-cost the plan independently."""
    solver = Highs()
    solver.config.time_limit = time_limit
    solver.config.mip_gap = mip_gap
    solver.config.load_solution = False  # load explicitly, also after a time limit
    start = time.perf_counter()
    res = solver.solve(model)
    seconds = time.perf_counter() - start
    if (
        not res.best_feasible_objective
        or res.best_feasible_objective != res.best_feasible_objective
    ):
        raise RuntimeError(f"no feasible plan found: {res.termination_condition}")
    res.solution_loader.load_vars()
    x = np.array([[pyo.value(model.x[i, t]) for t in model.T] for i in model.I])
    return SolveResult(
        plan=evaluate(inst, x),
        objective=float(res.best_feasible_objective),
        bound=float(res.best_objective_bound),
        seconds=seconds,
    )


def lp_bound(model: pyo.ConcreteModel) -> float:
    """Optimal value of the LP relaxation (setups allowed to be fractional)."""
    relaxed = model.clone()
    pyo.TransformationFactory("core.relax_integer_vars").apply_to(relaxed)
    return float(Highs().solve(relaxed).best_feasible_objective)
