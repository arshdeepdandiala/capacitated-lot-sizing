import numpy as np
import pandas as pd
import pytest

from lot_sizing import bom
from lot_sizing.demand import load_sales
from tests.paths import V2


@pytest.fixture(scope="module")
def plant() -> bom.Plant:
    return bom.load_plant(V2)


def test_structure(plant: bom.Plant) -> None:
    assert plant.n_items == 38
    assert len(plant.skus) == 30 and len(plant.recipes) == 8
    # Every SKU uses exactly one recipe; recipes are made in tanks, SKUs packed on lines.
    assert sorted(plant.bom_parent) == list(plant.skus)
    assert set(plant.bom_child) <= set(plant.recipes)
    tanks = {plant.resources.index(t) for t in bom.TANKS}
    assert set(plant.resource[plant.recipes]) <= tanks
    assert not set(plant.resource[plant.skus]) & tanks
    assert (plant.lead_time[plant.recipes] == 1).all() and (plant.lead_time[plant.skus] == 0).all()
    assert (plant.backlog_cost[plant.recipes] == 0).all()
    assert (plant.backlog_cost[plant.skus] > 0).all()
    assert (plant.mean_demand[plant.recipes] == 0).all()


def test_rates_hit_target_load_at_mean_demand(plant: bom.Plant) -> None:
    mean = np.c_[plant.mean_demand]
    np.testing.assert_allclose(plant.utilisation(mean), bom.UTILISATION, rtol=1e-6)


def test_generator_is_deterministic_and_round_trips(tmp_path) -> None:
    skus = pd.read_csv(V2 / "skus.csv")
    a, b = bom.generate_plant(skus, seed=11), bom.generate_plant(skus, seed=11)
    np.testing.assert_array_equal(a.bom_child, b.bom_child)
    np.testing.assert_array_equal(a.setup_cost, b.setup_cost)
    bom.save_plant(a, tmp_path)
    c = bom.load_plant(tmp_path)
    assert c.items == a.items and c.resources == a.resources
    np.testing.assert_allclose(c.process_time, a.process_time, rtol=1e-6)
    np.testing.assert_array_equal(c.bom_child, a.bom_child)


def test_committed_plant_matches_generator(plant: bom.Plant) -> None:
    fresh = bom.generate_plant(pd.read_csv(V2 / "skus.csv"))
    np.testing.assert_array_equal(fresh.setup_cost, plant.setup_cost)
    np.testing.assert_allclose(fresh.process_time, plant.process_time, rtol=1e-6)


def test_dependent_demand_by_hand(plant: bom.Plant) -> None:
    # One unit of the first SKU in week 2 draws rho kg of its recipe in week 2.
    ext = np.zeros((plant.n_items, 3))
    sku = int(plant.skus[0])
    ext[sku, 1] = 1.0
    req = plant.dependent(ext)
    edge = int(np.flatnonzero(plant.bom_parent == sku)[0])
    recipe, rho = int(plant.bom_child[edge]), float(plant.bom_qty[edge])
    assert req[sku, 1] == 1.0 and req[recipe, 1] == pytest.approx(rho)
    assert req.sum() == pytest.approx(1.0 + rho)


def test_assign_lines_balances() -> None:
    # 5, 4, 3, 3 -> lines get {5, 3} and {4, 3}
    lines = bom.assign_lines(np.array([5.0, 4.0, 3.0, 3.0]), 2)
    totals = np.bincount(lines, weights=[5, 4, 3, 3])
    assert sorted(totals) == [7.0, 8.0]


def test_actual_sales_load_is_busy_but_feasible(plant: bom.Plant) -> None:
    sales = bom.external_demand(plant, load_sales(V2))
    util = plant.utilisation(sales)
    assert ((util > 0.6) & (util < 0.8)).all()
    peak = plant.load(sales).max(axis=1) / plant.capacity
    assert (peak < (plant.capacity + plant.max_overtime) / plant.capacity).all()
