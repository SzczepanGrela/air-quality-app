from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import torch
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings
from .features import FEATURE_DIM, ObservationSet, build_features
from .models import (
    EvaluationPrediction,
    MeasurementRaw,
    ModelMetric,
    ModelStatus,
    ModelVersion,
    Sensor,
    Station,
)


class ResidualMLP(torch.nn.Module):
    def __init__(self) -> None:
        super().__init__()
        self.network = torch.nn.Sequential(
            torch.nn.Linear(FEATURE_DIM, 64),
            torch.nn.ReLU(),
            torch.nn.Linear(64, 32),
            torch.nn.ReLU(),
            torch.nn.Linear(32, 16),
            torch.nn.ReLU(),
            torch.nn.Linear(16, 1),
        )

    def forward(self, features: torch.Tensor) -> torch.Tensor:
        return self.network(features).squeeze(-1)


async def _load_observations(
    session: AsyncSession,
) -> dict[datetime, dict[str, ObservationSet]]:
    cutoff = datetime.now(UTC) - timedelta(days=8)
    rows = (
        await session.execute(
            select(
                MeasurementRaw.measured_at,
                MeasurementRaw.pollutant,
                MeasurementRaw.value,
                Station.id,
                Station.latitude,
                Station.longitude,
            )
            .join(Sensor, Sensor.id == MeasurementRaw.sensor_id)
            .join(Station, Station.id == Sensor.station_id)
            .where(
                MeasurementRaw.measured_at >= cutoff,
                MeasurementRaw.valid.is_(True),
                Sensor.active.is_(True),
                Station.active.is_(True),
            )
            .order_by(MeasurementRaw.measured_at)
        )
    ).all()
    grouped: dict[tuple[datetime, str], list[tuple[int, float, float, float]]] = defaultdict(list)
    for row in rows:
        grouped[(row.measured_at, row.pollutant)].append(
            (row.id, row.latitude, row.longitude, row.value)
        )
    snapshots: dict[datetime, dict[str, ObservationSet]] = defaultdict(dict)
    for (measured_at, pollutant), values in grouped.items():
        # Multiple sensors of one pollutant at the same station are collapsed to one target.
        per_station: dict[int, list[tuple[float, float, float]]] = defaultdict(list)
        for station_id, lat, lon, value in values:
            per_station[station_id].append((lat, lon, value))
        normalized = [
            (station_id, items[0][0], items[0][1], float(np.mean([item[2] for item in items])))
            for station_id, items in per_station.items()
        ]
        snapshots[measured_at][pollutant] = ObservationSet(
            station_ids=np.asarray([row[0] for row in normalized], dtype=int),
            coordinates=np.asarray([[row[1], row[2]] for row in normalized], dtype=float),
            values=np.asarray([row[3] for row in normalized], dtype=float),
        )
    return snapshots


