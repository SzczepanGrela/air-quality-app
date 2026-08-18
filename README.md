# Air Quality App

Air Quality App is a bilingual web dashboard for current and historical air-quality data in
Poland. It collects official measurements from the Chief Inspectorate of Environmental
Protection (GIOŚ), keeps a progressively compacted local history, and estimates pollutant
concentrations between monitoring stations.

The application was rebuilt from the original Tkinter project. The preserved desktop source is
available from the `archive/tkinter-desktop` branch and the immutable `desktop-v1` tag.

## Features

- PM2.5, PM10, NO₂, O₃, SO₂, and CO measurements from all active GIOŚ stations.
- A 15-minute collector that stores only genuinely new source measurements.
- Station search, current readings, Plotly history charts, and explicit stale-data indicators.
- A Leaflet map with real station markers and a shaded estimated surface across Poland.
- Independent IDW interpolation and a small residual neural network for each pollutant.
- CPU-only weekly training with spatial/time holdouts and automatic rejection of models that do
  not beat their IDW baseline.
- Public per-pollutant MAE, RMSE, bias, category accuracy, and IDW comparison.
- English and Polish UI, dark mode by default, and browser-only personalization without accounts.

Estimated map values are not direct measurements. Confidence decreases when nearby observations
are sparse, distant, or old. A neural network is used only after it improves MAE on unseen stations
and later measurements; otherwise the application keeps using IDW.

## Architecture

```text
GIOŚ API -> background worker -> PostgreSQL/PostGIS
                                  |-> FastAPI -> React/Leaflet/Plotly
                                  |-> retention compaction
                                  `-> weekly PyTorch training (CPU)
```

Production consists of `airquality-frontend`, `airquality-api`, `airquality-worker`, and
`airquality-db` on the isolated `airquality-network`. Nginx Proxy Manager and Cloudflare expose
only the frontend at `air.grela.dev`; PostgreSQL and the worker have no host ports.

## Data retention

| Age | Resolution |
| --- | --- |
| 0–7 days | source/raw readings |
| 8–30 days | hourly aggregates |
| 31–365 days | night, morning, afternoon, and evening aggregates |
| over one year | daily aggregates |

Aggregates retain average, minimum, maximum, standard deviation, sample count, time range, and
coverage. All instants are stored in UTC; calendar aggregation uses `Europe/Warsaw` and handles
daylight-saving changes.

## Local development

Requirements: Python 3.12, Node.js 22, Docker, and Docker Compose.

```bash
cp .env.example .env
# Replace every `change-me` password in .env.
docker compose -f infra/docker-compose.prod.yml up -d airquality-db
python -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
alembic upgrade head
uvicorn air_quality.main:app --reload
```

In another terminal:

```bash
cd frontend
npm install
npm run dev
```

Start collection with:

```bash
python -m air_quality.worker
```

The frontend is available at `http://localhost:5173`; development API documentation is at
`http://localhost:8000/api/docs`.

To run the complete containerized stack for local acceptance testing:

```bash
docker compose \
  -f infra/docker-compose.prod.yml \
  -f infra/docker-compose.local.yml \
  up -d
```

Open `http://localhost:8083`. Only the frontend reverse proxy is bound to localhost; the API and
database remain isolated inside the Docker network.

## Verification

```bash
ruff check backend tests
pytest
cd frontend && npm run lint && npm run test && npm run build
docker compose -f infra/docker-compose.prod.yml build
```

## Deployment

Production deployment follows the shared grela.dev zero-trust standard:

1. GitHub Actions authenticates to Tailscale with OIDC via `tailscale/github-action@v4`.
2. Tailscale SSH calls `/home/airquality-app/deploy-launcher.sh` on port `2137`.
3. The launcher updates `main` and executes `infra/deploy.sh`.
4. The deploy script builds images, runs Alembic migrations, starts services, checks readiness,
   connects Nginx Proxy Manager to `airquality-network`, and prunes unused images.

Required GitHub secrets are `TS_CLIENT_ID`, `TS_AUDIENCE`, `SSH_PRIVATE_KEY`, `SSH_HOST`,
`SSH_PORT`, and `SSH_USER`. The OIDC subject must use the final repository name:

```text
repo:SzczepanGrela/air-quality-app:ref:refs/heads/main
```

Use the existing `grela.dev wildcard (CF Origin)` certificate in Nginx Proxy Manager with Force
SSL, HTTP/2, and HSTS. The Cloudflare `air.grela.dev` record must remain proxied (orange cloud).

## Operational warning

At the owner's request, this deployment does **not** create database backups. Docker volumes
survive container replacement but do not protect against VPS loss, disk failure, a destructive
migration, or operator error. Losing the PostgreSQL volume permanently loses the collected history.

## Data source and license

Measurements and station metadata come from the public GIOŚ air-quality API. OpenStreetMap tiles
are shown with the required contributor attribution. Application source code is licensed under the
[MIT License](LICENSE).
