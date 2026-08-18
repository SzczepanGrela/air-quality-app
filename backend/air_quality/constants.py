from dataclasses import dataclass


@dataclass(frozen=True)
class PollutantDefinition:
    code: str
    label: str
    canonical_unit: str


POLLUTANTS: dict[str, PollutantDefinition] = {
    "PM2.5": PollutantDefinition("PM2.5", "PM2.5", "µg/m³"),
    "PM10": PollutantDefinition("PM10", "PM10", "µg/m³"),
    "NO2": PollutantDefinition("NO2", "Nitrogen dioxide", "µg/m³"),
    "O3": PollutantDefinition("O3", "Ozone", "µg/m³"),
    "SO2": PollutantDefinition("SO2", "Sulphur dioxide", "µg/m³"),
    "CO": PollutantDefinition("CO", "Carbon monoxide", "µg/m³"),
}

ALIASES = {
    "PM2,5": "PM2.5",
    "PM2.5": "PM2.5",
    "PM10": "PM10",
    "NO2": "NO2",
    "O3": "O3",
    "SO2": "SO2",
    "CO": "CO",
}


def normalize_pollutant(value: str) -> str | None:
    return ALIASES.get(value.upper().replace(" ", ""))


def to_canonical_unit(code: str, value: float, unit: str | None) -> tuple[float, str]:
    normalized = (unit or "µg/m³").lower().replace("μ", "µ").replace("3", "³")
    if code == "CO" and normalized in {"mg/m³", "mg/m3"}:
        return value * 1000.0, "µg/m³"
    return value, POLLUTANTS[code].canonical_unit

