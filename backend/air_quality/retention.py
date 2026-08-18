from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def compact_measurements(session: AsyncSession) -> dict[str, int]:
    """Compact one retention tier at a time while holding a transaction advisory lock."""
    if not await session.scalar(text("SELECT pg_try_advisory_xact_lock(41005)")):
        return {"skipped": 1}

    hourly = await session.execute(
        text(
            """
            INSERT INTO measurements_hourly
                (sensor_id, pollutant, period_start, period_end, average, minimum, maximum,
                 stddev, sample_count, expected_count, coverage, first_measured_at,
                 last_measured_at)
            SELECT sensor_id, pollutant, date_trunc('hour', measured_at),
                   date_trunc('hour', measured_at) + interval '1 hour',
                   avg(value), min(value), max(value), coalesce(stddev_pop(value), 0),
                   count(*), 1, 1.0, min(measured_at), max(measured_at)
              FROM measurements_raw
             WHERE measured_at < now() - interval '7 days' AND valid
             GROUP BY sensor_id, pollutant, date_trunc('hour', measured_at)
            ON CONFLICT ON CONSTRAINT uq_hourly_period DO NOTHING
            """
        )
    )
    await session.execute(
        text("DELETE FROM measurements_raw WHERE measured_at < now() - interval '7 days'")
    )

    daypart = await session.execute(
        text(
            """
            WITH source AS (
                SELECT *,
                       date_bin(
                           interval '6 hours',
                           period_start AT TIME ZONE 'Europe/Warsaw',
                           timestamp '2000-01-01 00:00:00'
                       ) AS local_start
                  FROM measurements_hourly
                 WHERE period_start < now() - interval '30 days'
            )
            INSERT INTO measurements_daypart
                (sensor_id, pollutant, period_start, period_end, daypart, average, minimum,
                 maximum, stddev, sample_count, expected_count, coverage, first_measured_at,
                 last_measured_at)
            SELECT sensor_id, pollutant, local_start AT TIME ZONE 'Europe/Warsaw',
                   (local_start + interval '6 hours') AT TIME ZONE 'Europe/Warsaw',
                   CASE extract(hour FROM local_start)
                     WHEN 0 THEN 'night' WHEN 6 THEN 'morning'
                     WHEN 12 THEN 'afternoon' ELSE 'evening' END,
                   sum(average * sample_count) / nullif(sum(sample_count), 0),
                   min(minimum), max(maximum),
                   coalesce(stddev_pop(average), 0), sum(sample_count), 6,
                   least(sum(sample_count)::float / 6.0, 1.0),
                   min(first_measured_at), max(last_measured_at)
              FROM source
             GROUP BY sensor_id, pollutant, local_start
            ON CONFLICT ON CONSTRAINT uq_daypart_period DO NOTHING
            """
        )
    )
    await session.execute(
        text("DELETE FROM measurements_hourly WHERE period_start < now() - interval '30 days'")
    )

    daily = await session.execute(
        text(
            """
            WITH source AS (
                SELECT *, (period_start AT TIME ZONE 'Europe/Warsaw')::date AS day
                  FROM measurements_daypart
                 WHERE period_start < now() - interval '365 days'
            )
            INSERT INTO measurements_daily
                (sensor_id, pollutant, period_start, period_end, local_date, average, minimum,
                 maximum, stddev, sample_count, expected_count, coverage, first_measured_at,
                 last_measured_at)
            SELECT sensor_id, pollutant, day::timestamp AT TIME ZONE 'Europe/Warsaw',
                   (day::timestamp + interval '1 day') AT TIME ZONE 'Europe/Warsaw', day,
                   sum(average * sample_count) / nullif(sum(sample_count), 0),
                   min(minimum), max(maximum), coalesce(stddev_pop(average), 0),
                   sum(sample_count), sum(expected_count),
                   least(sum(sample_count)::float / nullif(sum(expected_count), 0), 1.0),
                   min(first_measured_at), max(last_measured_at)
              FROM source
             GROUP BY sensor_id, pollutant, day
            ON CONFLICT ON CONSTRAINT uq_daily_period DO NOTHING
            """
        )
    )
    await session.execute(
        text("DELETE FROM measurements_daypart WHERE period_start < now() - interval '365 days'")
    )
    predictions = await session.execute(
        text(
            "DELETE FROM evaluation_predictions WHERE measured_at < now() - interval '90 days'"
        )
    )
    await session.commit()
    return {
        "hourly": hourly.rowcount or 0,
        "daypart": daypart.rowcount or 0,
        "daily": daily.rowcount or 0,
        "predictions_deleted": predictions.rowcount or 0,
    }

