"""Capacitated lot-sizing MILP (Pyomo): standard big-M and facility-location formulations.

Variable names follow the README: x (production), y (setup), s (inventory), r (backlog),
o (overtime), and w (facility-location split of production by the week it serves).
"""

from __future__ import annotations

from typing import Literal

import numpy as np
import pyomo.environ as pyo

from lot_sizing.data import Instance

Formulation = Literal["bigm", "fl"]


def net_demand(inst: Instance) -> tuple[np.ndarray, float]:
    """Demand left after starting inventory is used up first, and that inventory's holding cost.

    Starting stock consumed in week t (0-based) sits in the warehouse at the end of weeks
    0 .. t-1, so it costs h * t per unit; stock never used costs h * n. This cost is the same
    for every plan, but it is added so that both formulations report the same total.
    """
    d = inst.demand.copy()
    constant = 0.0
    for i in range(inst.n_items):
        left = inst.initial_inventory[i]
        for t in range(inst.n_weeks):
            used = min(left, d[i, t])
            d[i, t] -= used
            left -= used
            constant += inst.holding_cost[i] * t * used
        constant += inst.holding_cost[i] * inst.n_weeks * left
    return d, constant


def build_model(
    inst: Instance,
    formulation: Formulation = "bigm",
    overtime: bool = True,
    backlog: bool = True,
    fixed_production: np.ndarray | None = None,
) -> pyo.ConcreteModel:
    """Build the CLSP of section 2.

    ``fixed_production`` (items x F) freezes x and y for the first F weeks, for rolling horizon.
    """
    m = pyo.ConcreteModel(name=f"clsp_{formulation}")
    m.I = pyo.RangeSet(0, inst.n_items - 1)
    m.T = pyo.RangeSet(0, inst.n_weeks - 1)
    n = inst.n_weeks
    a, b = inst.process_time, inst.setup_time
    f, h, p = inst.setup_cost, inst.holding_cost, inst.backlog_cost

    m.x = pyo.Var(m.I, m.T, domain=pyo.NonNegativeReals)
    m.y = pyo.Var(m.I, m.T, domain=pyo.Binary)
    m.o = pyo.Var(m.T, bounds=lambda _, t: (0, inst.max_overtime[t] if overtime else 0))

    m.capacity = pyo.Constraint(
        m.T,
        rule=lambda m, t: (
            sum(a[i] * m.x[i, t] + b[i] * m.y[i, t] for i in m.I) <= inst.capacity[t] + m.o[t]
        ),
    )
    big_m = inst.big_m()
    if fixed_production is not None:  # a frozen lot may exceed this window's demand
        frozen = fixed_production.shape[1]
        big_m[:, :frozen] = np.maximum(big_m[:, :frozen], fixed_production)

    if formulation == "bigm":
        m.s = pyo.Var(m.I, m.T, domain=pyo.NonNegativeReals)
        m.r = pyo.Var(m.I, m.T, domain=pyo.NonNegativeReals)

        def balance(m, i, t):
            prev = inst.initial_inventory[i] if t == 0 else m.s[i, t - 1] - m.r[i, t - 1]
            return prev + m.x[i, t] - m.s[i, t] + m.r[i, t] == inst.demand[i, t]

        m.balance = pyo.Constraint(m.I, m.T, rule=balance)
        m.setup_link = pyo.Constraint(
            m.I, m.T, rule=lambda m, i, t: m.x[i, t] <= big_m[i, t] * m.y[i, t]
        )
        for i in m.I:
            m.r[i, n - 1].fix(0)
            if not backlog:
                for t in m.T:
                    m.r[i, t].fix(0)
        m.cost = pyo.Objective(
            expr=sum(
                f[i] * m.y[i, t] + h[i] * m.s[i, t] + p[i] * m.r[i, t] for i in m.I for t in m.T
            )
            + inst.overtime_cost * sum(m.o[t] for t in m.T),
            sense=pyo.minimize,
        )
    elif formulation == "fl":
        d, constant = net_demand(inst)
        pairs = [
            (i, t, tau)
            for i in range(inst.n_items)
            for tau in range(n)
            if d[i, tau] > 0
            for t in range(n)
            if t <= tau or backlog
        ]
        m.W = pyo.Set(initialize=pairs, dimen=3)
        m.w = pyo.Var(m.W, domain=pyo.NonNegativeReals)
        served_by: dict[tuple[int, int], list[int]] = {}
        made_for: dict[tuple[int, int], list[int]] = {}
        for i, t, tau in pairs:
            served_by.setdefault((i, tau), []).append(t)
            made_for.setdefault((i, t), []).append(tau)

        m.demand_met = pyo.Constraint(
            list(served_by),
            rule=lambda m, i, tau: sum(m.w[i, t, tau] for t in served_by[i, tau]) == d[i, tau],
        )
        m.setup_link = pyo.Constraint(
            m.W, rule=lambda m, i, t, tau: m.w[i, t, tau] <= d[i, tau] * m.y[i, t]
        )
        # e = stock made beyond the window's demand; only needed when production is frozen
        line = (inst.capacity + inst.max_overtime)[None, :] / a[:, None]
        m.e = pyo.Var(m.I, m.T, domain=pyo.NonNegativeReals)
        m.production = pyo.Constraint(
            m.I,
            m.T,
            rule=lambda m, i, t: (
                m.x[i, t] == sum(m.w[i, t, tau] for tau in made_for.get((i, t), [])) + m.e[i, t]
            ),
        )
        m.setup_link_e = pyo.Constraint(
            m.I, m.T, rule=lambda m, i, t: m.e[i, t] <= line[i, t] * m.y[i, t]
        )

        def unit_cost(i, t, tau):
            return h[i] * (tau - t) if t <= tau else p[i] * (t - tau)

        m.cost = pyo.Objective(
            expr=sum(f[i] * m.y[i, t] for i in m.I for t in m.T)
            + sum(unit_cost(i, t, tau) * m.w[i, t, tau] for i, t, tau in pairs)
            + sum(h[i] * (n - t) * m.e[i, t] for i in m.I for t in m.T)
            + inst.overtime_cost * sum(m.o[t] for t in m.T)
            + constant,
            sense=pyo.minimize,
        )
    else:
        raise ValueError(f"unknown formulation {formulation!r}")

    if fixed_production is not None:
        for i in m.I:
            for t in range(fixed_production.shape[1]):
                q = float(fixed_production[i, t])
                m.x[i, t].fix(q)
                m.y[i, t].fix(1 if q > 1e-9 else 0)
    return m
