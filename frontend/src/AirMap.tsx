import { useMemo, useState } from "react";
import { CircleMarker, MapContainer, Popup, TileLayer, useMapEvents } from "react-leaflet";
import "leaflet/dist/leaflet.css";
import { api, Estimate, Station } from "./api";
import { Language, translate } from "./i18n";

type Props = {
  pollutant: string;
  language: Language;
  stations: Station[];
  onStation: (station: Station) => void;
};

function ClickEstimate({ pollutant, language }: { pollutant: string; language: Language }) {
  const [estimate, setEstimate] = useState<Estimate | null>(null);
  const [position, setPosition] = useState<[number, number] | null>(null);
  const t = translate(language);
  useMapEvents({
    click: async (event) => {
      setPosition([event.latlng.lat, event.latlng.lng]);
      setEstimate(await api.estimate(pollutant, event.latlng.lat, event.latlng.lng));
    },
  });
  if (!position) return null;
  return (
    <CircleMarker center={position} radius={7} pathOptions={{ color: "#fff", fillColor: "#111" }}>
      {estimate && (
        <Popup>
          <strong>{t.estimated}</strong>
          <div className="estimate-value">
            {estimate.value?.toFixed(1) ?? "—"} {estimate.unit}
          </div>
          <small>
            {t.confidence}: {Math.round(estimate.confidence * 100)}% · {t.sensors}: {estimate.sensors_used}
            {estimate.nearest_sensor_km !== null &&
              ` · ${t.nearest}: ${estimate.nearest_sensor_km.toFixed(1)} km`}
          </small>
        </Popup>
      )}
    </CircleMarker>
  );
}

export function AirMap({ pollutant, language, stations, onStation }: Props) {
  const tileUrl = useMemo(
    () => `/api/v1/map/tiles/${encodeURIComponent(pollutant)}/{z}/{x}/{y}.webp`,
    [pollutant],
  );
  return (
    <MapContainer center={[52.05, 19.2]} zoom={6} minZoom={5} maxZoom={13} className="map">
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      <TileLayer key={tileUrl} url={tileUrl} opacity={0.85} zIndex={300} />
      {stations.map((station) => (
        <CircleMarker
          key={station.id}
          center={[station.latitude, station.longitude]}
          radius={5}
          pathOptions={{ color: "#f8fafc", weight: 1, fillColor: "#131b2b", fillOpacity: 0.95 }}
          eventHandlers={{ click: () => onStation(station) }}
        >
          <Popup>{station.name}</Popup>
        </CircleMarker>
      ))}
      <ClickEstimate pollutant={pollutant} language={language} />
    </MapContainer>
  );
}
