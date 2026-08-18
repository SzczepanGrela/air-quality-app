import { useEffect, useMemo, useState } from "react";
import { AirMap } from "./AirMap";
import { api, ModelMetric, Pollutant, Station } from "./api";
import { Language, translate } from "./i18n";
import { StationPanel } from "./StationPanel";

type View = "map" | "performance" | "methodology";
type Theme = "dark" | "light";

function stored<T extends string>(key: string, fallback: T): T {
  return (localStorage.getItem(key) as T | null) ?? fallback;
}

export default function App() {
  const [language, setLanguage] = useState<Language>(() => stored("aq-language", "en"));
  const [theme, setTheme] = useState<Theme>(() => stored("aq-theme", "dark"));
  const [view, setView] = useState<View>("map");
  const [pollutants, setPollutants] = useState<Pollutant[]>([]);
  const [pollutant, setPollutant] = useState<string>(() => stored("aq-pollutant", "PM2.5"));
  const [stations, setStations] = useState<Station[]>([]);
  const [selected, setSelected] = useState<Station | null>(null);
  const [search, setSearch] = useState("");
  const [models, setModels] = useState<ModelMetric[]>([]);
  const [error, setError] = useState<string | null>(null);
  const t = useMemo(() => translate(language), [language]);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    document.documentElement.lang = language;
    localStorage.setItem("aq-theme", theme);
    localStorage.setItem("aq-language", language);
  }, [theme, language]);
  useEffect(() => {
    localStorage.setItem("aq-pollutant", pollutant);
    void Promise.all([api.pollutants(), api.stations("", pollutant), api.models()])
      .then(([parameters, stationList, modelList]) => {
        setPollutants(parameters);
        setStations(stationList);
        setModels(modelList);
        setError(null);
      })
      .catch((reason: Error) => setError(reason.message));
  }, [pollutant]);
  useEffect(() => {
    const timer = window.setTimeout(() => {
      void api.stations(search, pollutant).then(setStations).catch((reason: Error) => setError(reason.message));
    }, 250);
    return () => window.clearTimeout(timer);
  }, [search, pollutant]);

  const chooseStation = (station: Station) => {
    setSelected(station);
    const recent = JSON.parse(localStorage.getItem("aq-recent-stations") ?? "[]") as number[];
    localStorage.setItem(
      "aq-recent-stations",
      JSON.stringify([station.id, ...recent.filter((id) => id !== station.id)].slice(0, 10)),
    );
  };

  return (
    <div className="app-shell">
      <header>
        <div>
          <p className="brand">grela.dev / air</p>
          <h1>{t.title}</h1>
          <p className="subtitle">{t.subtitle}</p>
        </div>
        <div className="preferences">
          <button onClick={() => setLanguage(language === "en" ? "pl" : "en")}>
            {language.toUpperCase()}
          </button>
          <button onClick={() => setTheme(theme === "dark" ? "light" : "dark")}>
            {theme === "dark" ? t.dark : t.light}
          </button>
        </div>
      </header>

      <nav aria-label="Primary navigation">
        {(["map", "performance", "methodology"] as View[]).map((item) => (
          <button className={view === item ? "active" : ""} onClick={() => setView(item)} key={item}>
            {item === "map" ? t.map : item === "performance" ? t.performance : t.methodology}
          </button>
        ))}
      </nav>

      {error && <div className="error" role="alert">API: {error}</div>}

      {view === "map" && (
        <main>
          <section className="toolbar">
            <label>
              <span className="sr-only">{t.search}</span>
              <input
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder={t.search}
              />
            </label>
            <div className="pollutants" role="group" aria-label="Pollutant">
              {(pollutants.length ? pollutants : [
                { code: "PM2.5", label: "PM2.5", unit: "µg/m³" },
                { code: "PM10", label: "PM10", unit: "µg/m³" },
              ]).map((item) => (
                <button
                  key={item.code}
                  className={pollutant === item.code ? "active" : ""}
                  onClick={() => setPollutant(item.code)}
                >
                  {item.code}
                </button>
              ))}
            </div>
          </section>
          {search.length >= 2 && (
            <div className="search-results">
              {stations.slice(0, 8).map((station) => (
                <button key={station.id} onClick={() => chooseStation(station)}>{station.name}</button>
              ))}
            </div>
          )}
          <section className="map-layout">
            <div className="map-card">
              <AirMap
                pollutant={pollutant}
                language={language}
                stations={stations}
                onStation={chooseStation}
              />
              <div className="map-legend">
                <span>{t.estimated}</span>
                <div className="gradient" aria-hidden="true" />
                <small>{t.source}</small>
              </div>
            </div>
            <StationPanel station={selected} pollutant={pollutant} language={language} />
          </section>
        </main>
      )}

      {view === "performance" && (
        <main className="content-page">
          <h2>{t.performance}</h2>
          <div className="metric-grid">
            {models.length === 0 && <p>{t.noData}</p>}
            {models.map((model) => (
              <article className="metric-card" key={model.version}>
                <div><strong>{model.pollutant}</strong><span className={`status ${model.status}`}>{model.status}</span></div>
                <p className="version">{model.version}</p>
                <dl>
                  <div><dt>MAE NN</dt><dd>{model.mae?.toFixed(2) ?? "—"}</dd></div>
                  <div><dt>MAE IDW</dt><dd>{model.idw_mae?.toFixed(2) ?? "—"}</dd></div>
                  <div><dt>RMSE</dt><dd>{model.rmse?.toFixed(2) ?? "—"}</dd></div>
                  <div><dt>Stations</dt><dd>{model.station_count}</dd></div>
                </dl>
              </article>
            ))}
          </div>
        </main>
      )}

      {view === "methodology" && (
        <main className="content-page prose">
          <h2>{t.methodology}</h2>
          <p>{t.methodText}</p>
          <p>{t.source}</p>
          <p>{t.privacy}</p>
        </main>
      )}
    </div>
  );
}
