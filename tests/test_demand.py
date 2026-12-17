import numpy as np
import pandas as pd
import pytest

from lot_sizing import demand
from tests.paths import V2


def test_week_sums() -> None:
    daily = np.arange(28, dtype=float)[None, :]  # day d sells d units
    weeks = demand.week_sums(daily, 7, 2)
    assert weeks.tolist() == [[sum(range(7, 14)), sum(range(14, 21))]]
    with pytest.raises(ValueError):
        demand.week_sums(daily, 20, 2)


def test_constant_demand_has_no_forecast_error() -> None:
    daily = np.full((2, 900), 5.0)
    err = demand.history_errors(daily, end=900, horizon=3)
    np.testing.assert_allclose(err, 0.0)
    cv, bias = demand.horizon_cv(err)
    np.testing.assert_allclose(cv, 0.0)
    np.testing.assert_allclose(bias, 0.0)


def test_history_errors_use_only_days_before_end() -> None:
    rng = np.random.default_rng(0)
    daily = rng.poisson(10, size=(3, 1000)).astype(float)
    spoiled = daily.copy()
    spoiled[:, 900:] = 1e6  # the hold-out must not leak into the spread
    np.testing.assert_allclose(
        demand.history_errors(daily, end=900), demand.history_errors(spoiled, end=900)
    )


def test_horizon_cv_shrinks_to_median() -> None:
    # Item sds 1 and 3 (median 2): shrunk halfway -> 1.5 and 2.5.
    err = np.zeros((2, 3, 1))
    err[0, :, 0] = [-1, 0, 1]
    err[1, :, 0] = [-3, 0, 3]
    cv, _ = demand.horizon_cv(err, shrink=0.5)
    np.testing.assert_allclose(cv[:, 0], [1.5, 2.5])


def test_coverage() -> None:
    mean, std = np.array([10.0, 10.0]), np.array([1.0, 1.0])
    assert demand.coverage(mean, std, np.array([10.5, 20.0])) == 0.5


def test_committed_files_are_consistent() -> None:
    skus = pd.read_csv(V2 / "skus.csv")
    sales = demand.load_sales(V2)
    fc = demand.load_forecasts(V2)
    assert len(skus) == 30 and sorted(sales.columns) == sorted(skus["item"])
    assert sales.shape == (51, 30) and (sales.to_numpy() >= 0).all()
    assert len(fc) == 51 * 30 * 12
    assert fc["h"].between(1, demand.HORIZON).all() and (fc["std"] > 0).all()
    # Spread grows with the horizon on average.
    by_h = (fc["std"] / fc["mean"]).groupby(fc["h"]).median()
    assert by_h.iloc[-1] > by_h.iloc[0]
