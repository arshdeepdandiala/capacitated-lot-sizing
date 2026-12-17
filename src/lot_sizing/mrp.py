"""Baseline: what the ERP does today. MRP level by level, then capacity repair per resource.

1. **SKUs (level 0):** POQ lot sizes on net demand, as in v1, ignoring capacity.
2. **CRP on each packing line:** v1's repair. Move work into earlier weeks with spare hours,
   then overtime, then push the rest a week late.
3. **Explode** the repaired packing plan through the BOM into recipe requirements, net them
   against bulk on hand, and offset by the one-week lead time.
4. **Recipes (level 1):** POQ on those requirements, then CRP on each tank.

The planner repairs packing first and only then sees what that does to the tanks, which is
exactly the sequential logic the multi-level model replaces.

**Material check.** Bulk made in week t is only ready in week t + 1, and a tank lot that CRP
pushed late arrives late. As an ERP's component availability check does, the last pass walks
forward through the weeks: packing that needs more bulk than is on hand is cut back (SKUs that
share a recipe in proportion) and moved to the next week. The SKUs are then late instead of the
plan packing bulk that does not exist.
"""

from __future__ import annotations

import numpy as np

from lot_sizing.baseline import poq_plan, repair_capacity
from lot_sizing.bom import Plant
from lot_sizing.data import Instance

TOL = 1e-9


def resource_view(plant: Plant, k: int, demand: np.ndarray, initial: np.ndarray) -> Instance:
    """A v1 single-resource instance for the items on resource ``k``."""
    on = np.flatnonzero(plant.resource == k)
    n = demand.shape[1]
    return Instance(
        items=[plant.items[i] for i in on],
        demand=demand[on],
        capacity=np.full(n, float(plant.capacity[k])),
        max_overtime=np.full(n, float(plant.max_overtime[k])),
        process_time=plant.process_time[on],
        setup_time=plant.setup_time[on],
        setup_cost=plant.setup_cost[on],
        holding_cost=plant.holding_cost[on],
        backlog_cost=np.where(plant.is_sku[on], plant.backlog_cost[on], 1.0),
        overtime_cost=float(plant.overtime_cost[k]),
        initial_inventory=initial[on],
    )


def recipe_requirements(plant: Plant, packing: np.ndarray) -> np.ndarray:
    """Net recipe requirements by the week production must *start* (lead-time offset).

    Bulk on hand covers the earliest packing first. A requirement that falls before week 0 after
    the offset is past due and is released in week 0.
    """
    n = packing.shape[1]
    gross = np.zeros_like(packing)
    for parent, child, qty in zip(plant.bom_parent, plant.bom_child, plant.bom_qty, strict=True):
        gross[child] += qty * packing[parent]
    out = np.zeros_like(packing)
    for r in plant.recipes:
        left = float(plant.initial_inventory[r])
        lead = int(plant.lead_time[r])
        for t in range(n):
            used = min(left, gross[r, t])
            left -= used
            need = gross[r, t] - used
            if need > TOL:
                out[r, max(t - lead, 0)] += need
    return out


def material_check(plant: Plant, x: np.ndarray) -> np.ndarray:
    """Forward pass: cut packing to the bulk on hand each week; the rest moves a week later."""
    x = x.copy()
    n = x.shape[1]
    stock = plant.initial_inventory.astype(float).copy()
    for t in range(n):
        for r in plant.recipes:
            lead = int(plant.lead_time[r])
            if t - lead >= 0:
                stock[r] += x[r, t - lead]
        need = np.zeros(plant.n_items)
        for parent, child, qty in zip(
            plant.bom_parent, plant.bom_child, plant.bom_qty, strict=True
        ):
            need[child] += qty * x[parent, t]
        for parent, child in zip(plant.bom_parent, plant.bom_child, strict=True):
            if need[child] > stock[child] + TOL:
                share = max(stock[child], 0.0) / need[child]
                moved = x[parent, t] * (1 - share)
                x[parent, t] -= moved
                if t + 1 < n:
                    x[parent, t + 1] += moved
        for parent, child, qty in zip(
            plant.bom_parent, plant.bom_child, plant.bom_qty, strict=True
        ):
            stock[child] -= qty * x[parent, t]
    return x


def mrp_plan(plant: Plant, external: np.ndarray) -> np.ndarray:
    """MRP + CRP production plan (items x weeks)."""
    x = np.zeros_like(external, dtype=float)
    lines = sorted({int(plant.resource[i]) for i in plant.skus})
    tanks = sorted({int(plant.resource[i]) for i in plant.recipes})
    for k in lines:
        view = resource_view(plant, k, external, plant.initial_inventory)
        on = np.flatnonzero(plant.resource == k)
        x[on] = repair_capacity(view, poq_plan(view))
    req = recipe_requirements(plant, x)
    for k in tanks:
        # The requirement is already net of bulk on hand, so the view starts empty.
        view = resource_view(plant, k, req, np.zeros(plant.n_items))
        on = np.flatnonzero(plant.resource == k)
        x[on] = repair_capacity(view, poq_plan(view))
    return material_check(plant, x)
