from dataclasses import replace

import numpy as np
import pytest

from lot_sizing import bom
from lot_sizing import ml_rolling as roll
from lot_sizing.demand import load_forecasts
from tests.test_multilevel import two_level


def test_execute_bulk_arrives_next_week_and_backlog_ships_first() -> None:
    plant = two_level()
    stock = np.array([0.0, 6.0])  # 6 kg of B on hand
    backlog = np.array([4.0, 0.0])
    plan = np.array([10.0, 20.0])  # pack 10 A (only 6 kg of B exist), make 20 kg of B
    x, nxt, late, week = roll.execute(plant, stock, backlog, plan, np.array([5.0, 0.0]))
    np.testing.assert_allclose(x, [6.0, 20.0])
    assert week.cut_bulk == pytest.approx(4.0)
    # 6 packed: 4 clear the old backlog, 2 of this week's 5 ship on time, 3 are late.
    assert week.shipped_on_time == pytest.approx(2.0)
    np.testing.assert_allclose(late, [3.0, 0.0])
    np.testing.assert_allclose(nxt, [0.0, 20.0])  # the 20 kg made this week arrive next week
    assert week.late == pytest.approx(50.0 * 3)
    assert week.setup == pytest.approx(200.0)


def test_execute_cuts_production_to_hours() -> None:
    plant = two_level(capacity=8.0)
    x, *_, week = roll.execute(
        plant, np.array([0.0, 0.0]), np.zeros(2), np.array([0.0, 10.0]), np.zeros(2)
    )
    assert x[1] == pytest.approx(8.0)
    assert week.cut_hours == pytest.approx(2.0)


def test_project_frozen_weeks() -> None:
    plant = two_level(init_a=2.0, init_b=5.0)
    external = np.array([[6.0, 6.0, 6.0], [0.0, 0.0, 0.0]])
    frozen = np.array([[5.0], [7.0]])  # pack 5 A, make 7 kg of B in week 0
    start, rest = roll.project(plant, external, frozen)
    # A: 2 + 5 - 6 = 1 left; B: 5 - 5 + 7 = 7 kg (made in week 0, on hand in week 1).
    np.testing.assert_allclose(start, [1.0, 7.0])
    np.testing.assert_allclose(rest, external[:, 1:])
    short = roll.project(plant, external, np.array([[2.0], [0.0]]))[1]
    assert short[0, 0] == pytest.approx(6.0 + 2.0)  # 2 + 2 - 6 = -2 is due in week 1


def test_on_time_feasible_moves_what_bulk_cannot_cover() -> None:
    plant = two_level(init_a=1.0, init_b=4.0)
    external = np.array([[10.0, 3.0], [0.0, 0.0]])
    out = roll.on_time_feasible(plant, external)
    # 1 from stock, 4 packed from bulk; the other 5 cannot be on time.
    np.testing.assert_allclose(out[0], [5.0, 8.0])
    assert out.sum() == pytest.approx(external.sum())


def test_planning_demand_holds_back_safety_stock() -> None:
    plant = two_level()
    mean = np.array([[10.0, 10.0, 10.0], [0.0, 0.0, 0.0]])
    ext, initial = roll.planning_demand(
        plant, mean, np.array([3.0, 0.0]), np.array([4.0, 9.0]), np.array([6.0, 0.0])
    )
    np.testing.assert_allclose(ext[0], [13.0, 12.0, 10.0])  # backlog now, refill of 2 next week
    np.testing.assert_allclose(initial, [0.0, 9.0])


def test_safety_stock_exposure_is_frozen_plus_two_weeks() -> None:
    std = np.array([[3.0, 4.0, 12.0, 100.0]])
    assert roll.safety_stock(std, 0, z=1.0)[0] == pytest.approx(5.0)
    assert roll.safety_stock(std, 1, z=1.0)[0] == pytest.approx(13.0)


@pytest.mark.parametrize("frozen", [0, 1])
def test_rolling_with_perfect_forecast_is_on_time(frozen) -> None:
    plant = two_level(init_a=10.0, init_b=10.0)
    weeks, horizon = 6, 4
    actual = np.vstack([np.full(weeks + horizon, 10.0), np.zeros(weeks + horizon)])
    mean = np.stack([actual[:, k : k + horizon] for k in range(weeks)])
    std = np.zeros_like(mean)
    for planner in (roll.mrp_planner, roll.MipPlanner(budget=5.0)):
        run = roll.simulate(plant, planner, mean, std, actual, frozen=frozen, weeks=weeks)
        s = run.summary()
        assert s["fill_rate"] == pytest.approx(1.0)
        assert s["fallbacks"] == 0
        assert s["cut_bulk"] == pytest.approx(0.0)


def test_forecast_tables_match_the_file() -> None:
    plant = bom.load_plant()
    fc = load_forecasts()
    mean, std = roll.forecast_tables(plant, fc)
    assert mean.shape == (51, plant.n_items, 12)
    assert (mean[:, plant.recipes] == 0).all()
    row = fc.iloc[0]
    i = plant.items.index(row["item"])
    assert mean[0, i, int(row["h"]) - 1] == pytest.approx(plant.volume_scale * row["mean"])


def test_execute_without_lead_time_packs_bulk_made_the_same_week() -> None:
    plant = replace(two_level(), lead_time=np.array([0, 0]))
    x, nxt, late, week = roll.execute(
        plant, np.zeros(2), np.zeros(2), np.array([10.0, 12.0]), np.array([10.0, 0.0])
    )
    np.testing.assert_allclose(x, [10.0, 12.0])
    assert week.cut_bulk == pytest.approx(0.0)
    np.testing.assert_allclose(nxt, [0.0, 2.0])  # 12 kg made, 10 packed, 2 left
    assert week.shipped_on_time == pytest.approx(10.0)


def test_safety_stock_exposure_shrinks_without_lead_time() -> None:
    std = np.array([[3.0, 4.0, 12.0]])
    assert roll.safety_stock(std, 0, z=1.0, lead=0)[0] == pytest.approx(3.0)
