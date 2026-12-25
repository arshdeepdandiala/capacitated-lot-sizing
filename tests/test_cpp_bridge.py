"""The Python side of the C++ engine: instance export, and (when the binary is built) a round trip
in which the engine's plan is re-costed by ``multilevel.evaluate``."""

import json

import numpy as np
import pytest

from lot_sizing import cpp_bridge
from lot_sizing import multilevel as ml


def test_committed_instances_match_the_export():
    """cpp/instances/*.json are what `cpp_bridge export` writes from data/v2."""
    for start in cpp_bridge.STARTS:
        plant, ext = cpp_bridge.window(start)
        name = f"week {start}, 12 weeks, steady start"
        expected = cpp_bridge.instance_dict(plant, ext, name=name)
        committed = json.loads((cpp_bridge.INSTANCE_DIR / f"w{start:02d}.json").read_text())
        assert committed.keys() == expected.keys()
        for key, value in expected.items():
            if isinstance(value, list) and value and isinstance(value[0], float | list):
                np.testing.assert_allclose(np.array(committed[key]), np.array(value), rtol=1e-12)
            else:
                assert committed[key] == value, key


def test_instance_dict_shapes():
    plant, ext = cpp_bridge.window(0)
    d = cpp_bridge.instance_dict(plant, ext)
    assert d["weeks"] == ext.shape[1] == 12
    assert len(d["items"]) == len(d["demand"]) == plant.n_items
    assert len(d["bom"]) == len(plant.bom_parent)
    recipe_rows = [row for row, sku in zip(d["demand"], d["is_sku"], strict=True) if not sku]
    assert all(row == [0.0] * 12 for row in recipe_rows)


def test_lp_polish_never_costs_more():
    plant, ext = cpp_bridge.window(20)
    req = plant.dependent(ext)
    x = np.zeros_like(req)  # lot-for-lot, recipes a week early: on time, pays every setup
    for i in range(plant.n_items):
        lt = int(plant.lead_time[i])
        x[i, : ext.shape[1] - lt] = req[i, lt:]
    before = ml.evaluate(plant, ext, x)
    after, _ = cpp_bridge.lp_polish(plant, ext, x)
    assert after.total_cost <= before.total_cost + 1e-6
    assert cpp_bridge.on_time(after)


@pytest.fixture
def engine():
    try:
        return cpp_bridge.find_binary()
    except FileNotFoundError:
        pytest.skip("C++ engine not built (cmake -S cpp -B cpp/build && cmake --build cpp/build)")


@pytest.mark.parametrize("method", ["tabu", "anneal"])
def test_engine_plan_costs_the_same_in_python(engine, method):
    plant, ext = cpp_bridge.window(0)
    path = cpp_bridge.INSTANCE_DIR / "w00.json"
    run = cpp_bridge.run_engine(path, method, 0.5, seed=1, binary=engine)
    plan = ml.evaluate(plant, ext, run.production)
    assert run.stats["feasible"]
    assert cpp_bridge.on_time(plan)
    assert plan.total_cost == pytest.approx(run.stats["cost"], rel=1e-9)
    # Far better than MRP's $108K on this window (results/v2_heuristics.csv).
    assert plan.total_cost < 85_000
