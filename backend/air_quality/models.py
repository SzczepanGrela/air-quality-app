import enum
from datetime import date, datetime
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class ModelStatus(enum.StrEnum):
    candidate = "candidate"
    active = "active"
    rejected = "rejected"
    archived = "archived"


class Station(Base):
    __tablename__ = "stations"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    city: Mapped[str | None] = mapped_column(String(160), index=True)
    address: Mapped[str | None] = mapped_column(String(255))
    voivodeship: Mapped[str | None] = mapped_column(String(100), index=True)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    location: Mapped[Any] = mapped_column(
        Geometry("POINT", srid=4326, spatial_index=False), nullable=False
    )
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    source: Mapped[str] = mapped_column(String(32), default="GIOS", nullable=False)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    sensors: Mapped[list["Sensor"]] = relationship(back_populates="station")

    __table_args__ = (Index("ix_stations_location_gist", "location", postgresql_using="gist"),)


class Sensor(Base):
    __tablename__ = "sensors"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    source_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    station_id: Mapped[int] = mapped_column(ForeignKey("stations.id"), index=True)
    pollutant: Mapped[str] = mapped_column(String(16), index=True)
    formula: Mapped[str | None] = mapped_column(String(32))
    source_unit: Mapped[str | None] = mapped_column(String(32))
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    station: Mapped[Station] = relationship(back_populates="sensors")


class MeasurementRaw(Base):
    __tablename__ = "measurements_raw"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    sensor_id: Mapped[int] = mapped_column(ForeignKey("sensors.id"), index=True)
    pollutant: Mapped[str] = mapped_column(String(16), index=True)
    value: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str] = mapped_column(String(16), nullable=False)
    measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    valid: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    source_payload: Mapped[dict[str, Any] | None] = mapped_column(JSON)

    __table_args__ = (
        UniqueConstraint("sensor_id", "pollutant", "measured_at", name="uq_raw_measurement"),
        Index("ix_raw_pollutant_time", "pollutant", "measured_at"),
        Index("ix_raw_time_brin", "measured_at", postgresql_using="brin"),
    )


class AggregateMixin:
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    sensor_id: Mapped[int] = mapped_column(ForeignKey("sensors.id"), index=True)
    pollutant: Mapped[str] = mapped_column(String(16), index=True)
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    average: Mapped[float] = mapped_column(Float, nullable=False)
    minimum: Mapped[float] = mapped_column(Float, nullable=False)
    maximum: Mapped[float] = mapped_column(Float, nullable=False)
    stddev: Mapped[float] = mapped_column(Float, default=0, nullable=False)
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False)
    expected_count: Mapped[int] = mapped_column(Integer, nullable=False)
    coverage: Mapped[float] = mapped_column(Float, nullable=False)
    first_measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class MeasurementHourly(AggregateMixin, Base):
    __tablename__ = "measurements_hourly"
    __table_args__ = (
        UniqueConstraint("sensor_id", "pollutant", "period_start", name="uq_hourly_period"),
        Index("ix_hourly_pollutant_time", "pollutant", "period_start"),
    )


class MeasurementDaypart(AggregateMixin, Base):
    __tablename__ = "measurements_daypart"
    daypart: Mapped[str] = mapped_column(String(16), nullable=False)
    __table_args__ = (
        UniqueConstraint("sensor_id", "pollutant", "period_start", name="uq_daypart_period"),
        Index("ix_daypart_pollutant_time", "pollutant", "period_start"),
    )


class MeasurementDaily(AggregateMixin, Base):
    __tablename__ = "measurements_daily"
    local_date: Mapped[date] = mapped_column(Date, nullable=False)
    __table_args__ = (
        UniqueConstraint("sensor_id", "pollutant", "local_date", name="uq_daily_period"),
        Index("ix_daily_pollutant_date", "pollutant", "local_date"),
    )


class CollectionRun(Base):
    __tablename__ = "collection_runs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(16), default="running")
    records_seen: Mapped[int] = mapped_column(Integer, default=0)
    records_created: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)


class ModelVersion(Base):
    __tablename__ = "model_versions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    pollutant: Mapped[str] = mapped_column(String(16), index=True)
    version: Mapped[str] = mapped_column(String(80), unique=True)
    status: Mapped[ModelStatus] = mapped_column(Enum(ModelStatus), default=ModelStatus.candidate)
    architecture: Mapped[dict[str, Any]] = mapped_column(JSON)
    feature_config: Mapped[dict[str, Any]] = mapped_column(JSON)
    training_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    training_to: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    training_samples: Mapped[int] = mapped_column(Integer)
    training_stations: Mapped[int] = mapped_column(Integer)
    artifact_path: Mapped[str] = mapped_column(String(500))
    git_commit: Mapped[str] = mapped_column(String(64), default="unknown")
    trained_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    activated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    metrics: Mapped[list["ModelMetric"]] = relationship(back_populates="model")


class ModelMetric(Base):
    __tablename__ = "model_metrics"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id"), index=True)
    evaluated_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    evaluated_to: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    sample_count: Mapped[int] = mapped_column(Integer)
    station_count: Mapped[int] = mapped_column(Integer)
    mae: Mapped[float] = mapped_column(Float)
    rmse: Mapped[float] = mapped_column(Float)
    bias: Mapped[float] = mapped_column(Float)
    within_tolerance: Mapped[float] = mapped_column(Float)
    category_accuracy: Mapped[float] = mapped_column(Float)
    idw_mae: Mapped[float] = mapped_column(Float)
    scope: Mapped[str] = mapped_column(String(80), default="national")

    model: Mapped[ModelVersion] = relationship(back_populates="metrics")


class EvaluationPrediction(Base):
    __tablename__ = "evaluation_predictions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    model_id: Mapped[int] = mapped_column(ForeignKey("model_versions.id"), index=True)
    station_id: Mapped[int] = mapped_column(ForeignKey("stations.id"), index=True)
    measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    actual: Mapped[float] = mapped_column(Float)
    predicted: Mapped[float] = mapped_column(Float)
    idw_predicted: Mapped[float] = mapped_column(Float)
    nearest_distance_km: Mapped[float] = mapped_column(Float)
    neighbor_count: Mapped[int] = mapped_column(Integer)
