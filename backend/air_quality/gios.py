import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from dateutil import parser as date_parser
from geoalchemy2.elements import WKTElement
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from .config import Settings
from .constants import normalize_pollutant, to_canonical_unit
from .models import MeasurementRaw, Sensor, Station

WARSAW = ZoneInfo("Europe/Warsaw")


@dataclass(frozen=True)
class CollectionStats:
    seen: int = 0
    created: int = 0


def parse_gios_datetime(value: str) -> datetime:
    parsed = date_parser.parse(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=WARSAW)
    return parsed.astimezone(UTC)


class GiosClient:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.client = httpx.AsyncClient(
            base_url=settings.gios_base_url,
            timeout=settings.request_timeout_seconds,
            headers={"User-Agent": "air-quality-app/0.1 (+https://air.grela.dev)"},
        )

    async def __aenter__(self) -> "GiosClient":
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.client.aclose()

    async def _get(self, path: str, params: dict[str, int] | None = None) -> Any:
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                response = await self.client.get(path, params=params)
                response.raise_for_status()
                return response.json()
            except (httpx.TimeoutException, httpx.HTTPStatusError) as exc:
                last_error = exc
                if isinstance(exc, httpx.HTTPStatusError):
                    status = exc.response.status_code
                    if status != 429 and status < 500:
                        raise
                if attempt < 2:
                    await asyncio.sleep(2**attempt)
        assert last_error is not None
        raise last_error

    async def _paginated(self, path: str, key: str) -> list[dict[str, Any]]:
        output: list[dict[str, Any]] = []
        page = 0
        while True:
            result = await self._get(path, {"page": page, "size": 500})
            if isinstance(result, list):
                return result
            output.extend(result.get(key, []))
            total_pages = int(result.get("totalPages", 1))
            page += 1
            if page >= total_pages:
                return output

    async def stations(self) -> list[dict[str, Any]]:
        return await self._paginated("/station/findAll", "Lista stacji pomiarowych")

    async def sensors(self, station_id: int) -> list[dict[str, Any]]:
        return await self._paginated(
            f"/station/sensors/{station_id}",
            "Lista stanowisk pomiarowych dla podanej stacji",
        )

    async def measurements(self, sensor_id: int) -> dict[str, Any]:
        try:
            result = await self._get(f"/data/getData/{sensor_id}", {"page": 0, "size": 100})
        except httpx.HTTPStatusError as exc:
            # GIOŚ retains sensors in the catalogue even when no current series is published.
            # The endpoint reports those as 400; retrying cannot turn them into transient data.
            if exc.response.status_code == 400:
                return {}
            raise
        return result if isinstance(result, dict) else {}


def _station_fields(item: dict[str, Any]) -> dict[str, Any] | None:
    try:
        station_id = int(item.get("id", item.get("Identyfikator stacji")))
        latitude = float(item.get("gegrLat", item.get("WGS84 φ N")))
        longitude = float(item.get("gegrLon", item.get("WGS84 λ E")))
    except (TypeError, ValueError):
        return None
    city_data = item.get("city") or {}
    commune = city_data.get("commune") or {}
    city = city_data.get("name") or item.get("Nazwa miasta")
    return {
        "id": station_id,
        "source_id": str(station_id),
        "name": item.get("stationName") or item.get("Nazwa stacji") or f"GIOŚ {station_id}",
        "city": city,
        "address": item.get("addressStreet") or item.get("Ulica") or item.get("Adres"),
        "voivodeship": commune.get("provinceName") or item.get("Województwo"),
        "latitude": latitude,
        "longitude": longitude,
        "location": WKTElement(f"POINT({longitude} {latitude})", srid=4326),
        "active": True,
        "source": "GIOS",
        "synced_at": datetime.now(UTC),
    }


def _sensor_fields(item: dict[str, Any], station_id: int) -> dict[str, Any] | None:
    parameter = item.get("param") or {}
    raw_code = (
        parameter.get("paramFormula")
        or parameter.get("paramCode")
        or item.get("Wskaźnik - wzór")
        or item.get("Wskaźnik - kod")
        or item.get("Wskaźnik")
    )
    pollutant = normalize_pollutant(str(raw_code or ""))
    if not pollutant:
        return None
    try:
        sensor_id = int(item.get("id", item.get("Identyfikator stanowiska")))
    except (TypeError, ValueError):
        return None
    return {
        "id": sensor_id,
        "source_id": str(sensor_id),
        "station_id": station_id,
        "pollutant": pollutant,
        "formula": str(raw_code),
        "source_unit": None,
        "active": True,
        "synced_at": datetime.now(UTC),
    }


