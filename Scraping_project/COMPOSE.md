# Docker Compose profiles

One Compose file (`docker-compose.yml`) plus an observability overlay. The obsolete Compose `version:` key is omitted. Stage 4 stays off `core`: its image is the ML/OCR target (`ml` / `full` profiles, #144), not the lean lock.

## Profiles

| Profile | Services |
|---------|----------|
| `core` | redis, scraper (the one Stage 1 owner; one pipeline pass, then exits 0), stage2–stage3 workers, Postgres (least-privilege `scrapy_app` role) |
| `stage1-continuous` | stage1-worker only: an uncapped Scout run. Not started by `core`. Use it instead of `scraper`, not with it, or Stage 1 runs twice |
| `monitoring` | Prometheus, Grafana, redis-exporter, postgres-exporter, ops dashboard (`dashboard/serve.py` on `127.0.0.1:8080`). Redis and Postgres are on this profile too, because the exporters depend on them |
| `streaming` | Kafka (KRaft, no ZooKeeper). Postgres is also on `core` |
| `schema-registry` | Confluent Schema Registry (`confluentinc/cp-schema-registry:7.7.1` on `127.0.0.1:8081`). Optional example for scraped-item contracts. Not started by `start.py`. Needs `streaming` so `kafka` is up. The in-process stub does not call it |
| `ml`, `full` | `stage4-worker` only (torch / OCR image). Redis is on these profiles too so the worker can start |
| `observability` | Loki, Jaeger, OpenTelemetry collector in `docker-compose.observability.yml`. Prometheus, Grafana, and StatsD in that file have no profile and start on a bare `up` |
| `search` | OpenSearch on `127.0.0.1:9200` for the gold-summary index (#687). The exporter stays off until `SEARCH_EXPORT_ENABLED=1` or `--enable` |
| `observability` | Loki, Jaeger, OpenTelemetry collector in `docker-compose.observability.yml` |
| `backup` | MinIO only (#706). S3 API on `127.0.0.1:9000`, console on `127.0.0.1:9001`. Not started by core, `python start.py`, or `make docker-up` |

All services share `scraper-network`. The overlay is not a second copy of those services inside `docker-compose.yml`.

Redis is `REDIS_HOST` / `REDIS_PORT` / `REDIS_PASSWORD` / `REDIS_DB`. Do not set `REDIS_URL`.

## One command (core + monitoring)

```bash
cd Scraping_project
cp .env.example .env   # then set real passwords before sharing the host
docker compose --profile core --profile monitoring up -d
```

`python start.py` and `make docker-up` enable the same two profiles (`COMPOSE_PROFILES`, default `core,monitoring`). They do not start Stage 4, Kafka, Schema Registry, or the OTEL overlay.

## Validate config (no containers)

```bash
cd Scraping_project
GRAFANA_ADMIN_PASSWORD=dev DB_PASSWORD=dev POSTGRES_PASSWORD=dev APP_DB_PASSWORD=dev \
  docker compose --profile core --profile monitoring config
```

The rendered config includes the dashboard service and published port 8080, and does not include `stage4-worker`.

## Ops dashboard

The monitoring profile publishes the dashboard on loopback port 8080. `dashboard/serve.py` listens on all container interfaces (`--host 0.0.0.0`) because its default bind is loopback-only (#735).

```bash
docker compose --profile monitoring up -d --no-deps dashboard
curl -sf -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8080/
```

## Optional profiles

```bash
# Kafka. In-network bootstrap is kafka:9092. Host clients use localhost:9092.
docker compose --profile core --profile streaming up -d

# Schema Registry example (#654). Scraped items still publish schema id 1
# (subject scraped-items-value) without this process. Unknown ids are rejected.
docker compose --profile streaming --profile schema-registry up -d schema-registry

# Packaged Prometheus + Grafana + StatsD (no app stack). Loopback 9095 / 3001.
docker compose -f docker-compose.observability.yml up -d

# Loki / Jaeger / OTEL (overlay). Do not expect these from docker-compose.yml alone.
# The command also starts the pack containers (different host ports).
docker compose -f docker-compose.yml -f docker-compose.observability.yml \
  --profile core --profile monitoring --profile observability up -d

# Stage 4 (ML + OCR image). Not started by core.
docker compose --profile ml up -d stage4-worker

# OpenSearch only. Does not export summaries (that script stays off).
docker compose --profile search up -d opensearch
# MinIO for off-box backups (#706). Does not start the pipeline.
# Credentials and restore: scripts/README.md and .env.example.
docker compose --profile backup up -d minio
```

## Secrets

`.env.example` documents every variable Compose interpolates. Postgres superuser, app role and Grafana admin passwords come from the environment. Local-dev fallbacks remain in the YAML (`POSTGRES_PASSWORD`, `APP_DB_PASSWORD`, `GRAFANA_ADMIN_PASSWORD`) so a checkout still renders; override them before exposing the host. There is no literal `POSTGRES_PASSWORD=postgres` assignment.

## Ports

| Service | Host bind |
|---------|-----------|
| Redis | `127.0.0.1:6379` |
| Ops dashboard | `127.0.0.1:8080` |
| Prometheus | `127.0.0.1:9090` |
| Grafana | `127.0.0.1:3000` |
| Postgres | 5432 |
| Kafka | `127.0.0.1:9092` |
| Schema Registry | `127.0.0.1:8081` |
| MinIO S3 (`backup` profile) | `127.0.0.1:9000` |
| MinIO console (`backup` profile) | `127.0.0.1:9001` |
| Loki | 3100 |
| Jaeger UI | 16686 |
| OTLP gRPC/HTTP | 4317 / 4318 |
| Pack Prometheus | `127.0.0.1:9095` |
| Pack Grafana | `127.0.0.1:3001` |
| Pack StatsD metrics / UDP | `127.0.0.1:9102` / `127.0.0.1:9125` |

## Reaching Grafana and Prometheus remotely (#202)

Grafana (3000) and Prometheus (9090) publish on loopback only, so the network cannot reach them. On a shared host, forward the ports from your own machine:

```bash
ssh -N -L 3000:127.0.0.1:3000 -L 9090:127.0.0.1:9090 -L 8080:127.0.0.1:8080 <user>@<host>
```

Then open http://localhost:3000 (Grafana: user `admin`, password from `GRAFANA_ADMIN_PASSWORD` in `.env`), http://localhost:9090 (Prometheus) and http://localhost:8080 (Control Center). The Control Center's Grafana link opens `localhost:3000` in your browser, so keep the 3000 forward even when you only use the dashboard.

Keep `127.0.0.1` on these entries. Do not change them to `0.0.0.0` or drop the prefix on a shared host. The Grafana `admin` default is for local development only, so set `GRAFANA_ADMIN_PASSWORD` in `.env` first. A dev machine that needs LAN access should override the ports in a local compose file that is not committed, with a warning comment there.
