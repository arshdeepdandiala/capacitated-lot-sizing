import numpy as np
import pytest

from lot_sizing.data import generate_instance, load_instance, save_instance


def test_generator_is_seeded_and_hits_utilisation() -> None:
    a = generate_instance(seed=1, utilisation=0.8)
    b = generate_instance(seed=1, utilisation=0.8)
    np.testing.assert_array_equal(a.demand, b.demand)
    assert a.utilisation() == pytest.approx(0.8, abs=0.01)  # rounding to whole cases
    assert a.demand.shape == (10, 12)
    assert (a.demand >= 0).all()


def test_costs_are_consistent() -> None:
    inst = generate_instance(seed=3)
    assert (inst.backlog_cost > inst.holding_cost).all()  # late is dearer than early
    assert (inst.setup_cost > 0).all()
    assert (inst.setup_time >= 2).all() and (inst.setup_time <= 6).all()


def test_big_m_is_tight() -> None:
    inst = generate_instance(seed=2)
    m = inst.big_m()
    line = (inst.capacity + inst.max_overtime - inst.setup_time[:, None]) / inst.process_time[
        :, None
    ]
    assert (m <= line + 1e-9).all()
    net = inst.demand.sum(axis=1) - inst.initial_inventory
    assert (m <= net[:, None] + 1e-9).all()


def test_window_and_round_trip(tmp_path) -> None:
    inst = generate_instance(seed=4, n_weeks=20)
    w = inst.window(5, 12)
    np.testing.assert_array_equal(w.demand, inst.demand[:, 5:17])
    with pytest.raises(ValueError):
        inst.window(10, 12)
    save_instance(inst, tmp_path / "x.json")
    back = load_instance(tmp_path / "x.json")
    np.testing.assert_allclose(back.demand, inst.demand)
    assert back.items == inst.items
    assert back.overtime_cost == inst.overtime_cost
