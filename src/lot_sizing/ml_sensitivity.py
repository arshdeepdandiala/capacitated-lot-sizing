"""M5 sensitivity: does the MIP's edge over MRP survive other plants and other forecasts?

Each scenario changes one thing against the M4 base case and re-runs the 51-week rolling run
for both policies with 1 frozen week (MRP's best setting in M4):

- **perfect forecast:** each plan sees the actual sales of its 12 weeks (the engine forecast
  only past the end of the hold-out year), and no safety stock is held.
- **no safety stock:** the engine forecast, but z = 0.
- **load 85%:** demand x 85/70, so the tanks and lines run at 85% instead of 70%.
- **setup cost x 2:** every changeover costs twice as much (longer lots pay off).
- **no bulk lead time:** bulk made in a week can be packed the same week.

``python -m lot_sizing.ml_sensitivity`` (5 MIP runs in parallel, about 30 minutes on 4 cores,
longer if tight weeks need the fallbacks) writes ``results/v2_sensitivity.csv`` and
``docs/figures/v2_sensitivity.png``; the base row is read from ``results/v2_rolling.csv``.
"""

from __future__ import annotations

import argparse
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

from lot_sizing import bom
from lot_sizing import ml_rolling as roll
from lot_sizing import multilevel as ml

FROZEN = 1
BASE_LOAD = bom.UTILISATION

Inputs = tuple[bom.Plant, np.ndarray, np.ndarray, np.ndarray, float]  # plant, mean, std, actual, z


def scale_volume(plant: bom.Plant, factor: float) -> bom.Plant:
    """Same plant, ``factor`` times the demand (and starting stock)."""
    return replace(
        plant,
        volume_scale=plant.volume_scale * factor,
        initial_inventory=plant.initial_inventory * factor,
        mean_demand=plant.mean_demand * factor,
    )


def perfect_forecast(mean: np.ndarray, actual: np.ndarray) -> np.ndarray:
    """Forecast = actual sales where the hold-out year has them, the engine's forecast after."""
    out = mean.copy()
    weeks = actual.shape[1]
    for k in range(out.shape[0]):
        h = min(out.shape[2], weeks - k)
        out[k, :, :h] = actual[:, k : k + h]
    return out


def _base() -> Inputs:
    plant = bom.load_plant()
    mean, std, actual = roll._inputs(plant)
    return plant, mean, std, actual, roll.SAFETY_Z


def _perfect() -> Inputs:
    plant, mean, std, actual, _ = _base()
    return plant, perfect_forecast(mean, actual), np.zeros_like(std), actual, 0.0


def _no_safety_stock() -> Inputs:
    plant, mean, std, actual, _ = _base()
    return plant, mean, std, actual, 0.0


def _load_85() -> Inputs:
    plant = scale_volume(bom.load_plant(), 0.85 / BASE_LOAD)
    mean, std, actual = roll._inputs(plant)
    return plant, mean, std, actual, roll.SAFETY_Z


def _setup_x2() -> Inputs:
    plant, mean, std, actual, z = _base()
    return replace(plant, setup_cost=2 * plant.setup_cost), mean, std, actual, z


def _no_lead_time() -> Inputs:
    plant, mean, std, actual, z = _base()
    return replace(plant, lead_time=np.zeros_like(plant.lead_time)), mean, std, actual, z


SCENARIOS: dict[str, Callable[[], Inputs]] = {
    "perfect forecast": _perfect,
    "no safety stock": _no_safety_stock,
    "load 85%": _load_85,
    "setup cost x 2": _setup_x2,
    "no bulk lead time": _no_lead_time,
}


def run_scenario(scenario: str, budget: float = 25.0, weeks: int | None = None) -> list[dict]:
    """Both policies on one scenario; returns one summary row per policy."""
    ml.HIGHS_OPTIONS["threads"] = 1
    plant, mean, std, actual, z = SCENARIOS[scenario]()
    rows = []
    for policy in roll.POLICIES:
        planner = roll.mrp_planner if policy == "MRP + CRP" else roll.MipPlanner(budget)
        run = roll.simulate(
            plant, planner, mean, std, actual, frozen=FROZEN, weeks=weeks, safety_z=z
        )
        rows.append({"scenario": scenario, "policy": policy, **run.summary()})
        print(rows[-1], flush=True)
    return rows


def base_rows(path: Path = Path("results/v2_rolling.csv")) -> list[dict]:
    m4 = pd.read_csv(path)
    base = m4[m4["frozen_weeks"] == FROZEN].drop(columns="frozen_weeks")
    return [{"scenario": "base (M4)", **r} for r in base.to_dict("records")]


FIGURE = Path("docs/figures/v2_sensitivity.png")


def figure(table: pd.DataFrame, path: Path = FIGURE) -> None:
    from lot_sizing.plots import plot_scenarios

    path.parent.mkdir(parents=True, exist_ok=True)
    plot_scenarios(table, path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--budget", type=float, default=25.0)
    parser.add_argument("--weeks", type=int, default=None)
    parser.add_argument("--scenarios", nargs="*", default=list(SCENARIOS))
    parser.add_argument("--workers", type=int, default=5)
    args = parser.parse_args()
    rows = base_rows()
    with ProcessPoolExecutor(max_workers=args.workers) as pool:
        futures = {s: pool.submit(run_scenario, s, args.budget, args.weeks) for s in args.scenarios}
        for scenario, fut in futures.items():
            try:
                rows += fut.result()
            except Exception as err:  # keep the other scenarios
                print(f"{scenario} failed: {err!r}", flush=True)
    table = pd.DataFrame(rows)
    wide = table.pivot(index="scenario", columns="policy", values="total")
    saving = 1 - wide["MIP (R&F + F&O)"] / wide["MRP + CRP"]
    table["mip_saving"] = table["scenario"].map(saving.round(4))
    Path("results").mkdir(exist_ok=True)
    table.to_csv("results/v2_sensitivity.csv", index=False)
    figure(table)
    cols = ["scenario", "policy", "total", "fill_rate", "near_nervousness", "mip_saving"]
    print(table[cols].to_string(index=False))


if __name__ == "__main__":
    main()
