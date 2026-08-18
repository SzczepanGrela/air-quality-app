from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

import numpy as np
from pyproj import Transformer

from .constants import POLLUTANTS
from .interpolation import cyclic_time_features, haversine_matrix, idw_batch

NEIGHBORS = 8
NEIGHBOR_FEATURES = 8
SUMMARY_FEATURES = 10
AUXILIARY_FEATURES = 4 * (len(POLLUTANTS) - 1)
FEATURE_DIM = (
    NEIGHBORS * NEIGHBOR_FEATURES + SUMMARY_FEATURES + 6 + 2 + 2 + AUXILIARY_FEATURES
)
TRANSFORMER = Transformer.from_crs("EPSG:4326", "EPSG:2180", always_xy=True)
WARSAW = ZoneInfo("Europe/Warsaw")


@dataclass(frozen=True)
class ObservationSet:
    station_ids: np.ndarray
    coordinates: np.ndarray  # latitude, longitude
    values: np.ndarray


def _idw_scalar(target: np.ndarray, observations: ObservationSet) -> tuple[float, float, int]:
    result = idw_batch(target[None, :], observations.coordinates, observations.values)
    return float(result.values[0]), float(result.nearest_km[0]), int(result.sensors_used[0])


def build_features(
    *,
    target: np.ndarray,
    when: datetime,
    pollutant: str,
    observations: dict[str, ObservationSet],
    excluded_station_id: int | None = None,
) -> tuple[np.ndarray, float, float, int]:
    primary = observations[pollutant]
    mask = (
        primary.station_ids != excluded_station_id
        if excluded_station_id is not None
        else np.ones(len(primary.station_ids), dtype=bool)
    )
    usable = ObservationSet(
        primary.station_ids[mask], primary.coordinates[mask], primary.values[mask]
    )
    if not len(usable.values):
        raise ValueError("No neighboring observations")
    distances = haversine_matrix(target[None, :], usable.coordinates)[0]
    order = np.argsort(distances)[:NEIGHBORS]
    target_x, target_y = TRANSFORMER.transform(float(target[1]), float(target[0]))
    sensor_x, sensor_y = TRANSFORMER.transform(
        usable.coordinates[order, 1], usable.coordinates[order, 0]
    )
    dx = (np.asarray(sensor_x) - target_x) / 100_000.0
    dy = (np.asarray(sensor_y) - target_y) / 100_000.0
    bearing = np.arctan2(dx, dy)
    neighbor_block = np.zeros((NEIGHBORS, NEIGHBOR_FEATURES), dtype=np.float32)
    neighbor_block[: len(order)] = np.column_stack(
        (
            usable.values[order],
            dx,
            dy,
            distances[order] / 100.0,
            np.sin(bearing),
            np.cos(bearing),
            np.zeros(len(order)),  # observations in a snapshot have age zero
            np.ones(len(order)),
        )
    )
    idw, nearest, used = _idw_scalar(target, usable)
    selected_values = usable.values[order]
    selected_distances = distances[order]
    summary = np.array(
        [
            idw,
            np.mean(selected_values),
            np.min(selected_values),
            np.max(selected_values),
            np.std(selected_values),
            np.ptp(selected_values),
            len(order) / NEIGHBORS,
            np.min(selected_distances) / 100.0,
            np.mean(selected_distances) / 100.0,
            np.max(selected_distances) / 100.0,
        ],
        dtype=np.float32,
    )
    auxiliary: list[float] = []
    for code in POLLUTANTS:
        if code == pollutant:
            continue
        other = observations.get(code)
        if other is None or not len(other.values):
            auxiliary.extend([0.0, 0.0, 0.0, 0.0])
            continue
        other_mask = (
            other.station_ids != excluded_station_id
            if excluded_station_id is not None
            else np.ones(len(other.station_ids), dtype=bool)
        )
        other = ObservationSet(
            other.station_ids[other_mask], other.coordinates[other_mask], other.values[other_mask]
        )
        if not len(other.values):
            auxiliary.extend([0.0, 0.0, 0.0, 0.0])
            continue
        other_idw, _, other_used = _idw_scalar(target, other)
        auxiliary.extend(
            [other_idw, float(np.mean(other.values)), other_used / NEIGHBORS, 1.0]
        )
    local = when.astimezone(WARSAW)
    flags = np.array(
        [float(local.weekday() >= 5), float(local.month in {10, 11, 12, 1, 2, 3})],
        dtype=np.float32,
    )
    spatial = np.array([target_x / 1_000_000.0, target_y / 1_000_000.0], dtype=np.float32)
    features = np.concatenate(
        (
            neighbor_block.ravel(),
            summary,
            cyclic_time_features(when),
            spatial,
            flags,
            np.asarray(auxiliary, dtype=np.float32),
        )
    ).astype(np.float32)
    if len(features) != FEATURE_DIM:
        raise RuntimeError(f"Feature contract mismatch: {len(features)} != {FEATURE_DIM}")
    return features, idw, nearest, used
