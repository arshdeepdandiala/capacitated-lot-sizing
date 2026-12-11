"""Planner baseline: periodic order quantity (POQ) per item, then a capacity repair pass.

This is what an ERP/MRP planner does today: MRP sizes lots item by item, ignoring capacity,
and the overloads are fixed afterwards by pulling work into earlier weeks, then by overtime.
"""

from __future__ import annotations

import numpy as np

from lot_sizing.data import Instance
from lot_sizing.model import net_demand

TOL = 1e-9


def poq_periods(inst: Instance) -> np.ndarray:
    """POQ cycle per item, in weeks: EOQ divided by average demand, rounded, at least 1."""
    d_bar = np.maximum(inst.demand.mean(axis=1), TOL)
    cycle = np.sqrt(2 * inst.setup_cost / (inst.holding_cost * d_bar))
    return np.maximum(np.round(cycle), 1).astype(int)


def poq_plan(inst: Instance) -> np.ndarray:
    """MRP lot sizing: each lot covers the net requirements of the next P_i weeks."""
    d, _ = net_demand(inst)
    x = np.zeros_like(d)
    for i, period in enumerate(poq_periods(inst)):
        t = 0
        while t < inst.n_weeks:
            if d[i, t] > TOL:
                x[i, t] = d[i, t : t + period].sum()
                t += period
            else:
                t += 1
    return x


def _load(inst: Instance, x: np.ndarray, t: int) -> float:
    running = x[:, t] > TOL
    return float(inst.process_time @ x[:, t] + inst.setup_time @ running)


def repair_capacity(inst: Instance, x: np.ndarray) -> np.ndarray:
    """Backward pass: move work out of overloaded weeks into earlier weeks with spare hours.

    Items cheapest to hold per line hour move first, and an earlier week where the item already
    runs is preferred (no extra changeover). What cannot move is left for overtime; anything above
    regular + overtime hours is pushed to the next week (late), as a planner would.
    """
    x = x.copy()
    a, b, h = inst.process_time, inst.setup_time, inst.holding_cost
    order = np.argsort(h / a)  # $ per line hour per week of pulling forward
    for t in range(inst.n_weeks - 1, 0, -1):
        for i in order:
            excess = _load(inst, x, t) - inst.capacity[t]
            if excess <= TOL:
                break
            if x[i, t] <= TOL:
                continue
            earlier = sorted(range(t), key=lambda k: (x[i, k] <= TOL, t - k))
            for k in earlier:
                excess = _load(inst, x, t) - inst.capacity[t]
                if excess <= TOL or x[i, t] <= TOL:
                    break
                slack = inst.capacity[k] - _load(inst, x, k)
                new_setup = b[i] if x[i, k] <= TOL else 0.0
                room = (slack - new_setup) / a[i]
                if room <= TOL:
                    continue
                # moving the whole lot also frees this week's changeover
                need = excess / a[i] if x[i, t] * a[i] > excess else x[i, t]
                q = min(x[i, t], room, need)
                x[i, t] -= q
                x[i, k] += q
    for t in range(inst.n_weeks - 1):
        over = _load(inst, x, t) - inst.capacity[t] - inst.max_overtime[t]
        for i in order[::-1]:  # push the item cheapest to be late
            if over <= TOL:
                break
            q = min(x[i, t], over / a[i])
            x[i, t] -= q
            x[i, t + 1] += q
            over = _load(inst, x, t) - inst.capacity[t] - inst.max_overtime[t]
    return x


def planner_plan(inst: Instance) -> np.ndarray:
    """POQ lots, then capacity repair."""
    return repair_capacity(inst, poq_plan(inst))
