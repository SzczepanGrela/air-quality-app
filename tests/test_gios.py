from datetime import UTC

import httpx
import pytest
from air_quality.config import Settings
from air_quality.gios import GiosClient, _sensor_fields, _station_fields, parse_gios_datetime


def test_naive_gios_time_is_interpreted_in_warsaw() -> None:
    winter = parse_gios_datetime("2025-01-15 12:00:00")
    summer = parse_gios_datetime("2025-07-15 12:00:00")
    assert winter.tzinfo == UTC and winter.hour == 11
    assert summer.tzinfo == UTC and summer.hour == 10


def test_parses_current_gios_v1_station_shape() -> None:
    row = _station_fields(
        {
            "Identyfikator stacji": 11,
            "Nazwa stacji": "Czerniawa",
            "WGS84 φ N": "50.912475",
            "WGS84 λ E": "15.312190",
            "Nazwa miasta": "Czerniawa",
            "Województwo": "DOLNOŚLĄSKIE",
            "Ulica": "ul. Strażacka 7",
        }
    )
    assert row is not None
    assert row["id"] == 11
    assert row["address"] == "ul. Strażacka 7"


def test_parses_current_gios_v1_sensor_shape() -> None:
    row = _sensor_fields(
        {
            "Identyfikator stanowiska": 50,
            "Wskaźnik": "dwutlenek azotu",
            "Wskaźnik - wzór": "NO2",
            "Wskaźnik - kod": "NO2",
        },
        station_id=11,
    )
    assert row is not None
    assert row["pollutant"] == "NO2"


@pytest.mark.asyncio
async def test_missing_current_series_is_not_retried() -> None:
    calls = 0

    def unavailable(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(400, json={"message": "Data not found"}, request=request)

    settings = Settings(gios_base_url="https://example.test")
    client = GiosClient(settings)
    await client.client.aclose()
    client.client = httpx.AsyncClient(
        base_url=settings.gios_base_url, transport=httpx.MockTransport(unavailable)
    )
    async with client:
        result = await client.measurements(42)

    assert result == {}
    assert calls == 1
