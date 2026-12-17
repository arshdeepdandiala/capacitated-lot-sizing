"""M2 study: how well each MLCLSP formulation solves the v2 plant.

Static 12-week plans on actual hold-out sales (perfect information), from 5 start weeks, all
due on time (no backlog; overtime allowed). For each formulation: LP bound, best plan and
bound after a time limit, gap, and time. ``python -m lot_sizing.ml_study`` (about 15 minutes)
writes ``results/v2_formulations.csv``.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

from lot_sizing import bom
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--time-limit", type=float, default=60.0)
    args = parser.parse_args()
    table = formulation_table(time_limit=args.time_limit)
    Path("results").mkdir(exist_ok=True)
    table.to_csv("results/v2_formulations.csv", index=False)
    summary = table.groupby("formulation")[
        ["lp_share_of_best", "gap", "gap_to_best_bound", "best_plan", "seconds"]
    ].mean()
    print(summary.round(3).to_string())


if __name__ == "__main__":
    main()
