"""Comparisons against the planner baseline, sensitivity runs and figures.

``python -m lot_sizing.analysis`` writes results/*.csv and docs/figures/*.png (about 20 min).
Add ``--reuse-formulations`` to skip re-solving the static benchmark.
"""

from __future__ import annotations

import sys
from dataclasses import replace
from pathlib import Path

import pandas as pd

from lot_sizing.baseline import planner_plan
from lot_sizing.data import Instance, generate_instance
from lot_sizing.model import build_model
from lot_sizing.rolling import (
    HORIZON,
    SAFETY_Z,
    RollingResult,
    milp_planner,
    rule_planner,
    simulate,
)
from lot_sizing.solve import evaluate, lp_bound, solve

RESULTS = Path("results")
FIGURES = Path("docs/figures")
WEEKS = 52
FROZEN = [0, 1, 2, 4]
BASE_FROZEN = 2
SEEDS = [7, 8, 9, 10, 11]


def _row(policy: str, r: RollingResult, **extra) -> dict:
    p = r.plan
    return {
        **extra,
        "policy": policy,
        "total_cost": p.total_cost,
        "setup_cost": p.setup_cost,
        "holding_cost": p.holding_cost,
        "overtime_cost": p.overtime_cost,
        "backlog_cost": p.backlog_cost,
        "setups": int(p.setups.sum()),
        "overtime_hours": float(p.overtime.sum()),
        "fill_rate": r.fill_rate,
        "nervousness": r.nervousness,
        "near_nervousness": r.near_nervousness,
        "seconds": r.seconds,
    }


def formulation_table(seeds=SEEDS, loads=(0.70, 0.80), time_limit: float = 60.0) -> pd.DataFrame:
    """Static 12-week plans: planner vs MILP, and big-M vs facility location."""
    rows = []
    for load in loads:
        for seed in seeds:
            inst = generate_instance(seed=seed, utilisation=load)
            planner = evaluate(inst, planner_plan(inst)).total_cost
            row = {"load": load, "seed": seed, "planner_cost": planner}
            for form in ("bigm", "fl"):
                model = build_model(inst, form)
                res = solve(model, inst, time_limit=time_limit, mip_gap=1e-3)
                row |= {
                    f"{form}_cost": res.objective,
                    f"{form}_gap": res.gap,
                    f"{form}_seconds": res.seconds,
                    f"{form}_lp_share": lp_bound(model) / res.objective,
                }
            row["saving"] = 1 - min(row["bigm_cost"], row["fl_cost"]) / planner
            rows.append(row)
    return pd.DataFrame(rows)


def rolling_pair(
    actual: Instance, frozen: int, cv: float = 0.25, safety_z: float = SAFETY_Z, **extra
) -> list[dict]:
    rule = simulate(actual, rule_planner, frozen, weeks=WEEKS, cv=cv, safety_z=safety_z)
    milp = simulate(actual, milp_planner(), frozen, weeks=WEEKS, cv=cv, safety_z=safety_z)
    extra = {"frozen_weeks": frozen, **extra}
    return [_row("Planner (POQ + repair)", rule, **extra), _row("MILP", milp, **extra)]


def frozen_window_table(actual: Instance) -> pd.DataFrame:
    rows = []
    for frozen in FROZEN:
        rows += rolling_pair(actual, frozen)
    return pd.DataFrame(rows)


def sensitivity_table(actual: Instance) -> pd.DataFrame:
    rows = rolling_pair(actual, BASE_FROZEN, safety_z=0.0, scenario="No safety stock")
    scenarios: list[tuple[str, Instance, float]] = [
        ("Base case", actual, 0.25),
        ("Load 60%", _with_load(0.60), 0.25),
        ("Load 75%", _with_load(0.75), 0.25),
        ("Setup cost x0.5", replace(actual, setup_cost=actual.setup_cost * 0.5), 0.25),
        ("Setup cost x2", replace(actual, setup_cost=actual.setup_cost * 2), 0.25),
        ("Backlog penalty x3", replace(actual, backlog_cost=actual.backlog_cost * 3), 0.25),
        ("Forecast error 10%", actual, 0.10),
        ("Forecast error 40%", actual, 0.40),
    ]
    for name, inst, cv in scenarios:
        rows += rolling_pair(inst, BASE_FROZEN, cv=cv, scenario=name)
    df = pd.DataFrame(rows)
    return df


def _with_load(load: float) -> Instance:
    return generate_instance(n_weeks=WEEKS + HORIZON - 1, utilisation=load)


def savings(df: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    """One row per key: planner vs MILP cost, saving, fill rates, nervousness."""
    wide = df.pivot_table(
        index=keys, columns="policy", values=["total_cost", "fill_rate", "nervousness"]
    )
    out = pd.DataFrame(
        {
            "planner_cost": wide["total_cost"]["Planner (POQ + repair)"],
            "milp_cost": wide["total_cost"]["MILP"],
            "planner_fill": wide["fill_rate"]["Planner (POQ + repair)"],
            "milp_fill": wide["fill_rate"]["MILP"],
            "planner_nervousness": wide["nervousness"]["Planner (POQ + repair)"],
            "milp_nervousness": wide["nervousness"]["MILP"],
        }
    )
    out["saving"] = 1 - out["milp_cost"] / out["planner_cost"]
    return out.reset_index()


def main() -> None:
    from lot_sizing.plots import plot_breakdown, plot_frontier

    RESULTS.mkdir(exist_ok=True)
    FIGURES.mkdir(parents=True, exist_ok=True)
    actual = generate_instance(n_weeks=WEEKS + HORIZON - 1)

    forms_path = RESULTS / "formulations.csv"
    if "--reuse-formulations" in sys.argv and forms_path.exists():
        forms = pd.read_csv(forms_path)
    else:
        forms = formulation_table()
        forms.to_csv(forms_path, index=False)
    print(forms.groupby("load")[["saving", "bigm_lp_share", "fl_lp_share"]].mean().round(3))

    frozen = frozen_window_table(actual)
    frozen.to_csv(RESULTS / "frozen_window.csv", index=False)
    print(savings(frozen, ["frozen_weeks"]).round(3).to_string(index=False))

    sens = sensitivity_table(actual)
    sens.to_csv(RESULTS / "sensitivity.csv", index=False)
    print(savings(sens, ["scenario"]).round(3).to_string(index=False))

    plot_frontier(frozen, FIGURES / "cost_vs_nervousness.png")
    plot_breakdown(frozen[frozen["frozen_weeks"] == BASE_FROZEN], FIGURES / "cost_breakdown.png")


if __name__ == "__main__":
    main()
