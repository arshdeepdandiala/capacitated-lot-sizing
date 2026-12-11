import numpy as np
import pytest

from lot_sizing.data import Instance


def tiny(
    demand,
    capacity=1000.0,
    overtime=0.0,
    setup_cost=100.0,
    holding=1.0,
    backlog=5.0,
    overtime_cost=2.0,
    setup_time=0.0,
    initial=0.0,
) -> Instance:
    """One item, unit processing time, so hours = units."""
    d = np.atleast_2d(np.asarray(demand, dtype=float))
    n = d.shape[1]
    return Instance(
        items=["A"],
        demand=d,
        capacity=np.full(n, float(capacity)),
        max_overtime=np.full(n, float(overtime)),
        process_time=np.array([1.0]),
        setup_time=np.array([float(setup_time)]),
        setup_cost=np.array([float(setup_cost)]),
        holding_cost=np.array([float(holding)]),
        backlog_cost=np.array([float(backlog)]),
        overtime_cost=float(overtime_cost),
        initial_inventory=np.array([float(initial)]),
    )


@pytest.fixture
def make_tiny():
    return tiny
