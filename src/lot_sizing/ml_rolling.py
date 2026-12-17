"""Rolling-horizon run of the multi-level plant on engine forecasts, executed on actual sales.

Every week k of the 51 hold-out weeks:

1. **Plan** 12 weeks on the engine's forecast made at origin k (weekly mean, flat). Late orders
   are due at once (week 0); a SKU below its safety stock gets the refill as demand in week 1.
2. **Freeze** the first F weeks of last week's plan. They are fixed, so the planner only chooses
   weeks F..11, starting from the state those frozen weeks lead to (``project``).
3. **Execute** week 0 of the plan against **actual** sales (``execute``): production is cut to
   the hours and bulk that exist, shipments serve old late orders first, and the rest of the
   demand becomes late. Costs are booked on what happened, not on what was planned.

Two planners see the same inputs: the ERP baseline (MRP + CRP, ``mrp.mrp_plan``) and the MIP
(relax-and-fix + fix-and-optimize on the facility-location model, ``heuristics``). The MIP plans
without backlog (the facility-location form needs it), so demand that cannot be met on time
whatever the plan does (not enough bulk on hand, or hours, in the first free week) is moved a
week later first (``on_time_feasible``). If the model is still infeasible, the week falls back to
the natural model with backlog allowed, and the fallback is counted.

``python -m lot_sizing.ml_rolling`` runs the frozen-window sweep (4 MIP runs in parallel, about
25 minutes on 4 cores) and writes ``results/v2_rolling.csv``, ``results/v2_rolling_weeks.csv``
and ``docs/figures/v2_rolling_frontier.png``.
"""

from __future__ import annotations

import argparse
import time
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from lot_sizing import bom, mrp
from lot_sizing import heuristics as heur
from lot_sizing import multilevel as ml
from lot_sizing.demand import HORIZON, load_forecasts, load_sales

SAFETY_Z = 1.65  # about 95% cycle service over the exposure period, as in v1
NEAR_WEEKS = 4
FROZEN = (0, 1, 2, 4)
TOL = 1e-9

Planner = Callable[[bom.Plant, np.ndarray], np.ndarray]


# ---------------------------------------------------------------- inputs per origin


