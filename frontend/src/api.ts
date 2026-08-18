export type Pollutant = { code: string; label: string; unit: string };
export type Station = {
  id: number;
  name: string;
  city: string | null;
  address: string | null;
  voivodeship: string | null;
  latitude: number;
  longitude: number;
  active: boolean;
};
export type Measurement = {
  pollutant: string;
  value: number;
  unit: string;
  measured_at: string;
  source: string;
  stale: boolean;
};
export type HistoryPoint = {
  measured_at: string;
  value: number;
  minimum: number | null;
  maximum: number | null;
  coverage: number;
  resolution: string;
};
export type Estimate = {
  pollutant: string;
  latitude: number;
  longitude: number;
  value: number | null;
  unit: string;
  method: "idw" | "idw_nn" | null;
  model_version: string | null;
  confidence: number;
  nearest_sensor_km: number | null;
  sensors_used: number;
  measured_at: string | null;
};
export type ModelMetric = {
  pollutant: string;
  version: string;
  status: string;
  trained_at: string;
  sample_count: number;
  station_count: number;
  mae: number | null;
  rmse: number | null;
  bias: number | null;
  within_tolerance: number | null;
  category_accuracy: number | null;
  idw_mae: number | null;
};

async function request<T>(path: string): Promise<T> {
  const response = await fetch(path, { headers: { Accept: "application/json" } });
  if (!response.ok) throw new Error(`${response.status}: ${await response.text()}`);
  return response.json() as Promise<T>;
}

export const api = {
  pollutants: () => request<Pollutant[]>("/api/v1/pollutants"),
  stations: (query = "", pollutant = "") => {
    const params = new URLSearchParams({ limit: "500" });
    if (query.length >= 2) params.set("q", query);
    if (pollutant) params.set("pollutant", pollutant);
    return request<Station[]>(`/api/v1/stations?${params}`);
  },
  latest: (stationId: number) =>
    request<Measurement[]>(`/api/v1/stations/${stationId}/latest`),
  history: (stationId: number, pollutant: string, from: Date, to: Date) => {
    const params = new URLSearchParams({
      pollutant,
      from: from.toISOString(),
      to: to.toISOString(),
    });
    return request<HistoryPoint[]>(`/api/v1/stations/${stationId}/history?${params}`);
  },
  estimate: (pollutant: string, lat: number, lon: number) =>
    request<Estimate>(
      `/api/v1/map/estimate?${new URLSearchParams({ pollutant, lat: `${lat}`, lon: `${lon}` })}`,
    ),
  models: () => request<ModelMetric[]>("/api/v1/models/metrics"),
};

