from dataclasses import dataclass
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import numpy as np

EARTH_RADIUS_KM = 6371.0088
WARSAW = ZoneInfo("Europe/Warsaw")


@dataclass(frozen=True)
class SurfaceEstimate:
    values: np.ndarray
    confidence: np.ndarray
    nearest_km: np.ndarray
    sensors_used: np.ndarray


def haversine_matrix(targets: np.ndarray, sensors: np.ndarray) -> np.ndarray:
    """Return target-to-sensor distances in kilometres."""
    target_lat = np.radians(targets[:, 0])[:, None]
    target_lon = np.radians(targets[:, 1])[:, None]
    sensor_lat = np.radians(sensors[:, 0])[None, :]
    sensor_lon = np.radians(sensors[:, 1])[None, :]
    dlat = sensor_lat - target_lat
    dlon = sensor_lon - target_lon
    a = np.sin(dlat / 2) ** 2 + np.cos(target_lat) * np.cos(sensor_lat) * np.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(np.clip(a, 0, 1)))


def idw_batch(
    targets: np.ndarray,
    sensors: np.ndarray,
    values: np.ndarray,
    ages_minutes: np.ndarray | None = None,
    *,
    neighbors: int = 8,
    power: float = 2.0,
    stale_after_minutes: float = 180.0,
) -> SurfaceEstimate:
    if len(sensors) == 0:
        size = len(targets)
        return SurfaceEstimate(
            np.full(size, np.nan), np.zeros(size), np.full(size, np.nan), np.zeros(size, int)
        )
    distances = haversine_matrix(targets, sensors)
    count = min(neighbors, len(sensors))
    nearest_idx = np.argpartition(distances, count - 1, axis=1)[:, :count]
    nearest_distances = np.take_along_axis(distances, nearest_idx, axis=1)
    nearest_values = values[nearest_idx]
    exact = nearest_distances <= 0.001
    weights = 1.0 / np.maximum(nearest_distances, 0.001) ** power
    weighted = np.sum(weights * nearest_values, axis=1) / np.sum(weights, axis=1)
    if np.any(exact):
        rows = np.where(np.any(exact, axis=1))[0]
        for row in rows:
            weighted[row] = nearest_values[row, np.argmax(exact[row])]
    nearest = np.min(nearest_distances, axis=1)
    spread = np.max(nearest_distances, axis=1)
    distance_score = np.exp(-nearest / 50.0) * np.exp(-spread / 250.0)
    count_score = np.minimum(count / 3.0, 1.0)
    if ages_minutes is None:
        age_score = np.ones(len(targets))
    else:
        neighbor_ages = ages_minutes[nearest_idx]
        age_score = np.exp(-np.mean(neighbor_ages, axis=1) / stale_after_minutes)
    confidence = np.clip(distance_score * count_score * age_score, 0, 1)
    return SurfaceEstimate(weighted, confidence, nearest, np.full(len(targets), count))


def cyclic_time_features(when: datetime) -> np.ndarray:
    local = (
        when.astimezone(WARSAW)
        if when.tzinfo
        else when.replace(tzinfo=UTC).astimezone(WARSAW)
    )
    minute_of_day = local.hour * 60 + local.minute
    day_of_year = local.timetuple().tm_yday - 1 + minute_of_day / 1440
    day_of_week = local.weekday() + minute_of_day / 1440
    return np.array(
        [
            np.sin(2 * np.pi * minute_of_day / 1440),
            np.cos(2 * np.pi * minute_of_day / 1440),
            np.sin(2 * np.pi * day_of_week / 7),
            np.cos(2 * np.pi * day_of_week / 7),
            np.sin(2 * np.pi * day_of_year / 365.2425),
            np.cos(2 * np.pi * day_of_year / 365.2425),
        ],
        dtype=np.float32,
    )
