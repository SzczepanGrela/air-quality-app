from datetime import UTC, datetime

import numpy as np
from air_quality.interpolation import cyclic_time_features, idw_batch


def test_idw_returns_sensor_value_at_sensor_location() -> None:
    sensors = np.array([[52.0, 21.0], [51.0, 19.0], [53.0, 18.0]])
    values = np.array([12.0, 50.0, 90.0])
    result = idw_batch(np.array([[52.0, 21.0]]), sensors, values)
    assert result.values[0] == 12.0
    assert result.confidence[0] > 0


def test_idw_without_sensors_returns_missing_not_zero() -> None:
    result = idw_batch(np.array([[52.0, 21.0]]), np.empty((0, 2)), np.array([]))
    assert np.isnan(result.values[0])
    assert result.confidence[0] == 0


def test_annual_cycle_contains_sine_and_cosine() -> None:
    features = cyclic_time_features(datetime(2025, 1, 1, tzinfo=UTC))
    assert features.shape == (6,)
    assert np.isfinite(features).all()

