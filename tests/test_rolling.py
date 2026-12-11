import numpy as np
import pandas as pd
import pytest

from lot_sizing.analysis import savings
from lot_sizing.data import generate_instance
from lot_sizing.rolling import fill_rate, forecast, milp_planner, rule_planner, simulate


def test_forecast_current_week_is_exact_and_seeded() -> None:
    actual = generate_instance(seed=1, n_weeks=20).demand
    a = forecast(actual, 3, 8, seed=5)
    b = forecast(actual, 3, 8, seed=5)
    np.testing.assert_array_equal(a, b)
    np.testing.assert_array_equal(a[:, 0], actual[:, 3])
    assert (a >= 0).all()


def test_fill_rate_by_hand(make_tiny) -> None:
    # 10 due each week; make 5, then 20: week 1 ships 5, week 2 clears 5 late then ships 10
    inst = make_tiny([10, 10])
    assert fill_rate(inst, np.array([[5.0, 20.0]])) == pytest.approx(15 / 20)


def test_rule_planner_keeps_frozen_lots() -> None:
    inst = generate_instance(seed=2, n_items=4, n_weeks=8)
    frozen = np.full((4, 2), 50.0)
    plan = rule_planner(inst, frozen)
    np.testing.assert_array_equal(plan[:, :2], frozen)
    covered = inst.initial_inventory + plan.sum(axis=1)
    assert (covered >= inst.demand.sum(axis=1) - 1e-6).all()


@pytest.mark.parametrize("planner", [rule_planner, milp_planner(time_limit=5)])
def test_simulation_runs_and_reports_sane_numbers(planner) -> None:
    actual = generate_instance(seed=3, n_items=3, n_weeks=9)
    r = simulate(actual, planner, frozen_weeks=1, weeks=6, horizon=4)
    assert r.plan.production.shape == (3, 6)
    assert 0 <= r.fill_rate <= 1
    assert 0 <= r.nervousness <= 1
    with pytest.raises(ValueError):
        simulate(actual, planner, frozen_weeks=1, weeks=8, horizon=4)


def test_savings_table() -> None:
    df = pd.DataFrame(
        {
            "frozen_weeks": [0, 0],
            "policy": ["Planner (POQ + repair)", "MILP"],
            "total_cost": [100.0, 80.0],
            "fill_rate": [0.99, 0.98],
            "nervousness": [0.2, 0.1],
        }
    )
    out = savings(df, ["frozen_weeks"])
    assert out["saving"].iloc[0] == pytest.approx(0.2)
