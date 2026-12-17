import numpy as np
import pytest

from lot_sizing import bom
from lot_sizing import ml_sensitivity as sens


def test_perfect_forecast_uses_actuals_then_the_engine() -> None:
    mean = np.full((3, 1, 2), 7.0)
    actual = np.array([[1.0, 2.0, 3.0]])
    out = sens.perfect_forecast(mean, actual)
    np.testing.assert_allclose(out[0, 0], [1, 2])
    np.testing.assert_allclose(out[2, 0], [3, 7])  # past the last actual week: engine


def test_scale_volume_raises_load_in_proportion() -> None:
    plant = bom.load_plant()
    big = sens.scale_volume(plant, 1.5)
    assert big.volume_scale == pytest.approx(1.5 * plant.volume_scale)
    np.testing.assert_allclose(big.initial_inventory, 1.5 * plant.initial_inventory)


def test_every_scenario_builds_matching_inputs() -> None:
    for name, build in sens.SCENARIOS.items():
        plant, mean, std, actual, z = build()
        assert mean.shape == std.shape, name
        assert mean.shape[1] == actual.shape[0] == plant.n_items, name
        assert z >= 0, name
