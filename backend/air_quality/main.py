from datetime import UTC, datetime, timedelta
from typing import Annotated

import numpy as np
from fastapi import Depends, FastAPI, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import desc, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings
from .constants import POLLUTANTS
from .db import get_session
from .estimation import estimate_points
from .models import ModelMetric, ModelStatus, ModelVersion, Station
from .queries import latest_measurements, search_stations, station_history
from .rate_limit import RateLimitMiddleware
from .schemas import (
    EstimateOut,
    HistoryPoint,
    MeasurementOut,
    ModelMetricOut,
    PollutantOut,
    StationOut,
)
from .tiles import render_tile

settings = get_settings()
app = FastAPI(
    title="Air Quality App API",
    version="0.1.0",
    docs_url="/api/docs" if settings.environment != "production" else None,
    openapi_url="/api/openapi.json" if settings.environment != "production" else None,
)
app.add_middleware(RateLimitMiddleware, requests_per_minute=settings.rate_limit_per_minute)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["GET"],
    allow_headers=["Accept", "Content-Type"],
)

Session = Annotated[AsyncSession, Depends(get_session)]


def valid_pollutant(value: str) -> str:
    if value not in POLLUTANTS:
        raise HTTPException(404, "Unsupported pollutant")
    return value


@app.get("/api/v1/pollutants", response_model=list[PollutantOut])
async def pollutants() -> list[PollutantOut]:
    return [
        PollutantOut(code=item.code, label=item.label, unit=item.canonical_unit)
        for item in POLLUTANTS.values()
    ]


@app.get("/api/v1/stations", response_model=list[StationOut])
async def stations(
    session: Session,
    q: str | None = Query(default=None, min_length=2, max_length=100),
    pollutant: str | None = None,
    west: float | None = Query(default=None, ge=-180, le=180),
    south: float | None = Query(default=None, ge=-90, le=90),
    east: float | None = Query(default=None, ge=-180, le=180),
    north: float | None = Query(default=None, ge=-90, le=90),
    limit: int = Query(default=100, ge=1, le=500),
) -> list[Station]:
    if pollutant:
        valid_pollutant(pollutant)
    return await search_stations(
        session,
        query=q,
        pollutant=pollutant,
        west=west,
        south=south,
        east=east,
        north=north,
        limit=limit,
    )


@app.get("/api/v1/stations/{station_id}", response_model=StationOut)
async def station(station_id: int, session: Session) -> Station:
    result = await session.get(Station, station_id)
    if not result:
        raise HTTPException(404, "Station not found")
    return result


@app.get("/api/v1/stations/{station_id}/latest", response_model=list[MeasurementOut])
async def station_latest(station_id: int, session: Session) -> list[MeasurementOut]:
    rows = await latest_measurements(session, station_id=station_id)
    now = datetime.now(UTC)
    return [
        MeasurementOut(
            pollutant=row["pollutant"],
            value=row["value"],
            unit=row["unit"],
            measured_at=row["measured_at"],
            stale=(now - row["measured_at"]) > timedelta(minutes=settings.stale_after_minutes),
        )
        for row in rows
    ]


@app.get("/api/v1/stations/{station_id}/history", response_model=list[HistoryPoint])
async def history(
    station_id: int,
    session: Session,
    pollutant: str,
    date_from: Annotated[datetime, Query(alias="from")],
    date_to: Annotated[datetime, Query(alias="to")],
) -> list[dict[str, object]]:
    valid_pollutant(pollutant)
    if date_from.tzinfo is None or date_to.tzinfo is None:
        raise HTTPException(422, "Timezone is required")
    return await station_history(session, station_id, pollutant, date_from, date_to)


@app.get("/api/v1/map/estimate", response_model=EstimateOut)
async def estimate(
    session: Session,
    pollutant: str,
    lat: float = Query(ge=48.5, le=55.2),
    lon: float = Query(ge=13.5, le=24.5),
) -> EstimateOut:
    valid_pollutant(pollutant)
    surface, method, version, measured_at = await estimate_points(
        session, pollutant, np.array([[lat, lon]], dtype=float)
    )
    value = surface.values[0]
    return EstimateOut(
        pollutant=pollutant,
        latitude=lat,
        longitude=lon,
        value=float(value) if np.isfinite(value) else None,
        unit=POLLUTANTS[pollutant].canonical_unit,
        method=method if np.isfinite(value) else None,
        model_version=version,
        confidence=float(surface.confidence[0]),
        nearest_sensor_km=(
            float(surface.nearest_km[0]) if np.isfinite(surface.nearest_km[0]) else None
        ),
        sensors_used=int(surface.sensors_used[0]),
        measured_at=measured_at,
    )


@app.get("/api/v1/map/tiles/{pollutant}/{z}/{x}/{y}.webp")
async def tile(pollutant: str, z: int, x: int, y: int, session: Session) -> Response:
    valid_pollutant(pollutant)
    if not 4 <= z <= 13 or x < 0 or y < 0 or x >= 2**z or y >= 2**z:
        raise HTTPException(404, "Invalid tile")
    cache_dir = settings.tile_cache_dir / pollutant / str(z) / str(x)
    cache_file = cache_dir / f"{y}.webp"
    if cache_file.exists():
        return Response(
            cache_file.read_bytes(),
            media_type="image/webp",
            headers={"Cache-Control": "public,max-age=900"},
        )
    content, _version = await render_tile(session, pollutant, z, x, y)
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_file.write_bytes(content)
    return Response(
        content, media_type="image/webp", headers={"Cache-Control": "public,max-age=900"}
    )


@app.get("/api/v1/models/metrics", response_model=list[ModelMetricOut])
async def model_metrics(session: Session) -> list[ModelMetricOut]:
    return await _model_metrics(session)


@app.get("/api/v1/models/current", response_model=list[ModelMetricOut])
async def current_models(session: Session) -> list[ModelMetricOut]:
    return await _model_metrics(session, current_only=True)


async def _model_metrics(
    session: AsyncSession, *, current_only: bool = False
) -> list[ModelMetricOut]:
    query = select(ModelVersion)
    if current_only:
        query = query.where(ModelVersion.status == ModelStatus.active)
    models = list(
        (
            await session.scalars(
                query.order_by(ModelVersion.pollutant, desc(ModelVersion.trained_at)).limit(100)
            )
        ).all()
    )
    output: list[ModelMetricOut] = []
    for model in models:
        metric = await session.scalar(
            select(ModelMetric)
            .where(ModelMetric.model_id == model.id)
            .order_by(desc(ModelMetric.evaluated_to))
            .limit(1)
        )
        output.append(
            ModelMetricOut(
                pollutant=model.pollutant,
                version=model.version,
                status=model.status.value,
                trained_at=model.trained_at,
                sample_count=metric.sample_count if metric else model.training_samples,
                station_count=metric.station_count if metric else model.training_stations,
                mae=metric.mae if metric else None,
                rmse=metric.rmse if metric else None,
                bias=metric.bias if metric else None,
                within_tolerance=metric.within_tolerance if metric else None,
                category_accuracy=metric.category_accuracy if metric else None,
                idw_mae=metric.idw_mae if metric else None,
            )
        )
    return output


@app.get("/api/v1/health/live")
async def liveness() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/v1/health/ready")
async def readiness(session: Session) -> dict[str, str]:
    try:
        await session.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(503, "Database unavailable") from exc
    return {"status": "ready"}
