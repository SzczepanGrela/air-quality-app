from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class PollutantOut(BaseModel):
    code: str
    label: str
    unit: str


class StationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    city: str | None
    address: str | None
    voivodeship: str | None
    latitude: float
    longitude: float
    active: bool


class MeasurementOut(BaseModel):
    pollutant: str
    value: float
    unit: str
    measured_at: datetime
    source: str = "GIOS"
    stale: bool


class HistoryPoint(BaseModel):
    measured_at: datetime
    value: float
    minimum: float | None = None
    maximum: float | None = None
    coverage: float = Field(ge=0, le=1)
    resolution: str


class EstimateOut(BaseModel):
    pollutant: str
    latitude: float
    longitude: float
    value: float | None
    unit: str
    method: str | None
    model_version: str | None
    confidence: float = Field(ge=0, le=1)
    nearest_sensor_km: float | None
    sensors_used: int
    measured_at: datetime | None


class ModelMetricOut(BaseModel):
    pollutant: str
    version: str
    status: str
    trained_at: datetime
    sample_count: int
    station_count: int
    mae: float | None
    rmse: float | None
    bias: float | None
    within_tolerance: float | None
    category_accuracy: float | None
    idw_mae: float | None

