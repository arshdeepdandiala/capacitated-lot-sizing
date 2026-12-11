import pytest

from lot_sizing.data import generate_instance
from lot_sizing.model import build_model, net_demand
from lot_sizing.solve import evaluate, lp_bound, solve

FORMS = ["bigm", "fl"]


@pytest.mark.parametrize("form", FORMS)
def test_uncapacitated_by_hand(make_tiny, form) -> None:
    # one setup in week 1 (100) + hold 20 then 10 units (30) beats any other plan
    inst = make_tiny([10, 10, 10])
    r = solve(build_model(inst, form), inst)
    assert r.objective == pytest.approx(130)
    assert r.plan.total_cost == pytest.approx(130)


@pytest.mark.parametrize("form", FORMS)
def test_capacity_forces_a_second_setup(make_tiny, form) -> None:
    # at most 20 a week: two setups (200) plus 10 units held one week (10)
    inst = make_tiny([10, 10, 10], capacity=20)
    r = solve(build_model(inst, form), inst)
    assert r.objective == pytest.approx(210)
    assert r.plan.setups.sum() == 2


@pytest.mark.parametrize("form", FORMS)
def test_backlog_when_capacity_is_short(make_tiny, form) -> None:
    # 30 due in week 1, 10 a week can be made: 20 late one week, then 10 late again
    inst = make_tiny([30, 0, 0], capacity=10, setup_cost=0)
    r = solve(build_model(inst, form), inst)
    assert r.objective == pytest.approx(5 * (20 + 10))
    assert r.plan.backlog[0, -1] == pytest.approx(0)


@pytest.mark.parametrize("form", FORMS)
def test_overtime_beats_backlog_when_cheaper(make_tiny, form) -> None:
    inst = make_tiny([20, 0, 0], capacity=10, overtime=10, setup_cost=0)
    r = solve(build_model(inst, form), inst)
    assert r.objective == pytest.approx(2 * 10)
    assert r.plan.overtime[0] == pytest.approx(10)


def test_initial_inventory_is_used_first(make_tiny) -> None:
    inst = make_tiny([10, 10, 10], initial=15)
    d, constant = net_demand(inst)
    assert d.tolist() == [[0, 5, 10]]
    assert constant == pytest.approx(1 * 5)  # 5 units held through week 1
    for form in FORMS:
        r = solve(build_model(inst, form), inst)
        assert r.objective == pytest.approx(r.plan.total_cost)


def test_formulations_agree_and_fl_is_tighter() -> None:
    inst = generate_instance(seed=11, n_items=4, n_weeks=6)
    bigm, fl = build_model(inst, "bigm"), build_model(inst, "fl")
    a, b = solve(bigm, inst, mip_gap=0), solve(fl, inst, mip_gap=0)
    assert a.objective == pytest.approx(b.objective, rel=1e-6)
    assert evaluate(inst, b.plan.production).total_cost == pytest.approx(b.objective, rel=1e-6)
    assert lp_bound(fl) >= lp_bound(bigm) - 1e-6
    assert lp_bound(fl) <= b.objective + 1e-6


def test_fixed_production_is_respected() -> None:
    inst = generate_instance(seed=5, n_items=3, n_weeks=5)
    plan = solve(build_model(inst, "fl"), inst).plan
    frozen = plan.production[:, :2]
    r = solve(build_model(inst, "bigm", fixed_production=frozen), inst)
    assert r.plan.production[:, :2] == pytest.approx(frozen)
