"""M2/M3 studies on static plans: formulations, then the MRP baseline and MIP heuristics.

Static 12-week plans on actual hold-out sales (perfect information), from 5 start weeks, all
due on time (no backlog; overtime allowed). For each formulation: LP bound, best plan and
bound after a time limit, gap, and time. ``python -m lot_sizing.ml_study formulations`` (about
15 minutes) writes ``results/v2_formulations.csv``; ``python -m lot_sizing.ml_study heuristics``
(about 8 minutes) writes ``results/v2_heuristics.csv``.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from lot_sizing import bom, mrp
from lot_sizing import heuristics as heur
from lot_sizing import multilevel as ml
from lot_sizing.demand import HORIZON, load_sales

STARTS = (0, 10, 20, 30, 39)


def formulation_table(
    starts=STARTS, time_limit: float = 60.0, forms=ml.FORMULATIONS, plant: bom.Plant | None = None
) -> pd.DataFrame:
    plant = plant or bom.load_plant()
    sales = bom.external_demand(plant, load_sales())
    rows = []
    for start in starts:
        ext = sales[:, start : start + HORIZON]
        for form in forms:
            model = ml.build_model(plant, ext, form, backlog=False)
            lp = ml.lp_bound(model)
            res = ml.solve(model, plant, ext, time_limit=time_limit)
            rows.append(
                {
                    "start_week": start,
                    "formulation": form,
                    "variables": model.nvariables(),
                    "constraints": model.nconstraints(),
                    "lp_bound": round(lp, 1),
                    "best_plan": round(res.plan.total_cost, 1),
                    "mip_bound": round(res.bound, 1),
                    "gap": round(res.gap, 4),
                    "seconds": round(res.seconds, 1),
                    "feasible": res.plan.feasible,
                }
            )
            print(rows[-1], flush=True)
    out = pd.DataFrame(rows)
    best = out.groupby("start_week")["best_plan"].transform("min")
    top = out.groupby("start_week")["mip_bound"].transform("max")
    out["lp_share_of_best"] = (out["lp_bound"] / best).round(4)
    out["gap_to_best_bound"] = ((out["best_plan"] - top) / out["best_plan"]).round(4)
    return out


def plan_row(start: int, policy: str, plan: ml.MLPlan, seconds: float) -> dict:
    return {
        "start_week": start,
        "policy": policy,
        "total": round(plan.total_cost, 1),
        "setup": round(plan.setup_cost, 1),
        "holding": round(plan.holding_cost, 1),
        "overtime": round(plan.overtime_cost, 1),
        "late": round(plan.backlog_cost, 1),
        "hours_over_capacity": round(plan.excess_hours, 1),
        "feasible": plan.feasible,
        "seconds": round(seconds, 1),
    }


START_STOCK_WEEKS = 2.0


def steady_start(plant: bom.Plant, weeks: float = START_STOCK_WEEKS) -> bom.Plant:
    """Start with ``weeks`` of average requirement at every level.

    With 3-5 week lot cycles, a plant carries about half a cycle of stock on average. The
    1-week start of the instance file is below that: MRP's first lots then need bulk that
    cannot be made in time, and its plan collapses into overtime and late orders. A static
    comparison starts both policies from the same, ordinary state instead.
    """
    return plant.with_initial(weeks * plant.dependent(plant.mean_demand[:, None]).ravel())


def heuristic_table(
    starts=STARTS, budget: float = 60.0, plant: bom.Plant | None = None
) -> pd.DataFrame:
    """MRP + CRP, relax-and-fix, relax-and-fix + fix-and-optimize and the full MIP (same time
    budget) on the static windows, all from the same steady start."""
    plant = steady_start(plant or bom.load_plant())
    sales = bom.external_demand(plant, load_sales())
    rows = []
    for start in starts:
        ext = sales[:, start : start + HORIZON]
        rows.append(
            plan_row(start, "MRP + CRP", ml.evaluate(plant, ext, mrp.mrp_plan(plant, ext)), 0)
        )
        rf = heur.relax_and_fix(plant, ext, sub_limit=budget / 8)
        rows.append(plan_row(start, "Relax-and-fix", rf.plan, rf.seconds))
        rfo = heur.relax_fix_optimize(plant, ext, budget=budget)
        rows.append(plan_row(start, "Relax-and-fix + fix-and-optimize", rfo.plan, rfo.seconds))
        model = ml.build_model(plant, ext, "fl", backlog=False)
        full = ml.solve(model, plant, ext, time_limit=budget)
        rows.append(plan_row(start, "Full MIP (facility location)", full.plan, full.seconds))
        rows[-1]["mip_bound"] = round(full.bound, 1)
        print(rows[-4:], flush=True)
    return pd.DataFrame(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("study", choices=["formulations", "heuristics"])
    parser.add_argument("--time-limit", type=float, default=60.0)
    args = parser.parse_args()
    Path("results").mkdir(exist_ok=True)
    if args.study == "formulations":
        table = formulation_table(time_limit=args.time_limit)
        table.to_csv("results/v2_formulations.csv", index=False)
        cols = ["lp_share_of_best", "gap", "gap_to_best_bound", "best_plan", "seconds"]
        print(table.groupby("formulation")[cols].mean().round(3).to_string())
    else:
        table = heuristic_table(budget=args.time_limit)
        table.to_csv("results/v2_heuristics.csv", index=False)
        print(table.groupby("policy").mean(numeric_only=True).round(1).to_string())


if __name__ == "__main__":
    main()