def _dataset(
    snapshots: dict[datetime, dict[str, ObservationSet]], pollutant: str
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    records: list[tuple[np.ndarray, float, float, int, datetime, float, int]] = []
    rng = np.random.default_rng(202502)
    for when, observations in snapshots.items():
        primary = observations.get(pollutant)
        if primary is None or len(primary.values) < 4:
            continue
        for index, station_id in enumerate(primary.station_ids):
            try:
                features, idw, nearest, used = build_features(
                    target=primary.coordinates[index],
                    when=when,
                    pollutant=pollutant,
                    observations=observations,
                    excluded_station_id=int(station_id),
                )
            except ValueError:
                continue
            records.append(
                (features, primary.values[index] - idw, idw, int(station_id), when, nearest, used)
            )
    if len(records) > 50_000:
        selected = rng.choice(len(records), 50_000, replace=False)
        records = [records[index] for index in selected]
    if not records:
        return tuple(np.array([]) for _ in range(7))  # type: ignore[return-value]
    return (
        np.stack([row[0] for row in records]),
        np.asarray([row[1] for row in records], dtype=np.float32),
        np.asarray([row[2] for row in records], dtype=np.float32),
        np.asarray([row[3] for row in records], dtype=int),
        np.asarray([row[4].timestamp() for row in records], dtype=float),
        np.asarray([row[5] for row in records], dtype=float),
        np.asarray([row[6] for row in records], dtype=int),
    )


async def train_pollutant(session: AsyncSession, pollutant: str) -> bool:
    settings = get_settings()
    snapshots = await _load_observations(session)
    features, residuals, idw, station_ids, timestamps, nearest, used = _dataset(
        snapshots, pollutant
    )
    if len(features) < 2_000 or len(np.unique(station_ids)) < 10:
        return False
    time_boundary = np.quantile(timestamps, 0.85)
    heldout_stations = {sid for sid in np.unique(station_ids) if hash(int(sid)) % 5 == 0}
    test_mask = (timestamps >= time_boundary) | np.isin(station_ids, list(heldout_stations))
    train_mask = ~test_mask
    if test_mask.sum() < 1_000 or len(np.unique(station_ids[test_mask])) < 10:
        return False

    x_train = features[train_mask]
    y_train = residuals[train_mask]
    mean = x_train.mean(axis=0)
    scale = x_train.std(axis=0)
    scale[scale < 1e-6] = 1.0
    target_scale = max(float(y_train.std()), 1.0)
    x_train = (x_train - mean) / scale
    x_test = (features[test_mask] - mean) / scale
    y_train_scaled = y_train / target_scale

    torch.set_num_threads(2)
    torch.manual_seed(202502)
    model = ResidualMLP()
    optimizer = torch.optim.Adam(model.parameters(), lr=1e-3, weight_decay=1e-5)
    loss_fn = torch.nn.SmoothL1Loss()
    train_x = torch.from_numpy(x_train.astype(np.float32))
    train_y = torch.from_numpy(y_train_scaled.astype(np.float32))
    best_loss = float("inf")
    best_state: dict[str, torch.Tensor] | None = None
    stale_epochs = 0
    batch_size = 512
    for _epoch in range(100):
        model.train()
        permutation = torch.randperm(len(train_x))
        total = 0.0
        for start in range(0, len(train_x), batch_size):
            indexes = permutation[start : start + batch_size]
            optimizer.zero_grad()
            loss = loss_fn(model(train_x[indexes]), train_y[indexes])
            loss.backward()
            optimizer.step()
            total += float(loss) * len(indexes)
        epoch_loss = total / len(train_x)
        if epoch_loss < best_loss - 1e-5:
            best_loss = epoch_loss
            best_state = {key: value.detach().clone() for key, value in model.state_dict().items()}
            stale_epochs = 0
        else:
            stale_epochs += 1
            if stale_epochs >= 10:
                break
    if best_state is not None:
        model.load_state_dict(best_state)
    model.eval()
    with torch.inference_mode():
        correction = model(torch.from_numpy(x_test.astype(np.float32))).numpy() * target_scale
    actual = residuals[test_mask] + idw[test_mask]
    predicted = np.maximum(idw[test_mask] + correction, 0)
    errors = predicted - actual
    idw_errors = idw[test_mask] - actual
    mae = float(np.mean(np.abs(errors)))
    idw_mae = float(np.mean(np.abs(idw_errors)))
    rmse = float(np.sqrt(np.mean(errors**2)))
    bias = float(np.mean(errors))
    tolerance = np.maximum(5.0, np.abs(actual) * 0.2)
    within = float(np.mean(np.abs(errors) <= tolerance))
    category_accuracy = float(
        np.mean(_category(predicted, pollutant) == _category(actual, pollutant))
    )

    now = datetime.now(UTC)
    version = f"{pollutant.lower().replace('.', '')}-{now:%Y%m%dT%H%M%SZ}"
    artifact_dir = Path(settings.model_dir) / pollutant
    artifact_dir.mkdir(parents=True, exist_ok=True)
    artifact_path = artifact_dir / f"{version}.pt"
    torch.save(
        {
            "state_dict": model.state_dict(),
            "feature_dim": FEATURE_DIM,
            "feature_mean": mean,
            "feature_scale": scale,
            "target_scale": target_scale,
            "pollutant": pollutant,
            "version": version,
        },
        artifact_path,
    )
    accepted = mae < idw_mae
    record = ModelVersion(
        pollutant=pollutant,
        version=version,
        status=ModelStatus.active if accepted else ModelStatus.rejected,
        architecture={"layers": [FEATURE_DIM, 64, 32, 16, 1], "kind": "residual_mlp"},
        feature_config={"neighbors": 8, "version": 1},
        training_from=datetime.fromtimestamp(float(timestamps.min()), UTC),
        training_to=datetime.fromtimestamp(float(timestamps.max()), UTC),
        training_samples=int(train_mask.sum()),
        training_stations=len(np.unique(station_ids[train_mask])),
        artifact_path=str(artifact_path),
        git_commit=settings.git_commit,
        activated_at=now if accepted else None,
    )
    if accepted:
        await session.execute(
            update(ModelVersion)
            .where(
                ModelVersion.pollutant == pollutant,
                ModelVersion.status == ModelStatus.active,
            )
            .values(status=ModelStatus.archived)
        )
    session.add(record)
    await session.flush()
    session.add(
        ModelMetric(
            model_id=record.id,
            evaluated_from=datetime.fromtimestamp(float(timestamps[test_mask].min()), UTC),
            evaluated_to=datetime.fromtimestamp(float(timestamps[test_mask].max()), UTC),
            sample_count=int(test_mask.sum()),
            station_count=len(np.unique(station_ids[test_mask])),
            mae=mae,
            rmse=rmse,
            bias=bias,
            within_tolerance=within,
            category_accuracy=category_accuracy,
            idw_mae=idw_mae,
        )
    )
    sample_indexes = np.flatnonzero(test_mask)[:10_000]
    for output_index, source_index in enumerate(sample_indexes):
        session.add(
            EvaluationPrediction(
                model_id=record.id,
                station_id=int(station_ids[source_index]),
                measured_at=datetime.fromtimestamp(float(timestamps[source_index]), UTC),
                actual=float(actual[output_index]),
                predicted=float(predicted[output_index]),
                idw_predicted=float(idw[source_index]),
                nearest_distance_km=float(nearest[source_index]),
                neighbor_count=int(used[source_index]),
            )
        )
    await session.commit()
    return True


def _category(values: np.ndarray, pollutant: str) -> np.ndarray:
    thresholds = {
        "PM2.5": [13, 35, 55, 75, 110],
        "PM10": [20, 50, 80, 110, 150],
        "NO2": [40, 100, 150, 200, 400],
        "O3": [70, 120, 150, 180, 240],
        "SO2": [50, 100, 200, 350, 500],
        "CO": [3000, 7000, 11000, 15000, 21000],
    }
    return np.digitize(values, thresholds[pollutant])
