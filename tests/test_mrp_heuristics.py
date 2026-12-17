import numpy as np
import pytest

from lot_sizing import heuristics as heur
from lot_sizing import mrp
from lot_sizing import multilevel as ml
from tests.test_multilevel import DEMAND, two_level


def test_recipe_requirements_offset_by_lead_time() -> None:
    plant = two_level(init_b=4.0)
    packing = np.array([[0.0, 0.0, 10.0], [0.0, 0.0, 0.0]])
    req = mrp.recipe_requirements(plant, packing)
    # 4 kg on hand covers part of week 2's 10; the other 6 must start in week 1.
    np.testing.assert_allclose(req[1], [0, 6, 0])


def test_material_check_moves_packing_to_when_bulk_exists() -> None:
    plant = two_level(init_b=4.0)
    x = np.array([[10.0, 0.0, 0.0], [6.0, 0.0, 0.0]])  # 6 kg made in week 0 arrive in week 1
    out = mrp.material_check(plant, x)
    np.testing.assert_allclose(out[0], [4, 6, 0])
    assert ml.evaluate(plant, DEMAND, out).bulk_short == pytest.approx(0.0)


def test_mrp_plan_never_packs_missing_bulk() -> None:
    plant = two_level()
    plan = ml.evaluate(plant, DEMAND, mrp.mrp_plan(plant, DEMAND))
    assert plan.bulk_short == pytest.approx(0.0)
    assert plan.production[0].sum() == pytest.approx(20.0)


def test_relax_and_fix_finds_the_hand_optimum() -> None:
    res = heur.relax_and_fix(two_level(), DEMAND, block=1)
    assert res.plan.total_cost == pytest.approx(220.0)


def test_fix_and_optimize_improves_a_poor_start() -> None:
    # Start: make B in weeks 0 and 1 and pack in weeks 1 and 2 (400); the optimum is 220.
    start = np.array([[0, 1, 1], [1, 1, 0]])
    res = heur.fix_and_optimize(two_level(), DEMAND, start, budget=30)
    assert res.history[0][1] == pytest.approx(400.0)
    assert res.plan.total_cost == pytest.approx(220.0)
