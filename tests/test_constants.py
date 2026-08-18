from air_quality.constants import normalize_pollutant, to_canonical_unit


def test_normalizes_gios_pm25_name() -> None:
    assert normalize_pollutant("PM2,5") == "PM2.5"


def test_converts_co_milligrams_to_micrograms() -> None:
    assert to_canonical_unit("CO", 1.5, "mg/m3") == (1500.0, "µg/m³")