async def synchronize_stations(session: AsyncSession, client: GiosClient) -> CollectionStats:
    items = await client.stations()
    station_rows = [row for item in items if (row := _station_fields(item))]
    current_station_ids = [row["id"] for row in station_rows]
    if current_station_ids:
        await session.execute(
            update(Station).where(Station.id.not_in(current_station_ids)).values(active=False)
        )
    if station_rows:
        statement = insert(Station).values(station_rows)
        statement = statement.on_conflict_do_update(
            index_elements=[Station.source_id],
            set_={key: statement.excluded[key] for key in station_rows[0] if key != "id"},
        )
        await session.execute(statement)

    sensor_rows: list[dict[str, Any]] = []
    semaphore = asyncio.Semaphore(client.settings.request_concurrency)

    async def fetch(station_id: int) -> list[dict[str, Any]]:
        async with semaphore:
            return await client.sensors(station_id)

    sensor_payloads = await asyncio.gather(
        *(fetch(row["id"]) for row in station_rows), return_exceptions=True
    )
    for station, payload in zip(station_rows, sensor_payloads, strict=True):
        if isinstance(payload, BaseException):
            continue
        # Deactivate only after a complete response for this station. A transient API failure must
        # leave the last known sensor catalogue usable.
        await session.execute(
            update(Sensor).where(Sensor.station_id == station["id"]).values(active=False)
        )
        sensor_rows.extend(
            row for item in payload if (row := _sensor_fields(item, station["id"])) is not None
        )
    if sensor_rows:
        statement = insert(Sensor).values(sensor_rows)
        statement = statement.on_conflict_do_update(
            index_elements=[Sensor.source_id],
            set_={key: statement.excluded[key] for key in sensor_rows[0] if key != "id"},
        )
        await session.execute(statement)
    await session.commit()
    return CollectionStats(seen=len(items), created=len(station_rows))


async def collect_measurements(session: AsyncSession, client: GiosClient) -> CollectionStats:
    sensors = list((await session.scalars(select(Sensor).where(Sensor.active.is_(True)))).all())
    semaphore = asyncio.Semaphore(client.settings.request_concurrency)

    async def fetch(sensor: Sensor) -> tuple[Sensor, dict[str, Any] | BaseException]:
        async with semaphore:
            try:
                return sensor, await client.measurements(sensor.id)
            except Exception as exc:  # a single failed sensor must not abort the batch
                return sensor, exc

    latest_by_sensor = dict(
        (
            await session.execute(
                select(MeasurementRaw.sensor_id, func.max(MeasurementRaw.measured_at)).group_by(
                    MeasurementRaw.sensor_id
                )
            )
        ).all()
    )
    payloads = await asyncio.gather(*(fetch(sensor) for sensor in sensors))
    rows: list[dict[str, Any]] = []
    seen = 0
    for sensor, payload in payloads:
        if isinstance(payload, BaseException):
            continue
        unit = payload.get("unit") or payload.get("Jednostka") or sensor.source_unit
        values = payload.get("values") or payload.get("Lista danych pomiarowych") or []
        parsed_rows: list[dict[str, Any]] = []
        for item in values:
            seen += 1
            raw_value = item.get("value", item.get("Wartość"))
            raw_date = item.get("date", item.get("Data"))
            if raw_value is None or not raw_date:
                continue
            try:
                value, canonical_unit = to_canonical_unit(sensor.pollutant, float(raw_value), unit)
                measured_at = parse_gios_datetime(str(raw_date))
            except (TypeError, ValueError, OverflowError):
                continue
            if not (-1_000_000 < value < 1_000_000):
                continue
            parsed_rows.append(
                {
                    "sensor_id": sensor.id,
                    "pollutant": sensor.pollutant,
                    "value": value,
                    "unit": canonical_unit,
                    "measured_at": measured_at,
                    "source_payload": item,
                }
            )
        parsed_rows.sort(key=lambda row: row["measured_at"])
        last_stored = latest_by_sensor.get(sensor.id)
        if last_stored is None and parsed_rows:
            # The project intentionally starts its history at deployment rather than importing
            # the preceding three days returned by the current-data endpoint.
            rows.append(parsed_rows[-1])
        elif last_stored is not None:
            rows.extend(row for row in parsed_rows if row["measured_at"] > last_stored)
    created = 0
    if rows:
        statement = insert(MeasurementRaw).values(rows).on_conflict_do_nothing(
            constraint="uq_raw_measurement"
        )
        result = await session.execute(statement)
        created = result.rowcount or 0
        await session.commit()
    return CollectionStats(seen=seen, created=created)
