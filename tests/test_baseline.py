import numpy as np
import pytest

from lot_sizing.baseline import planner_plan, poq_periods, poq_plan
from lot_sizing.data import generate_instance
from lot_sizing.model import build_model, net_demand
from lot_sizing.solve import evaluate, solve


def test_poq_cycle_matches_eoq(make_tiny) -> None:
    # EOQ = sqrt(2 * 100 * 10 / 1) = 44.7 units = 4.5 weeks of 10 -> rounds to 4
    inst = make_tiny([10] * 8)
    assert poq_periods(inst).tolist() == [4]
    assert poq_plan(inst).tolist() == [[40, 0, 0, 0, 40, 0, 0, 0]]


def test_poq_covers_net_demand_on_time() -> None:
    inst = generate_instance(seed=2)
    d, _ = net_demand(inst)
    x = poq_plan(inst)
    assert (np.cumsum(x, axis=1) >= np.cumsum(d, axis=1) - 1e-6).all()
    assert x.sum() == pytest.approx(d.sum())


def test_repair_removes_overload_and_keeps_volume() -> None:
    inst = generate_instance(seed=2)
    raw, fixed = poq_plan(inst), planner_plan(inst)
    assert fixed.sum() == pytest.approx(raw.sum())
    assert evaluate(inst, raw).excess_hours > 0  # MRP alone overloads the line
    assert evaluate(inst, fixed).feasible


def test_milp_beats_the_planner() -> None:
    inst = generate_instance(seed=2, n_items=6, n_weeks=8)
    planner = evaluate(inst, planner_plan(inst)).total_cost
    milp = solve(build_model(inst, "fl"), inst, time_limit=30).objective
    assert milp <= planner + 1e-6
