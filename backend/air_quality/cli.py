import argparse
import asyncio
import json

from .config import get_settings
from .db import SessionFactory
from .gios import GiosClient, collect_measurements, synchronize_stations
from .retention import compact_measurements
from .training import train_pollutant


async def run(command: str, pollutant: str | None) -> None:
    settings = get_settings()
    async with SessionFactory() as session:
        if command == "sync-stations":
            async with GiosClient(settings) as client:
                result = await synchronize_stations(session, client)
        elif command == "collect":
            async with GiosClient(settings) as client:
                result = await collect_measurements(session, client)
        elif command == "compact":
            result = await compact_measurements(session)
        elif command == "train" and pollutant:
            result = {"trained": await train_pollutant(session, pollutant)}
        else:
            raise ValueError("Pollutant is required for training")
    print(json.dumps(result.__dict__ if hasattr(result, "__dict__") else result))


def main() -> None:
    parser = argparse.ArgumentParser(description="Air Quality App maintenance commands")
    parser.add_argument("command", choices=["sync-stations", "collect", "compact", "train"])
    parser.add_argument("--pollutant", choices=["PM2.5", "PM10", "NO2", "O3", "SO2", "CO"])
    arguments = parser.parse_args()
    asyncio.run(run(arguments.command, arguments.pollutant))


if __name__ == "__main__":
    main()

