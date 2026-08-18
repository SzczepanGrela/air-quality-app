from datetime import UTC, datetime

import numpy as np
from air_quality.features import FEATURE_DIM, ObservationSet, build_features


def test_feature_contract_handles_missing_auxiliary_pollutants() -> None:
    observations = {
        "PM2.5": ObservationSet(
            station_ids=np.arange(1, 10),
            coordinates=np.column_stack((np.linspace(51, 53, 9), np.linspace(18, 22, 9))),
            values=np.linspace(10, 50, 9),
        )
    }
    features, idw, _nearest, used = build_features(
        target=np.array([52.0, 20.0]),
        when=datetime(2025, 1, 1, tzinfo=UTC),
        pollutant="PM2.5",
        observations=observations,
        excluded_station_id=5,
    )
    assert features.shape == (FEATURE_DIM,)
    assert np.isfinite(features).all()
    assert idw > 0
    assert used == 8