def forecast_tables(plant: bom.Plant, fc: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Forecast mean and std in plant units, each (origins, items, horizon); recipes are 0."""
    origins = int(fc["origin_week"].max()) + 1
    horizon = int(fc["h"].max())
    pos = {plant.items[i]: n for n, i in enumerate(plant.skus)}
    mean = np.zeros((origins, plant.n_items, horizon))
    std = np.zeros_like(mean)
    rows = plant.skus[fc["item"].map(pos).to_numpy()]
    o, h = fc["origin_week"].to_numpy(), fc["h"].to_numpy() - 1
    mean[o, rows, h] = plant.volume_scale * fc["mean"].to_numpy()
    std[o, rows, h] = plant.volume_scale * fc["std"].to_numpy()
    return mean, std


def safety_stock(std: np.ndarray, frozen: int, z: float = SAFETY_Z, lead: int = 1) -> np.ndarray:
    """Buffer per item against forecast error over the weeks a plan cannot react to.

    A demand surprise in week k can only be refilled by bulk made in the first free week and
    packed ``lead`` weeks later, so the exposure is the frozen weeks, the current week and the
    bulk lead time: F + 1 + lead weeks, errors taken as independent. ``std`` is (items, horizon).
    """
    weeks = min(frozen + 1 + lead, std.shape[1])
    return z * np.sqrt((std[:, :weeks] ** 2).sum(axis=1))


def planning_demand(
    plant: bom.Plant, mean: np.ndarray, backlog: np.ndarray, stock: np.ndarray, buffer: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """External demand and starting stock the planner sees.

    Safety stock is held back: the planner may use SKU stock above it, and a shortfall below it
    is a refill due in week 1 (it needs bulk, which takes a week). Late orders are due in week 0.
    """
    external = mean.copy()
    external[:, 0] += backlog
    free = stock - buffer
    external[:, 1] += np.maximum(-free, 0.0) * plant.is_sku
    initial = np.where(plant.is_sku, np.maximum(free, 0.0), stock)
    return external, initial


# ---------------------------------------------------------------- frozen window


def project(
    plant: bom.Plant, external: np.ndarray, frozen: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """State after the frozen weeks: (starting stock, external demand of the free weeks).

    Bulk made in the frozen weeks counts as on hand at week F (lead time 1). SKU demand the
    frozen packing does not cover becomes due in week F.
    """
    f = frozen.shape[1]
    if f == 0:
        return plant.initial_inventory.copy(), external
    draw = np.zeros_like(frozen)
    for parent, child, qty in zip(plant.bom_parent, plant.bom_child, plant.bom_qty, strict=True):
        draw[child] += qty * frozen[parent]
    net = plant.initial_inventory + frozen.sum(axis=1) - draw.sum(axis=1)
    net -= external[:, :f].sum(axis=1)
    rest = external[:, f:].copy()
    rest[:, 0] += np.maximum(-net, 0.0) * plant.is_sku
    return np.maximum(net, 0.0), rest


def on_time_feasible(plant: bom.Plant, external: np.ndarray) -> np.ndarray:
    """Move week-0 SKU demand that no plan can meet on time to week 1.

    In week 0 packing can only use bulk already on hand, and a line has at most its regular
    plus overtime hours. Demand beyond either (net of SKU stock) is cut in proportion across
    the SKUs concerned and becomes due in week 1. Tank hours are not checked here.
    """
    ext = external.copy()
    if ext.shape[1] < 2:
        return ext
    need = np.maximum(ext[:, 0] - plant.initial_inventory, 0.0) * plant.is_sku
    pack = need.copy()
    for r in plant.recipes:
        if plant.lead_time[r] == 0:
            continue  # bulk can still be made this week
        children = plant.bom_parent[plant.bom_child == r]
        qty = plant.bom_qty[plant.bom_child == r]
        bulk = float((qty * pack[children]).sum())
        if bulk > plant.initial_inventory[r] + TOL:
            pack[children] *= plant.initial_inventory[r] / bulk
    for k in range(len(plant.resources)):
        on = np.flatnonzero((plant.resource == k) & plant.is_sku)
        hours = float(
            (plant.process_time[on] * pack[on] + plant.setup_time[on] * (pack[on] > 0)).sum()
        )
        room = float(plant.capacity[k] + plant.max_overtime[k])
        if hours > room + TOL:
            setups = float((plant.setup_time[on] * (pack[on] > 0)).sum())
            pack[on] *= max(room - setups, 0.0) / max(hours - setups, TOL)
    moved = need - pack
    ext[:, 0] -= moved
    ext[:, 1] += moved
    return ext


# ---------------------------------------------------------------- planners


def mrp_planner(plant: bom.Plant, external: np.ndarray) -> np.ndarray:
    return mrp.mrp_plan(plant, external)


@dataclass
class MipPlanner:
    """Relax-and-fix + fix-and-optimize on the facility-location model. When no on-time plan
    exists, the natural model with backlog; if that finds no plan in the budget either (a very
    tight week), the MRP plan. Both fallbacks are counted."""

    budget: float = 25.0
    fallbacks: int = 0
    mrp_fallbacks: int = 0

    def __call__(self, plant: bom.Plant, external: np.ndarray) -> np.ndarray:
        ext = on_time_feasible(plant, external)
        try:
            return heur.relax_fix_optimize(plant, ext, budget=self.budget).plan.production
        except RuntimeError:
            self.fallbacks += 1
        model = ml.build_model(plant, external, "natural", backlog=True)
        try:
            return ml.solve(model, plant, external, time_limit=self.budget).plan.production
        except RuntimeError:
            self.mrp_fallbacks += 1
            return mrp_planner(plant, external)


# ---------------------------------------------------------------- execution


@dataclass
class Week:
    setup: float
    holding: float
    late: float
    overtime: float
    shipped_on_time: float
    demand: float
    cut_hours: float  # planned hours that did not fit (MRP plans can exceed overtime)
    cut_bulk: float  # planned packing (kg of bulk) that had no bulk


def execute(
    plant: bom.Plant, stock: np.ndarray, backlog: np.ndarray, plan: np.ndarray, demand: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray, Week]:
    """Run one week: returns (executed production, stock next week, backlog, costs).

    Recipes have a lead time of 0 or 1 week: with 1, bulk made this week is on hand next week.
    """
    x = np.where(plan > TOL, plan, 0.0)
    cut_hours = 0.0
    hours = np.zeros(len(plant.resources))
    for k in range(len(plant.resources)):
        on = plant.resource == k
        load = float((plant.process_time[on] * x[on] + plant.setup_time[on] * (x[on] > 0)).sum())
        room = float(plant.capacity[k] + plant.max_overtime[k])
        if load > room + TOL:
            setups = float((plant.setup_time[on] * (x[on] > 0)).sum())
            x[on] *= max(room - setups, 0.0) / max(load - setups, TOL)
            cut_hours += load - room
            load = room
        hours[k] = load
    sku = plant.is_sku
    made_now = np.where(~sku & (plant.lead_time == 0), x, 0.0)  # bulk usable the same week
    bulk = stock + made_now
    cut_bulk = 0.0
    for r in plant.recipes:
        edge = plant.bom_child == r
        children, qty = plant.bom_parent[edge], plant.bom_qty[edge]
        need = float((qty * x[children]).sum())
        if need > bulk[r] + TOL:
            x[children] *= bulk[r] / need
            cut_bulk += need - bulk[r]
    draw = np.zeros(plant.n_items)
    for parent, child, qty in zip(plant.bom_parent, plant.bom_child, plant.bom_qty, strict=True):
        draw[child] += qty * x[parent]
    available = np.where(sku, stock + x, bulk - draw)
    to_backlog = np.minimum(np.where(sku, available, 0.0), backlog)
    available -= to_backlog
    ship = np.minimum(np.where(sku, available, 0.0), demand)
    end = available - ship
    new_backlog = backlog - to_backlog + demand - ship
    y = x > TOL
    overtime = np.maximum(hours - plant.capacity, 0.0)
    week = Week(
        setup=float(plant.setup_cost @ y),
        holding=float(plant.holding_cost @ np.maximum(end, 0.0)),
        late=float(plant.backlog_cost @ new_backlog),
        overtime=float(plant.overtime_cost @ overtime),
        shipped_on_time=float(ship.sum()),
        demand=float(demand.sum()),
        cut_hours=cut_hours,
        cut_bulk=cut_bulk,
    )
    nxt = np.where(sku, end, end + x - made_now)  # 1-week bulk made this week arrives next week
    return x, np.maximum(nxt, 0.0), new_backlog, week


# ---------------------------------------------------------------- the run


@dataclass
class RollingRun:
    weeks: pd.DataFrame  # one row per executed week
    nervousness: float  # share of setup decisions changed between consecutive plans
    near_nervousness: float  # the same, for the next NEAR_WEEKS weeks
    fallbacks: int  # weeks with no on-time plan (natural model with backlog used)
    mrp_fallbacks: int  # of those, weeks where that found no plan either (MRP plan used)
    seconds: float

    def summary(self) -> dict:
        w = self.weeks
        return {
            "total": round(float(w[["setup", "holding", "late", "overtime"]].sum().sum()), 1),
            "setup": round(float(w["setup"].sum()), 1),
            "holding": round(float(w["holding"].sum()), 1),
            "overtime": round(float(w["overtime"].sum()), 1),
            "late": round(float(w["late"].sum()), 1),
            "fill_rate": round(float(w["shipped_on_time"].sum() / w["demand"].sum()), 4),
            "nervousness": round(self.nervousness, 4),
            "near_nervousness": round(self.near_nervousness, 4),
            "cut_hours": round(float(w["cut_hours"].sum()), 1),
            "cut_bulk": round(float(w["cut_bulk"].sum()), 1),
            "fallbacks": self.fallbacks,
            "mrp_fallbacks": self.mrp_fallbacks,
            "seconds": round(self.seconds, 1),
        }


def simulate(
    plant: bom.Plant,
    planner: Planner,
    mean: np.ndarray,
    std: np.ndarray,
    actual: np.ndarray,
    frozen: int = 0,
    weeks: int | None = None,
    safety_z: float = SAFETY_Z,
    log: Callable[[str], None] | None = None,
) -> RollingRun:
    """Re-plan each week on ``mean`` (origins, items, horizon) and execute on ``actual``
    (items, weeks). The plant starts with its own starting stock plus its safety stock."""
    leads = plant.lead_time[plant.recipes]
    if np.any(leads > 1) or np.any(plant.lead_time[plant.skus] != 0):
        raise ValueError("execute() handles bulk lead times of 0 or 1 week and none for packing")
    lead = int(leads.max())
    weeks = weeks or actual.shape[1]
    horizon = mean.shape[2]
    t0 = time.perf_counter()
    stock = plant.initial_inventory + safety_stock(std[0], frozen, safety_z, lead)
    backlog = np.zeros(plant.n_items)
    previous: np.ndarray | None = None
    rows = []
    changes = decisions = near_changes = near_decisions = 0
    for k in range(weeks):
        buffer = safety_stock(std[k], frozen, safety_z, lead)
        external, initial = planning_demand(plant, mean[k], backlog, stock, buffer)
        here = plant.with_initial(initial)
        fixed = (
            previous[:, 1 : 1 + frozen]
            if previous is not None and frozen
            else np.zeros((plant.n_items, 0))
        )
        start, rest = project(here, external, fixed)
        free = planner(plant.with_initial(start), rest)
        plan = np.concatenate([fixed, free], axis=1)
        if previous is not None:
            changed = (previous[:, 1:] > TOL) != (plan[:, : horizon - 1] > TOL)
            changes += int(changed.sum())
            decisions += changed.size
            near_changes += int(changed[:, :NEAR_WEEKS].sum())
            near_decisions += changed[:, :NEAR_WEEKS].size
        x, stock, backlog, week = execute(plant, stock, backlog, plan[:, 0], actual[:, k])
        plan[:, 0] = x  # what was actually made is what the next frozen window holds
        previous = plan
        rows.append({"week": k, **week.__dict__, "backlog_units": float(backlog.sum())})
        if log:
            log(f"week {k}: {rows[-1]}")
    return RollingRun(
        weeks=pd.DataFrame(rows),
        nervousness=changes / max(decisions, 1),
        near_nervousness=near_changes / max(near_decisions, 1),
        fallbacks=getattr(planner, "fallbacks", 0),
        mrp_fallbacks=getattr(planner, "mrp_fallbacks", 0),
        seconds=time.perf_counter() - t0,
    )


def _inputs(plant: bom.Plant) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    mean, std = forecast_tables(plant, load_forecasts())
    actual = bom.external_demand(plant, load_sales())
    return mean[:, :, :HORIZON], std[:, :, :HORIZON], actual


def run_one(policy: str, frozen: int, budget: float = 25.0, weeks: int | None = None) -> tuple:
    ml.HIGHS_OPTIONS["threads"] = 1  # runs go in parallel processes, one core each
    plant = bom.load_plant()
    mean, std, actual = _inputs(plant)
    planner: Planner = mrp_planner if policy == "MRP + CRP" else MipPlanner(budget)
    tag = f"[{policy} F={frozen}]"
    run = simulate(
        plant,
        planner,
        mean,
        std,
        actual,
        frozen=frozen,
        weeks=weeks,
        log=lambda s: print(tag, s[:120], flush=True),
    )
    return policy, frozen, run


POLICIES = ("MRP + CRP", "MIP (R&F + F&O)")
FIGURE = Path("docs/figures/v2_rolling_frontier.png")


def figure(table: pd.DataFrame, path: Path = FIGURE) -> None:
    from lot_sizing.plots import plot_frontier

    path.parent.mkdir(parents=True, exist_ok=True)
    plot_frontier(
        table.rename(columns={"total": "total_cost"}),
        path,
        title="51 weeks on real sales: the MIP plan against MRP, by frozen weeks F",
        ylabel="Cost over 51 weeks ($K)",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--budget", type=float, default=25.0, help="MIP seconds per week")
    parser.add_argument("--weeks", type=int, default=None)
    parser.add_argument("--frozen", type=int, nargs="*", default=list(FROZEN))
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    jobs = [(p, f) for p in POLICIES for f in args.frozen]
    out, week_rows = [], []
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(run_one, p, f, args.budget, args.weeks): (p, f) for p, f in jobs}
        for fut, (policy, frozen) in futures.items():
            try:
                _, _, run = fut.result()
            except Exception as err:  # keep the other runs if one fails
                print(f"{policy} F={frozen} failed: {err!r}", flush=True)
                continue
            out.append({"policy": policy, "frozen_weeks": frozen, **run.summary()})
            week_rows.append(run.weeks.assign(policy=policy, frozen_weeks=frozen))
            print(out[-1], flush=True)
    Path("results").mkdir(exist_ok=True)
    table = pd.DataFrame(out)
    table.to_csv("results/v2_rolling.csv", index=False)
    weeks = pd.concat(week_rows, ignore_index=True)
    weeks.round(2).to_csv("results/v2_rolling_weeks.csv", index=False)
    figure(table)
    print(table.to_string(index=False))


if __name__ == "__main__":
    main()
