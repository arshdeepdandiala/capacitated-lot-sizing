"""Weekly demand and forecasts for the v2 SKUs, from the forecasting engine and Walmart M5.

v2 plans the 30 contract items of core repo 3 (``supplier-allocation-milp``) at the CA DC.

- **Actual demand:** weekly CA DC sales from M5, for the 51 hold-out weeks that start the day
  after each engine origin.
- **Forecast mean:** the engine's 10-day mean at each origin, scaled to 7 days and held flat
  over the 12-week horizon. The engine is exponential smoothing, so a flat level is what it
  forecasts.
- **Forecast spread by horizon:** the engine only covers 10 days. The coefficient of variation
  of week ``h`` comes from history instead: a level forecast (trailing 28-day mean x 7) made
  weekly over the two years before the hold-out, scored against the week ``h`` weeks ahead,
  with errors scaled by the item's mean week. Per item, shrunk halfway toward the median item.
  Nothing from the hold-out is used.

``python -m lot_sizing.demand`` needs the ``engine`` extra and the M5 network
(``python -m inventory_optimization.data``). It writes ``data/v2/skus.csv``,
``sales_weekly.csv`` and ``forecasts.csv``, which are committed so that the model, tests and CI
never need M5.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
import pandas as pd

OUT_DIR = Path("data/v2")
ITEMS_URL = (
    "https://raw.githubusercontent.com/arshdeepdandiala/supplier-allocation-milp/main/"
    "data/v2/items.csv"
)
WEEK = 7
HORIZON = 12  # weeks in each plan
LEVEL_DAYS = 28
HISTORY_DAYS = 728
SHRINK = 0.5
UNIT_COST_SHARE = 0.70  # unit cost = 70% of the M5 shelf price, as in every core repo


def week_sums(daily: np.ndarray, first_day: int, n_weeks: int) -> np.ndarray:
    """Sum ``daily[:, first_day:]`` into ``n_weeks`` 7-day weeks, shape (items, weeks)."""
    stop = first_day + WEEK * n_weeks
    if first_day < 0 or stop > daily.shape[1]:
        raise ValueError(f"days {first_day}..{stop - 1} outside 0..{daily.shape[1] - 1}")
    return daily[:, first_day:stop].reshape(daily.shape[0], n_weeks, WEEK).sum(axis=2)


def history_errors(daily: np.ndarray, end: int, horizon: int = HORIZON) -> np.ndarray:
    """Scaled errors of a trailing-mean level forecast, shape (items, origins, horizon).

    Error = (actual week - forecast) / the item's mean week over the history, so a week with a
    near-zero level (after an outage) cannot blow it up. Origins are weekly, from
    ``end - HISTORY_DAYS`` on, and only those whose whole horizon ends before ``end`` (the first
    hold-out day) are used.
    """
    last = end - WEEK * horizon  # the last origin whose horizon fits before the hold-out
    origins = np.arange(end - HISTORY_DAYS, last + 1, WEEK)
    scale = daily[:, end - HISTORY_DAYS : end].mean(axis=1) * WEEK
    out = np.empty((daily.shape[0], len(origins), horizon))
    for n, o in enumerate(origins):
        level = daily[:, o - LEVEL_DAYS : o].mean(axis=1) * WEEK
        out[:, n, :] = week_sums(daily, o, horizon) - level[:, None]
    return out / np.maximum(scale, 1e-9)[:, None, None]


def horizon_cv(errors: np.ndarray, shrink: float = SHRINK) -> tuple[np.ndarray, np.ndarray]:
    """Per item and horizon CV of the level forecast, shrunk toward the median item.

    Returns ``(cv, bias)``: cv shape (items, horizon); bias = mean scaled error per horizon
    (pooled), reported but not used to correct the plan.
    """
    sd = errors.std(axis=1, ddof=1)
    median = np.median(sd, axis=0, keepdims=True)
    cv = shrink * sd + (1 - shrink) * median
    bias = errors.mean(axis=(0, 1))
    return cv, bias


def coverage(mean: np.ndarray, std: np.ndarray, actual: np.ndarray, z: float = 1.2816) -> float:
    """Share of actual weeks inside mean +- z std (80% under a normal)."""
    return float((np.abs(actual - mean) <= z * std).mean())


def build(
    contract_path: str | None = None, network_path: str | None = None, items_path: str | None = None
) -> dict[str, pd.DataFrame]:
    """Build the SKU table, weekly sales, forecasts and the coverage check."""
    import inventory_optimization as iopt

    net = iopt.data.read_network(Path(network_path)) if network_path else iopt.data.read_network()
    daily = net.dc_demand()
    contract = iopt.demand.read_contract(
        contract_path or iopt.demand.CONTRACT_URL, stores=(iopt.demand.DC_STORE,)
    )
    items = pd.read_csv(items_path or ITEMS_URL)["item"].astype(str).tolist()
    index = {str(x): n for n, x in enumerate(net.items)}
    rows = np.array([index[i] for i in items])
    daily = daily[rows]

    origins = pd.to_datetime(np.sort(contract["origin"].unique()))
    first = [int(net.dates.get_loc(o)) + 1 for o in origins]  # forecasts start the next day
    end = first[0]
    cv, bias = horizon_cv(history_errors(daily, end))

    by_origin = contract.set_index(["origin", "item_id"])
    sales, fcst, checks = [], [], []
    for k, (origin, day) in enumerate(zip(origins, first, strict=True)):
        fc = by_origin.loc[origin].loc[items]
        weekly_mean = fc["mean"].to_numpy() * WEEK / fc["horizon_days"].to_numpy()
        weeks_left = min(HORIZON, (daily.shape[1] - day) // WEEK)
        actual = week_sums(daily, day, weeks_left)
        for h in range(HORIZON):
            fcst.append(
                pd.DataFrame(
                    {
                        "origin_week": k,
                        "item": items,
                        "h": h + 1,
                        "mean": weekly_mean.round(1),
                        "std": (weekly_mean * cv[:, h]).round(1),
                    }
                )
            )
        sales.append(
            pd.DataFrame(
                {
                    "week": k,
                    "start": day,
                    "date": origin.date(),
                    "item": items,
                    "sales": actual[:, 0],
                }
            )
        )
        for h in (1, 4, 12):
            if h <= weeks_left:
                std = weekly_mean * cv[:, h - 1]
                checks.append(
                    {
                        "origin_week": k,
                        "h": h,
                        "inside_80": coverage(weekly_mean, std, actual[:, h - 1]),
                        "bias": float(actual[:, h - 1].sum() / weekly_mean.sum() - 1),
                    }
                )

    hist_mean = week_sums(daily, end - 52 * WEEK, 52).mean(axis=1)
    price = net.price[rows]
    skus = pd.DataFrame(
        {
            "item": items,
            "price": price.round(2),
            "unit_cost": (UNIT_COST_SHARE * price).round(4),
            "mean_week": hist_mean.round(1),
            "cv_h1": cv[:, 0].round(3),
            "cv_h12": cv[:, -1].round(3),
        }
    )
    check = pd.DataFrame(checks).groupby("h").mean(numeric_only=True).drop(columns="origin_week")
    check["history_bias"] = [bias[h - 1] for h in check.index]
    return {
        "skus": skus,
        "sales_weekly": pd.concat(sales, ignore_index=True),
        "forecasts": pd.concat(fcst, ignore_index=True),
        "coverage": check.reset_index(),
    }


def load_sales(in_dir: Path = OUT_DIR) -> pd.DataFrame:
    """Weekly actual sales as a (week, item) table of units."""
    long = pd.read_csv(in_dir / "sales_weekly.csv")
    return long.pivot(index="week", columns="item", values="sales")


def load_forecasts(in_dir: Path = OUT_DIR) -> pd.DataFrame:
    return pd.read_csv(in_dir / "forecasts.csv")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--contract", default=None, help="engine quantiles.csv.gz (default: URL)")
    parser.add_argument("--network", default=None, help="iopt's data/processed/network.npz")
    parser.add_argument("--items", default=None, help="core 3 data/v2/items.csv (default: URL)")
    args = parser.parse_args()

    out = build(args.contract, args.network, args.items)
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name in ("skus", "sales_weekly", "forecasts"):
        out[name].to_csv(OUT_DIR / f"{name}.csv", index=False)
    Path("results").mkdir(exist_ok=True)
    out["coverage"].to_csv("results/v2_forecast_coverage.csv", index=False)
    print(out["skus"].describe().round(2).to_string())
    print(out["coverage"].round(3).to_string(index=False))


if __name__ == "__main__":
    main()
