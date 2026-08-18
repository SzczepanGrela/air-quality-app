import { lazy, Suspense, useEffect, useState } from "react";
import { api, HistoryPoint, Measurement, Station } from "./api";
import { Language, translate } from "./i18n";

const Plot = lazy(() => import("react-plotly.js"));

export function StationPanel({ station, pollutant, language }: {
  station: Station | null;
  pollutant: string;
  language: Language;
}) {
  const [latest, setLatest] = useState<Measurement[]>([]);
  const [history, setHistory] = useState<HistoryPoint[]>([]);
  const t = translate(language);
  useEffect(() => {
    if (!station) return;
    const to = new Date();
    const from = new Date(to.getTime() - 7 * 24 * 60 * 60 * 1000);
    void Promise.all([api.latest(station.id), api.history(station.id, pollutant, from, to)]).then(
      ([measurements, points]) => {
        setLatest(measurements);
        setHistory(points);
      },
    );
  }, [station, pollutant]);
  if (!station) return <aside className="station-panel empty">{t.selectStation}</aside>;
  const current = latest.find((item) => item.pollutant === pollutant);
  return (
    <aside className="station-panel">
      <p className="eyebrow">{t.measured}</p>
      <h2>{station.name}</h2>
      <p>{[station.city, station.address].filter(Boolean).join(" · ")}</p>
      {current ? (
        <div className="current-reading">
          <strong>{current.value.toFixed(1)}</strong> {current.unit}
          {current.stale && <span className="stale">{t.stale}</span>}
          <small>{new Date(current.measured_at).toLocaleString(language)}</small>
        </div>
      ) : <p>{t.noData}</p>}
      {history.length > 0 && (
        <Suspense fallback={<p>{t.loading}</p>}>
          <Plot
            data={[{
              x: history.map((point) => point.measured_at),
              y: history.map((point) => point.value),
              type: "scatter",
              mode: "lines+markers",
              line: { color: "#5eead4", width: 2 },
              marker: { size: 4 },
              name: pollutant,
            }]}
            layout={{
              autosize: true,
              height: 260,
              margin: { l: 42, r: 12, t: 16, b: 42 },
              paper_bgcolor: "transparent",
              plot_bgcolor: "transparent",
              font: { color: "currentColor" },
              xaxis: { gridcolor: "rgba(148,163,184,.15)" },
              yaxis: { gridcolor: "rgba(148,163,184,.15)" },
            }}
            config={{ displayModeBar: false, responsive: true }}
            useResizeHandler
            className="plot"
          />
        </Suspense>
      )}
    </aside>
  );
}

