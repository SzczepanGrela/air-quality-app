from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import torch
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings
from .constants import POLLUTANTS
from .features import FEATURE_DIM, ObservationSet, build_features
from .interpolation import SurfaceEstimate, idw_batch
from .models import ModelStatus, ModelVersion
from .queries import latest_measurements
from .training import ResidualMLP


async def estimate_points(
    session: AsyncSession, pollutant: str, targets: np.ndarray
) -> tuple[SurfaceEstimate, str, str | None, datetime | None]:
    if pollutant not in POLLUTANTS:
        raise ValueError("Unsupported pollutant")
    all_rows = await latest_measurements(session)
    settings = get_settings()
    now = datetime.now(UTC)
    fresh_all = [
        row
        for row in all_rows
        if (now - row["measured_at"]).total_seconds() <= settings.stale_after_minutes * 60
    ]
    fresh = [row for row in fresh_all if row["pollutant"] == pollutant]
    sensors = np.array([[row["latitude"], row["longitude"]] for row in fresh], dtype=float)
    values = np.array([row["value"] for row in fresh], dtype=float)
    ages = np.array(
        [(now - row["measured_at"]).total_seconds() / 60 for row in fresh], dtype=float
    )
    estimate = idw_batch(
        targets,
        sensors.reshape((-1, 2)),
        values,
        ages,
        stale_after_minutes=settings.stale_after_minutes,
    )
    measured_at = max((row["measured_at"] for row in fresh), default=None)
    active = await session.scalar(
        select(ModelVersion)
        .where(ModelVersion.pollutant == pollutant, ModelVersion.status == ModelStatus.active)
        .order_by(desc(ModelVersion.activated_at))
        .limit(1)
    )
    if not active or not Path(active.artifact_path).is_file() or not fresh:  # noqa: ASYNC240
        return estimate, "idw", None, measured_at
    observations: dict[str, ObservationSet] = {}
    for code in POLLUTANTS:
        pollutant_rows = [row for row in fresh_all if row["pollutant"] == code]
        if pollutant_rows:
            observations[code] = ObservationSet(
                station_ids=np.asarray([row["station_id"] for row in pollutant_rows], dtype=int),
                coordinates=np.asarray(
                    [[row["latitude"], row["longitude"]] for row in pollutant_rows], dtype=float
                ),
                values=np.asarray([row["value"] for row in pollutant_rows], dtype=float),
            )
    try:
        artifact = torch.load(active.artifact_path, map_location="cpu", weights_only=True)
        if artifact["feature_dim"] != FEATURE_DIM or artifact["pollutant"] != pollutant:
            raise ValueError("Incompatible model artifact")
        feature_rows = [
            build_features(
                target=target,
                when=measured_at or now,
                pollutant=pollutant,
                observations=observations,
            )[0]
            for target in targets
        ]
        normalized = (
            np.stack(feature_rows) - np.asarray(artifact["feature_mean"])
        ) / np.asarray(artifact["feature_scale"])
        model = ResidualMLP()
        model.load_state_dict(artifact["state_dict"])
        model.eval()
        with torch.inference_mode():
            correction = (
                model(torch.from_numpy(normalized.astype(np.float32))).numpy()
                * float(artifact["target_scale"])
            )
        corrected = np.maximum(estimate.values + correction, 0)
        return (
            SurfaceEstimate(
                corrected, estimate.confidence, estimate.nearest_km, estimate.sensors_used
            ),
            "idw_nn",
            active.version,
            measured_at,
        )
    except (OSError, KeyError, RuntimeError, ValueError):
        return estimate, "idw", None, measured_at
