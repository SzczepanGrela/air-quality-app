import asyncio
import logging
import shutil
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text

from .config import get_settings
from .constants import POLLUTANTS
from .db import SessionFactory
from .gios import GiosClient, collect_measurements, synchronize_stations
from .models import CollectionRun, Sensor
from .retention import compact_measurements
from .training import train_pollutant

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)
settings = get_settings()


async def recorded_run(kind: str, operation: object) -> None:
    async with SessionFactory() as session:
        acquired = await session.scalar(
            text("SELECT pg_try_advisory_lock(hashtext(:kind))"), {"kind": kind}
        )
        if not acquired:
            logger.info("Skipping overlapping %s run", kind)
            return
        run = CollectionRun(kind=kind)
        session.add(run)
        await session.commit()
        try:
            result = await operation(session)  # type: ignore[operator]
            run.status = "success"
            if isinstance(result, dict):
                run.records_created = sum(int(value) for value in result.values())
            else:
                run.records_seen = getattr(result, "seen", 0)
                run.records_created = getattr(result, "created", 0)
        except Exception as exc:
            logger.exception("%s failed", kind)
            run.status = "failed"
            run.error = str(exc)[:4000]
        finally:
            run.finished_at = datetime.now(UTC)
            await session.commit()
            await session.execute(
                text("SELECT pg_advisory_unlock(hashtext(:kind))"), {"kind": kind}
            )


async def sync_operation(session: object) -> object:
    async with GiosClient(settings) as client:
        return await synchronize_stations(session, client)  # type: ignore[arg-type]


async def collection_operation(session: object) -> object:
    async with GiosClient(settings) as client:
        stats = await collect_measurements(session, client)  # type: ignore[arg-type]
    if stats.created:
        shutil.rmtree(settings.tile_cache_dir, ignore_errors=True)
    return stats


async def retention_operation(session: object) -> dict[str, int]:
    return await compact_measurements(session)  # type: ignore[arg-type]


async def training_operation(session: object) -> dict[str, int]:
    trained = 0
    for pollutant in POLLUTANTS:
        trained += int(await train_pollutant(session, pollutant))  # type: ignore[arg-type]
        await asyncio.sleep(1)
    if trained:
        shutil.rmtree(settings.tile_cache_dir, ignore_errors=True)
    return {"trained": trained}


async def run_forever() -> None:
    async with SessionFactory() as session:
        sensor_count = await session.scalar(select(func.count()).select_from(Sensor))
    if not sensor_count:
        await recorded_run("station_sync", sync_operation)

    now = datetime.now(UTC)
    next_station_sync = now
    next_collection = now
    next_retention = now.replace(hour=0, minute=30, second=0, microsecond=0)
    if next_retention <= now:
        next_retention += timedelta(days=1)
    days_until_sunday = (6 - now.weekday()) % 7
    next_training = (now + timedelta(days=days_until_sunday)).replace(
        hour=2, minute=30, second=0, microsecond=0
    )
    if next_training <= now:
        next_training += timedelta(days=7)

    while True:
        now = datetime.now(UTC)
        if now >= next_station_sync:
            await recorded_run("station_sync", sync_operation)
            next_station_sync = now + timedelta(seconds=settings.station_sync_interval_seconds)
        if now >= next_collection:
            await recorded_run("measurement_collection", collection_operation)
            next_collection = now + timedelta(seconds=settings.collection_interval_seconds)
        if now >= next_retention:
            await recorded_run("retention", retention_operation)
            next_retention += timedelta(days=1)
        if now >= next_training:
            await recorded_run("training", training_operation)
            next_training += timedelta(days=7)
        await asyncio.sleep(30)


def main() -> None:
    asyncio.run(run_forever())


if __name__ == "__main__":
    main()
