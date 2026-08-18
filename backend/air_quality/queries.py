from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from .config import get_settings
from .models import (
    MeasurementDaily,
    MeasurementDaypart,
    MeasurementHourly,
    MeasurementRaw,
    Sensor,
    Station,
)


async def latest_measurements(
    session: AsyncSession, *, pollutant: str | None = None, station_id: int | None = None
) -> list[dict[str, Any]]:
    ranked = (
        select(
            MeasurementRaw.sensor_id,
            MeasurementRaw.pollutant,
            MeasurementRaw.value,
            MeasurementRaw.unit,
            MeasurementRaw.measured_at,
            func.row_number()
            .over(
                partition_by=MeasurementRaw.sensor_id,
                order_by=MeasurementRaw.measured_at.desc(),
            )
            .label("rank"),
        )
        .where(MeasurementRaw.valid.is_(True))
        .subquery()
    )
    statement = (
        select(
            ranked.c.pollutant,
            ranked.c.value,
            ranked.c.unit,
            ranked.c.measured_at,
            Sensor.id.label("sensor_id"),
            Station.id.label("station_id"),
            Station.name,
            Station.latitude,
            Station.longitude,
        )
        .join(Sensor, Sensor.id == ranked.c.sensor_id)
        .join(Station, Station.id == Sensor.station_id)
        .where(ranked.c.rank == 1, Sensor.active.is_(True), Station.active.is_(True))
    )
    if pollutant:
        statement = statement.where(ranked.c.pollutant == pollutant)
    if station_id:
        statement = statement.where(Station.id == station_id)
    rows = (await session.execute(statement)).mappings().all()
    return [dict(row) for row in rows]


async def station_history(
    session: AsyncSession,
    station_id: int,
    pollutant: str,
    date_from: datetime,
    date_to: datetime,
) -> list[dict[str, Any]]:
    settings = get_settings()
    if date_to <= date_from:
        return []
    oldest = datetime.now(UTC) - timedelta(days=settings.max_history_days)
    date_from = max(date_from.astimezone(UTC), oldest)
    date_to = min(date_to.astimezone(UTC), datetime.now(UTC) + timedelta(minutes=1))
    common_filter = and_(Sensor.station_id == station_id, Sensor.pollutant == pollutant)
    result: list[dict[str, Any]] = []

    raw_rows = (
        await session.execute(
            select(MeasurementRaw.measured_at, MeasurementRaw.value)
            .join(Sensor, Sensor.id == MeasurementRaw.sensor_id)
            .where(
                common_filter,
                MeasurementRaw.measured_at >= date_from,
                MeasurementRaw.measured_at < date_to,
                MeasurementRaw.valid.is_(True),
            )
            .order_by(MeasurementRaw.measured_at)
        )
    ).all()
    result.extend(
        {
            "measured_at": row.measured_at,
            "value": row.value,
            "minimum": None,
            "maximum": None,
            "coverage": 1.0,
            "resolution": "raw",
        }
        for row in raw_rows
    )

    for model, resolution in (
        (MeasurementHourly, "hourly"),
        (MeasurementDaypart, "daypart"),
        (MeasurementDaily, "daily"),
    ):
        rows = (
            await session.execute(
                select(
                    model.period_start,
                    model.average,
                    model.minimum,
                    model.maximum,
                    model.coverage,
                )
                .join(Sensor, Sensor.id == model.sensor_id)
                .where(
                    common_filter,
                    model.period_start >= date_from,
                    model.period_start < date_to,
                )
                .order_by(model.period_start)
            )
        ).all()
        result.extend(
            {
                "measured_at": row.period_start,
                "value": row.average,
                "minimum": row.minimum,
                "maximum": row.maximum,
                "coverage": row.coverage,
                "resolution": resolution,
            }
            for row in rows
        )
    priority = {"raw": 4, "hourly": 3, "daypart": 2, "daily": 1}
    by_time: dict[datetime, dict[str, Any]] = {}
    for row in result:
        current = by_time.get(row["measured_at"])
        if current is None or priority[row["resolution"]] > priority[current["resolution"]]:
            by_time[row["measured_at"]] = row
    return sorted(by_time.values(), key=lambda row: row["measured_at"])


async def search_stations(
    session: AsyncSession,
    *,
    query: str | None,
    pollutant: str | None,
    west: float | None,
    south: float | None,
    east: float | None,
    north: float | None,
    limit: int,
) -> list[Station]:
    statement = select(Station).where(Station.active.is_(True))
    if query:
        pattern = f"%{query.strip()}%"
        statement = statement.where(
            or_(
                Station.name.ilike(pattern),
                Station.city.ilike(pattern),
                Station.address.ilike(pattern),
            )
        )
    if pollutant:
        statement = statement.join(Sensor).where(
            Sensor.active.is_(True), Sensor.pollutant == pollutant
        )
    if None not in (west, south, east, north):
        statement = statement.where(
            Station.longitude.between(west, east), Station.latitude.between(south, north)
        )
    statement = statement.order_by(Station.name).limit(min(limit, 500))
    return list((await session.scalars(statement)).unique().all())
