import numpy as np
import pytest

from lot_sizing import multilevel as ml
from lot_sizing.bom import Plant


def two_level(
    setup_a=100.0, setup_b=100.0, hold_a=2.0, hold_b=1.0, capacity=1000.0, init_a=0.0, init_b=0.0
) -> Plant:
    """SKU A (line 0) packs recipe B (tank 1) 1:1; B takes a week. Unit times, so hours = units."""
    return Plant(
        items=["A", "B"],
        is_sku=np.array([True, False]),
        resource=np.array([0, 1]),
        resources=["LINE", "TANK"],
        lead_time=np.array([0, 1]),
        bom_parent=np.array([0]),
        bom_child=np.array([1]),
        bom_qty=np.array([1.0]),
        process_time=np.array([1.0, 1.0]),
        setup_time=np.array([0.0, 0.0]),
        setup_cost=np.array([setup_a, setup_b]),
        holding_cost=np.array([hold_a, hold_b]),
        backlog_cost=np.array([50.0, 0.0]),
        capacity=np.array([capacity, capacity]),
        max_overtime=np.array([0.0, 0.0]),
        overtime_cost=np.array([10.0, 10.0]),
        initial_inventory=np.array([init_a, init_b]),
        mean_demand=np.array([10.0, 0.0]),
        volume_scale=1.0,
    )


DEMAND = np.array([[0.0, 10.0, 10.0], [0.0, 0.0, 0.0]])


@pytest.mark.parametrize("form", ml.FORMULATIONS)
def test_hand_solved_two_level(form) -> None:
    # Make 20 kg of B in week 0 and pack 20 A in week 1: 2 setups + 10 A held a week = 220.
    # Packing twice (300 + 10 kg of B held) or making B twice (400) costs more.
    plant = two_level()
    model = ml.build_model(plant, DEMAND, form, backlog=False)
    res = ml.solve(model, plant, DEMAND)
    assert res.objective == pytest.approx(220.0)
    assert res.plan.total_cost == pytest.approx(220.0)
    assert res.plan.feasible
    np.testing.assert_allclose(res.plan.production, [[0, 20, 0], [20, 0, 0]], atol=1e-6)


def test_lead_time_blocks_packing_before_bulk_arrives() -> None:
    plant = two_level()
    plan = ml.evaluate(plant, DEMAND, np.array([[20.0, 0, 0], [20.0, 0, 0]]))
    assert plan.bulk_short == pytest.approx(20.0)
    assert not plan.feasible


def test_fl_bound_is_at_least_natural() -> None:
    plant = two_level(setup_a=500.0, setup_b=500.0, hold_a=1.0, hold_b=0.5)
    demand = np.array([[0.0, 10, 10, 10, 10], [0, 0, 0, 0, 0]])
    lp = {f: ml.lp_bound(ml.build_model(plant, demand, f, backlog=False)) for f in ml.FORMULATIONS}
    assert lp["echelon"] == pytest.approx(lp["natural"], rel=1e-6)  # a change of variables
    assert lp["fl"] >= lp["natural"] - 1e-6
    assert lp["fl"] > lp["natural"] + 1.0  # and strictly tighter here


def test_fl_refuses_backlog() -> None:
    with pytest.raises(ValueError):
        ml.build_model(two_level(), DEMAND, "fl", backlog=True)


def test_backlog_used_when_capacity_is_short() -> None:
    # Line packs at most 10 a week; 25 due in week 1 must be packed 10 + 10 + 5, late.
    plant = two_level(capacity=10.0, init_b=30.0)
    demand = np.array([[0.0, 25, 0, 0], [0, 0, 0, 0]])
    res = ml.solve(ml.build_model(plant, demand, "natural"), plant, demand)
    assert res.plan.feasible
    assert res.plan.backlog_cost > 0
    assert res.plan.total_cost == pytest.approx(res.objective)


def test_net_echelon_demand_uses_starting_stock_first() -> None:
    plant = two_level(init_a=5.0, init_b=8.0)
    nd = ml.net_echelon_demand(plant, DEMAND)
    # A: 5 on hand covers half of week 1. B (echelon): 8 kg + the 5 A already packed = 13.
    np.testing.assert_allclose(nd[0], [0, 5, 10])
    np.testing.assert_allclose(nd[1], [0, 0, 7])


def test_surplus_sku_stock_does_not_cover_its_recipe() -> None:
    # Two SKUs share recipe C. A holds far more than it will sell; B has none. A's surplus
    # cannot become bulk for B, so C's net demand is B's full need and B can still be planned.
    plant = Plant(
        items=["A", "B", "C"],
        is_sku=np.array([True, True, False]),
        resource=np.array([0, 0, 1]),
        resources=["LINE", "TANK"],
        lead_time=np.array([0, 0, 1]),
        bom_parent=np.array([0, 1]),
        bom_child=np.array([2, 2]),
        bom_qty=np.array([1.0, 1.0]),
        process_time=np.ones(3),
        setup_time=np.zeros(3),
        setup_cost=np.array([10.0, 10.0, 10.0]),
        holding_cost=np.ones(3),
        backlog_cost=np.array([50.0, 50.0, 0.0]),
        capacity=np.array([100.0, 100.0]),
        max_overtime=np.zeros(2),
        overtime_cost=np.ones(2),
        initial_inventory=np.array([500.0, 0.0, 0.0]),
        mean_demand=np.array([5.0, 5.0, 0.0]),
        volume_scale=1.0,
    )
    demand = np.array([[5.0, 5.0, 5.0], [0.0, 5.0, 5.0], [0.0, 0.0, 0.0]])
    # Only A's 15 units of horizon demand count toward C's echelon stock (not 500). Netting
    # them against C's earliest weeks gives [0, 0, 10]: cumulatively never more than B truly
    # needs ([0, 5, 10]), so the split stays valid. Before the cap it was [0, 0, 0].
    np.testing.assert_allclose(ml.net_echelon_demand(plant, demand)[2], [0, 0, 10])
    model = ml.build_model(plant, demand, "fl", backlog=False)
    assert ml.solve(model, plant, demand).plan.feasible
