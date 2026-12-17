"""Multi-level capacitated lot sizing (MLCLSP) in Pyomo: three formulations of one model.

Variable names follow ``docs/v2-plan.md``: x (production), y (setup), s (stock), r (SKU backlog),
o (overtime per resource), E (echelon stock) and w (facility-location split of production by the
week of echelon demand it serves).

- ``natural``: the model as written in the plan, with a tight big-M.
- ``echelon``: the same model in echelon-stock variables (P&W §13.1.2). It is a linear change of
  variables, so its LP bound equals the natural one. It is kept to show that, and because the
  echelon view is what makes the next form possible.
- ``fl``: the natural model plus a facility-location extended formulation of every item's
  *net echelon demand* (P&W §13.1.3, Stadtler 2003). Echelon demand is data (external demand
  times the BOM), so each item gets the single-item tightening that v1 used for one level.

The facility-location constraints are valid only when every demand is met on time: with
backlog, a unit can be "served" in any week and the split no longer forces production early.
So ``fl`` requires ``backlog=False``, and the formulations are compared without backlog, which is
also the textbook setting (on-time delivery, overtime allowed).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Literal

import numpy as np
import pyomo.environ as pyo
from pyomo.contrib.appsi.solvers import Highs

from lot_sizing.bom import Plant

Formulation = Literal["natural", "echelon", "fl"]
FORMULATIONS: tuple[Formulation, ...] = ("natural", "echelon", "fl")
HIGHS_OPTIONS: dict = {}  # extra HiGHS options for every solve, e.g. {"threads": 1}


def echelon_demand(plant: Plant, external: np.ndarray) -> np.ndarray:
    """Echelon demand D[i, t]: units (or kg) of item i that external demand in week t contains.

    For a recipe this is in the week its SKUs are demanded; it must be made ``lead_time`` weeks
    before that, at the latest, to be on time.
    """
    return plant.dependent(external)


def echelon_initial(plant: Plant) -> np.ndarray:
    """Echelon stock at the start: own stock plus what is already built into successors."""
    e0 = plant.initial_inventory.astype(float).copy()
    for parent, child, qty in zip(plant.bom_parent, plant.bom_child, plant.bom_qty, strict=True):
        e0[child] += qty * plant.initial_inventory[parent]
    return e0


def usable_echelon_initial(plant: Plant, external: np.ndarray) -> np.ndarray:
    """Echelon starting stock that can actually serve demand in the horizon.

    A successor's stock beyond its own echelon demand over the horizon cannot be turned back
    into bulk for other SKUs, so it does not count for the item below. (Without this cap, a
    SKU holding months of stock would cut its recipe's net demand and make the big-M and the
    facility-location split too tight: valid plans would be cut off.)
    """
    total = echelon_demand(plant, external).sum(axis=1)
    usable = np.minimum(plant.initial_inventory.astype(float), total)
    e0 = plant.initial_inventory.astype(float).copy()
    for parent, child, qty in zip(plant.bom_parent, plant.bom_child, plant.bom_qty, strict=True):
        e0[child] += qty * usable[parent]
    return e0


def net_echelon_demand(plant: Plant, external: np.ndarray) -> np.ndarray:
    """Echelon demand left after usable echelon starting stock is used up first (earliest
    weeks)."""
    d = echelon_demand(plant, external).copy()
    left = usable_echelon_initial(plant, external)
    for i in range(plant.n_items):
        for t in range(d.shape[1]):
            used = min(left[i], d[i, t])
            d[i, t] -= used
            left[i] -= used
    return d


def big_m(plant: Plant, external: np.ndarray) -> np.ndarray:
    """Tight big-M per item and week: the resource's hours that week, capped by the item's whole
    net echelon demand (and 0 when a lot could only arrive after the horizon)."""
    n = external.shape[1]
    hours = (plant.capacity + plant.max_overtime)[plant.resource] - plant.setup_time
    line = np.maximum(hours / plant.process_time, 0.0)[:, None] * np.ones(n)
    need = net_echelon_demand(plant, external).sum(axis=1)
    m = np.minimum(line, need[:, None])
    for i in range(plant.n_items):
        lt = int(plant.lead_time[i])
        if lt:
            m[i, n - lt :] = 0.0
    return m


def build_model(
    plant: Plant,
    external: np.ndarray,
    formulation: Formulation = "natural",
    fixed_production: np.ndarray | None = None,
    backlog: bool = True,
) -> pyo.ConcreteModel:
    """Build the MLCLSP for ``external`` demand (items x weeks; zero rows for recipes).

    ``fixed_production`` (items x F) freezes x and y in the first F weeks (rolling horizon).
    """
    if formulation not in FORMULATIONS:
        raise ValueError(f"unknown formulation {formulation!r}")
    if formulation == "fl" and backlog:
        raise ValueError("the facility-location form needs backlog=False")
    n_items, n = external.shape
    m = pyo.ConcreteModel(name=f"mlclsp_{formulation}")
    m.I = pyo.RangeSet(0, n_items - 1)
    m.T = pyo.RangeSet(0, n - 1)
    m.K = pyo.RangeSet(0, len(plant.resources) - 1)
    sku = set(int(i) for i in plant.skus)
    a, b = plant.process_time, plant.setup_time
    f, h, p = plant.setup_cost, plant.holding_cost, plant.backlog_cost
    lead = plant.lead_time.astype(int)
    on = {
        k: [i for i in range(n_items) if plant.resource[i] == k]
        for k in range(len(plant.resources))
    }
    uses = {i: [] for i in range(n_items)}  # i -> [(parent, qty)]
    for parent, child, qty in zip(plant.bom_parent, plant.bom_child, plant.bom_qty, strict=True):
        uses[int(child)].append((int(parent), float(qty)))

    mm = big_m(plant, external)
    if fixed_production is not None:
        frozen = fixed_production.shape[1]
        mm[:, :frozen] = np.maximum(mm[:, :frozen], fixed_production)

    m.x = pyo.Var(m.I, m.T, domain=pyo.NonNegativeReals)
    m.y = pyo.Var(m.I, m.T, domain=pyo.Binary)
    m.o = pyo.Var(m.K, m.T, bounds=lambda _, k, t: (0.0, float(plant.max_overtime[k])))
    m.r = pyo.Var(m.I, m.T, domain=pyo.NonNegativeReals)
    for i in m.I:
        if i not in sku or not backlog:
            for t in m.T:
                m.r[i, t].fix(0.0)  # a recipe cannot be late; it only holds up packing
        m.r[i, n - 1].fix(0.0)  # no backlog left at the end of the horizon

    def arrival(i: int, t: int):
        return m.x[i, t - lead[i]] if t - lead[i] >= 0 else 0.0

    def used(i: int, t: int):
        return sum(q * m.x[j, t] for j, q in uses[i])

    def backlog_change(i: int, t: int):
        return m.r[i, t] - (m.r[i, t - 1] if t > 0 else 0.0)

    if formulation in ("natural", "fl"):
        m.s = pyo.Var(m.I, m.T, domain=pyo.NonNegativeReals)

        def balance(m, i, t):
            prev = plant.initial_inventory[i] if t == 0 else m.s[i, t - 1]
            return prev + arrival(i, t) - m.s[i, t] + backlog_change(i, t) == (
                external[i, t] + used(i, t)
            )

        m.balance = pyo.Constraint(m.I, m.T, rule=balance)
        stock = m.s
    else:  # echelon stock: E_it = s_it + sum_j rho_ij E_jt
        e0 = echelon_initial(plant)
        demand = echelon_demand(plant, external)
        m.E = pyo.Var(m.I, m.T, domain=pyo.NonNegativeReals)

        # Echelon backlog of a recipe = the backlog of the SKUs it is in.
        def ech_backlog(i: int, t: int):
            if i in sku:
                return m.r[i, t]
            return sum(q * m.r[j, t] for j, q in uses[i])

        def balance(m, i, t):
            prev = e0[i] if t == 0 else m.E[i, t - 1]
            change = ech_backlog(i, t) - (ech_backlog(i, t - 1) if t > 0 else 0.0)
            return prev + arrival(i, t) - m.E[i, t] + change == demand[i, t]

        m.balance = pyo.Constraint(m.I, m.T, rule=balance)
        # Physical stock s_it = E_it - sum_j rho_ij E_jt must be >= 0.
        m.physical = pyo.Constraint(
            m.I, m.T, rule=lambda m, i, t: m.E[i, t] - sum(q * m.E[j, t] for j, q in uses[i]) >= 0
        )
        m.s = pyo.Expression(
            m.I, m.T, rule=lambda m, i, t: m.E[i, t] - sum(q * m.E[j, t] for j, q in uses[i])
        )
        stock = m.s

    m.capacity = pyo.Constraint(
        m.K,
        m.T,
        rule=lambda m, k, t: (
            sum(a[i] * m.x[i, t] + b[i] * m.y[i, t] for i in on[k]) <= plant.capacity[k] + m.o[k, t]
        ),
    )
    m.setup_link = pyo.Constraint(m.I, m.T, rule=lambda m, i, t: m.x[i, t] <= mm[i, t] * m.y[i, t])

    if formulation == "fl":
        nd = net_echelon_demand(plant, external)
        # w[i, t, tau]: production started in week t that covers net echelon demand of week tau,
        # arriving in time (t + lead <= tau). A demand nothing can reach in time makes it
        # infeasible, as it should without backlog.
        pairs = [
            (i, t, tau)
            for i in range(n_items)
            for tau in range(n)
            if nd[i, tau] > 1e-9
            for t in range(tau - lead[i] + 1)
        ]
        m.W = pyo.Set(initialize=pairs, dimen=3)
        m.w = pyo.Var(m.W, domain=pyo.NonNegativeReals)
        served_by: dict[tuple[int, int], list[int]] = {}
        made_for: dict[tuple[int, int], list[int]] = {}
        for i, t, tau in pairs:
            served_by.setdefault((i, tau), []).append(t)
            made_for.setdefault((i, t), []).append(tau)
        m.fl_demand = pyo.Constraint(
            list(served_by),
            rule=lambda m, i, tau: sum(m.w[i, t, tau] for t in served_by[i, tau]) == nd[i, tau],
        )
        m.fl_link = pyo.Constraint(
            m.W, rule=lambda m, i, t, tau: m.w[i, t, tau] <= nd[i, tau] * m.y[i, t]
        )
        m.fl_production = pyo.Constraint(
            list(made_for),
            rule=lambda m, i, t: sum(m.w[i, t, tau] for tau in made_for[i, t]) <= m.x[i, t],
        )

    m.cost = pyo.Objective(
        expr=sum(f[i] * m.y[i, t] + h[i] * stock[i, t] for i in m.I for t in m.T)
        + sum(p[i] * m.r[i, t] for i in sku for t in m.T)
        + sum(plant.overtime_cost[k] * m.o[k, t] for k in m.K for t in m.T),
        sense=pyo.minimize,
    )

    if fixed_production is not None:
        for i in m.I:
            for t in range(fixed_production.shape[1]):
                q = float(fixed_production[i, t])
                m.x[i, t].fix(q)
                m.y[i, t].fix(1 if q > 1e-9 else 0)
    return m


TOL = 1e-6


@dataclass
class MLPlan:
    """A multi-level production plan and its cost, recomputed from x alone."""

    production: np.ndarray  # x[i, t]
    setups: np.ndarray  # y[i, t]
    inventory: np.ndarray  # s[i, t]
    backlog: np.ndarray  # r[i, t] (SKUs)
    overtime: np.ndarray  # o[k, t]
    setup_cost: float
    holding_cost: float
    backlog_cost: float
    overtime_cost: float
    excess_hours: float  # load above regular + overtime
    bulk_short: float  # kg packed that the tank had not made in time

    @property
    def total_cost(self) -> float:
        return self.setup_cost + self.holding_cost + self.backlog_cost + self.overtime_cost

    @property
    def feasible(self) -> bool:
        return (
            self.excess_hours <= 1e-6
            and self.bulk_short <= 1e-6
            and float(self.backlog[:, -1].sum()) <= 1e-6
        )


def evaluate(plant: Plant, external: np.ndarray, production: np.ndarray) -> MLPlan:
    """Cost a production plan with the model's cost function.

    SKU stock and backlog follow from the balance equation. Recipe stock is what the tanks made
    (arriving ``lead_time`` weeks later) less what packing drew; a negative value means the plan
    packs bulk that does not exist yet, which is reported as ``bulk_short``.
    """
    x = np.where(production > TOL, production, 0.0)
    y = (x > TOL).astype(float)
    n_items, n = external.shape
    arrive = np.zeros_like(x)
    for i in range(n_items):
        lt = int(plant.lead_time[i])
        arrive[i, lt:] = x[i, : n - lt] if lt else x[i]
    draw = np.zeros_like(x)
    for parent, child, qty in zip(plant.bom_parent, plant.bom_child, plant.bom_qty, strict=True):
        draw[child] += qty * x[parent]
    net = plant.initial_inventory[:, None] + np.cumsum(arrive - external - draw, axis=1)
    s = np.maximum(net, 0.0)
    r = np.where(plant.is_sku[:, None], np.maximum(-net, 0.0), 0.0)
    short = np.where(~plant.is_sku[:, None], np.maximum(-net, 0.0), 0.0)
    load = np.zeros((len(plant.resources), n))
    np.add.at(load, plant.resource, plant.process_time[:, None] * x + plant.setup_time[:, None] * y)
    over = np.maximum(load - plant.capacity[:, None], 0.0)
    o = np.minimum(over, plant.max_overtime[:, None])
    return MLPlan(
        production=x,
        setups=y,
        inventory=s,
        backlog=r,
        overtime=o,
        setup_cost=float(plant.setup_cost @ y.sum(axis=1)),
        holding_cost=float(plant.holding_cost @ s.sum(axis=1)),
        backlog_cost=float(plant.backlog_cost @ r.sum(axis=1)),
        overtime_cost=float(plant.overtime_cost @ o.sum(axis=1)),
        excess_hours=float((over - o).sum()),
        bulk_short=float(short.max(axis=1).sum()),
    )


@dataclass
class MLResult:
    plan: MLPlan
    objective: float
    bound: float
    seconds: float

    @property
    def gap(self) -> float:
        return (self.objective - self.bound) / max(abs(self.objective), 1e-9)


def production_of(model: pyo.ConcreteModel) -> np.ndarray:
    return np.array([[pyo.value(model.x[i, t]) for t in model.T] for i in model.I])


def solve(
    model: pyo.ConcreteModel,
    plant: Plant,
    external: np.ndarray,
    time_limit: float = 60.0,
    mip_gap: float = 1e-3,
) -> MLResult:
    """Solve with HiGHS (APPSI) and re-cost the plan independently with ``evaluate``."""
    solver = Highs()
    solver.config.time_limit = time_limit
    solver.config.mip_gap = mip_gap
    solver.config.load_solution = False
    solver.highs_options = dict(HIGHS_OPTIONS)
    start = time.perf_counter()
    res = solver.solve(model)
    seconds = time.perf_counter() - start
    best = res.best_feasible_objective
    if best is None or best != best:
        raise RuntimeError(f"no feasible plan found: {res.termination_condition}")
    res.solution_loader.load_vars()
    return MLResult(
        plan=evaluate(plant, external, production_of(model)),
        objective=float(best),
        bound=float(res.best_objective_bound),
        seconds=seconds,
    )


def lp_bound(model: pyo.ConcreteModel) -> float:
    """Optimal value of the LP relaxation (setups fractional)."""
    relaxed = model.clone()
    pyo.TransformationFactory("core.relax_integer_vars").apply_to(relaxed)
    return float(Highs().solve(relaxed).best_feasible_objective)
