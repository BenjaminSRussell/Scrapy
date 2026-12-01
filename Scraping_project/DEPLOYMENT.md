# Deployment Guide

Production deployment guide for the UConn Scraping Pipeline.

## Prerequisites

- Docker 20.10+
- Docker Compose 2.0+
- Kubernetes 1.24+ (for K8s deployment)
- Python 3.11+

## Quick Start with Docker Compose

Run these from `Scraping_project/`, where `docker-compose.yml` lives. Every service sits behind a profile, so a bare `docker compose up -d` starts nothing. Name the profiles you want:

```bash
# Build and start the pipeline plus monitoring
docker compose --profile core --profile monitoring up -d

# View logs
docker compose --profile core --profile monitoring logs -f

# Check service status
docker compose --profile core --profile monitoring ps

# Stop all services
docker compose --profile core --profile monitoring down
```

### Compose profiles

| Profile | Starts |
|---------|--------|
| `core` | Redis, Postgres, scraper, stage 1–3 workers (there is no separate `workers` profile) |
| `monitoring` | Prometheus, Grafana, redis-exporter, postgres-exporter, ops dashboard on `127.0.0.1:8080`. Redis and Postgres too, because the exporters read from them |
| `streaming` | Kafka (KRaft). Postgres is also on `core` |
| `ml`, `full` | stage4-worker (ML/OCR image). Redis is also on these profiles |

The Loki / Jaeger / OTEL overlay is `docker-compose.observability.yml`; see [COMPOSE.md](COMPOSE.md).

### Metrics only (existing data)

To run Prometheus and Grafana against the Redis and Postgres data already in their named volumes, without the pipeline:

```bash
docker compose --profile monitoring up -d
```

This starts `prometheus`, `grafana`, `redis-exporter`, `postgres-exporter`, `dashboard`, `redis` and `postgres`, and nothing from `core`, `streaming`, `ml` or `full`. The scraper and workers are not running, so their Prometheus targets report down until you add `--profile core`. The first start builds the dashboard image. `docker compose --profile monitoring down` keeps the named volumes unless you add `-v`.

## Kubernetes Deployment

### 1. Build and Push Image

```bash
docker build -t your-registry/uconn-scraper:latest .
docker push your-registry/uconn-scraper:latest
```

### 2. Deploy to Kubernetes

```bash
# Minimal quick-start (workers + Redis). The supported full install is the
# Helm chart: see k8s/README.md.
kubectl apply -f k8s/deployment.yaml

# Check deployment status
kubectl get pods -n uconn-scraper
kubectl get services -n uconn-scraper

# View logs
kubectl logs -f deployment/stage1-worker -n uconn-scraper
```

### 3. Scale Workers

```bash
# Scale Stage 2 workers
kubectl scale deployment stage2-worker --replicas=5 -n uconn-scraper

# Auto-scaling
kubectl autoscale deployment stage2-worker \
  --cpu-percent=70 \
  --min=2 \
  --max=10 \
  -n uconn-scraper
```

For Helm installs, Stage 2 can also scale on its queue backlog through KEDA. It is optional and off by default: see [k8s/README.md](k8s/README.md#queue-depth-autoscaling-with-keda-optional-512).

### Helm resource profiles

Stage 1–4 CPU and memory are Helm values, not the one-size guess that used to live under Performance Tuning. Every enabled Deployment, StatefulSet and Job container, including init containers, sets both `resources.requests` and `resources.limits` (cpu and memory). `helm template` fails the render when an enabled workload omits either (#1104). PVC `resources.requests.storage` is disk, not a cpu/memory limit.

Three profiles. `dev` is `k8s/helm/scraping-pipeline/values.yaml`. `small` and `prod` are overlays on top of it. CI lints and templates dev, small and prod (Stage 4 off, and again with `stage4Worker.enabled=true`).

```bash
# dev (chart defaults; Stage 4 off)
helm template scraping-pipeline k8s/helm/scraping-pipeline

# small: one replica of each stage worker, HPA off
helm template scraping-pipeline k8s/helm/scraping-pipeline \
  -f k8s/helm/scraping-pipeline/values.yaml \
  -f k8s/helm/scraping-pipeline/values-small.yaml

# prod: durability overlay plus higher worker memory for Kafka lag spikes
helm upgrade --install scraping-pipeline k8s/helm/scraping-pipeline \
  -f k8s/helm/scraping-pipeline/values.yaml \
  -f k8s/helm/scraping-pipeline/values-prod.yaml \
  -n scraping-pipeline
```

Per pod. The limit is the OOM line. The request is what the scheduler reserves. A Kafka lag spike holds a catch-up batch in the Stage 2/3 process, so prod (and small) memory limits sit above the dev 1Gi line.

| Workload | dev request | dev limit | small request | small limit | prod request | prod limit |
|---|---|---|---|---|---|---|
| scrapyApp (stage 1) | 250m / 256Mi | 1000m / 1Gi | 100m / 256Mi | 500m / 1Gi | 500m / 512Mi | 2000m / 2Gi |
| stage2Worker | 250m / 256Mi | 1000m / 1Gi | 100m / 512Mi | 1000m / 2Gi | 1000m / 2Gi | 2000m / 4Gi |
| stage3Worker | 250m / 256Mi | 1000m / 1Gi | 100m / 512Mi | 1000m / 2Gi | 500m / 1Gi | 2000m / 2Gi |
| stage4Worker | 500m / 1Gi | 2000m / 4Gi | 250m / 1Gi | 1000m / 4Gi | 1000m / 2Gi | 4000m / 8Gi |

Dev replicaCount is 3 for scrapyApp, 3 for stage2Worker, 2 for stage3Worker and 1 for stage4Worker (stage4Worker.enabled is false). Small sets replicaCount 1 and turns autoscaling off for scrapyApp, stage2Worker and stage3Worker. Prod keeps those replica counts and only replaces resources. Stage 4 stays off until its image is set (`--set stage4Worker.enabled=true`).

`namespaceQuota` in values.yaml is 8 CPU / 32Gi requests and 16 CPU / 64Gi limits. A full prod stack with monitoring plus the prod worker requests exceeds that ceiling. Raise `namespaceQuota.hard` or disable components you do not run before install. Do not set `REDIS_URL`.

Redis, Postgres, ZooKeeper, Kafka, Prometheus, Alertmanager, Grafana, the delta ingestor, the metrics exporter and the four exporters already set requests and limits in `values.yaml`. The kafka-topics Job sets both in its template. Small and prod do not change those.

### Terraform wrapper

The chart stays the install. [k8s/terraform/scraping-pipeline](k8s/terraform/scraping-pipeline/README.md) is a Terraform root module that feeds this chart the same `values.yaml` plus `values-small.yaml` or `values-prod.yaml` on a cluster you already have. It does not create a VPC, a Kubernetes cluster, or a cloud database, and it does not set `REDIS_URL`. Profile sizes stay the table above. Design: [docs/product/943-terraform-cloud-deploy.md](../docs/product/943-terraform-cloud-deploy.md) (#943).
## Cloud stub (not applied)

Helm and Compose remain the supported installs. `infra/terraform/` declares an
AWS VPC, an S3 bucket (MinIO is documented, not provisioned), and a single-node
Redis. It stores no credentials and CI does not apply it. See
[infra/README.md](../infra/README.md).

## Configuration

### Environment Variables

- `REDIS_HOST` - Redis server hostname
- `REDIS_PORT` - Redis server port (default: 6379)
- `DELTA_LAKE_PATH` - Path to Delta Lake storage. Read by both `get_delta()` (DeltaHelper) and `LakehouseManager` (including the metrics exporter); it takes precedence over config.yml `delta_lake.base_path`. Compose/k8s use `/data/delta`, which compose mounts from host `./data/delta`. Local runs without the env var use `./data/delta_lake`. `delta_lake.tenant_path_prefix` (default false; `DELTA_TENANT_PATH_PREFIX` overrides) can place that resolved root under `{path}/{tenant_id}/`. It does not move existing tables and does not resize the Delta PVCs. Upgrade steps and PVC sizing are in `docs/guides/DATA_USAGE.md` and `docs/REDIS_CAPACITY.md` (#671).
- `LOG_LEVEL` - Logging level (DEBUG, INFO, WARNING, ERROR)
- `WORKERS` - Number of concurrent workers
- `CONCURRENCY` - Concurrency per worker

### Data Persistence

Mount volumes for persistent data:
- `/data` - Delta Lake tables
- `/app/logs` - Application logs

## Monitoring

### Prometheus + Grafana

```bash
# Access Grafana dashboard
http://localhost:3000
# Default credentials: admin/admin

# Access Prometheus
http://localhost:9090
```

Compose binds both to `127.0.0.1` (#202). On a remote host, forward them with the SSH tunnel in [COMPOSE.md](COMPOSE.md#reaching-grafana-and-prometheus-remotely-202).
Metrics only, without the pipeline: see [Metrics only (existing data)](#metrics-only-existing-data).

### FinOps cost allocation (#545)

`pipeline_estimated_cost_usd` is a cost proxy, not a measured cloud bill. The Scrapy exporter sets it to the scheduled request count for that series times `COST_USD_PER_REQUEST` (default `0.0001` USD per request). Labels include `crawl_job_id` (the spider's `crawl_job_id`, else the OpenTelemetry job id or `CRAWL_JOB_ID`, else `unknown`) and `site_id` (`SITE_ID`, else `TENANT_ID`, else `REDIS_SITE_ID`, else `default`). `site_id` is never a URL, a job id, or a raw host. A value that fails the site-id pattern is `rejected`, and the series is still recorded. The recording rule `pipeline:estimated_cost_usd` sums that proxy by `crawl_job_id` and `site_id`.

### Health Checks

```bash
# Container health (Docker HEALTHCHECK = `python -m src.utils.probe container`:
# main process alive, Redis answers PING when REDIS_HOST is set, plus any
# HEALTHCHECK_TCP=host:port dependencies). Workers expose no HTTP /health route.
docker inspect --format '{{.State.Health.Status}}' <container>
docker compose exec stage3-worker python -m src.utils.probe container && echo healthy

# Check Redis
redis-cli ping
```

## CI/CD Pipeline

GitHub Actions workflow automatically:
1. Runs tests on PR and push
2. Builds Docker image on main branch
3. Deploys to Kubernetes on successful build

### Required Secrets

Configure in GitHub repository settings:
- `DOCKER_USERNAME` - Docker Hub username
- `DOCKER_PASSWORD` - Docker Hub password
- `KUBE_CONFIG` - Kubernetes config file

## Stopping: infrastructure teardown vs. process drain

There are two different "shutdowns". Don't mix them up.

| | What it does | Entry point |
|---|---|---|
| **Infrastructure teardown** | Stops/removes the Compose stack or uninstalls the Helm release (optionally pruning volumes). | `python shutdown.py` (repo root) |
| **Process drain** | One worker process reacting to SIGTERM/SIGINT: finish the work in flight, flush, exit 0. | `src/utils/graceful_shutdown.py` |

Process drain (#183, #185, #325), as used by the continuous Stage 2/3/4 workers:

1. The first SIGTERM/SIGINT sets a drain flag. The worker **schedules no new
   batch** (Stage 2/3) or document (Stage 4) after that.
2. The batch already in flight finishes. Its rows are written to Delta and its
   queue rows are acked (`completed`/`failed`); unstarted URLs stay `pending`
   for the next replica. The idle sleep between runs is cut short.
3. The process exits **0**. At exit, `LakehouseManager.shutdown()` drains the
   async Delta write queue (#166).
4. If the drain takes longer than `WORKER_SHUTDOWN_TIMEOUT` seconds (default
   100), the process force-exits with status 1. A second signal forces exit
   immediately (status 128 + signal).

Keep `WORKER_SHUTDOWN_TIMEOUT` below the orchestrator's kill deadline: Helm
`terminationGracePeriodSeconds` is 120, the raw `k8s/deployment.yaml` uses 60,
and Docker Compose's default `stop_grace_period` is only 10 s (set it per service
if batches are long). A process that only uses `LakehouseManager` (a script, no
drain loop) still flushes and exits 0 on the first signal. Under Scrapy
(Stage 1) the manager leaves Scrapy's own graceful-stop handler in place and
flushes at interpreter exit.

## Troubleshooting

### Worker Not Starting

```bash
# Check logs
docker-compose logs stage2-worker

# Restart service
docker-compose restart stage2-worker
```

### Redis Connection Issues

```bash
# Verify Redis is running
docker-compose ps redis

# Test connection
docker-compose exec redis redis-cli ping
```

### High Memory Usage

```bash
# Check resource usage
docker stats

# Adjust memory limits in docker-compose.yml
```

## Capacity

Queue depth, seen-set memory, URLs/sec per replica, replicas per seed size, and Delta growth are formulas in [docs/REDIS_CAPACITY.md](docs/REDIS_CAPACITY.md) (#264). A measured URLs/sec, a measured bytes-per-million, and a Delta GB/day are not stated there, because they were not measured.

Soft limits are documented on `redis.capacity` in `k8s/helm/scraping-pipeline/values.yaml` (not read by the chart):

- Queue depth soft limit is the existing **10000** (`QueueBacklog` / `REDIS_QUEUE_HIGH_WATERMARK`). Low watermark stays **8000**.
- Seen-set keys stay `site:{site_id}:{prefix}:urls`. There is no member-count cap. The size soft limit is the existing `RedisHighMemory` line (80% of `maxmemory`).

Chart Redis stays one replica. Production keeps `redis.enabled: false` and `redis.external.host: redis.example.edu` (`values-prod.yaml`). Do not set `REDIS_URL`.

## Performance Tuning

### Redis Optimization

Use [docs/REDIS_CAPACITY.md](docs/REDIS_CAPACITY.md) to size `maxmemory` and the queue. Do not turn the formulas into a guessed bytes-per-million.

- Chart and Compose `maxmemory` is `2gb`. Raise it from a measured `MEMORY USAGE`, not from a guessed constant.
- Keep `volatile-lru`. Seen-sets and queues have no TTL. An `allkeys-*` policy, including `allkeys-lru`, evicts them and the crawl starts over (#161).
- AOF is already on. It can recover data after the node returns, and it does not keep the queue available during node loss (#216).

### Worker Scaling

- Stage 1: 1 instance (I/O bound)
- Stage 2: 2-5 instances (CPU bound)
- Stage 3: 1-2 instances (API limited)
- Stage 4: 1 instance (memory intensive)

### Resource Allocation

Use the [Helm resource profiles](#helm-resource-profiles) table. Do not size Stage 1–4 from a single 0.5–1 CPU / 1–2 GB guess: Stage 4 and the prod Stage 2 limit are larger, and a 1Gi Stage 2 limit is the dev OOM line during a Kafka lag spike. Delta Lake storage stays 100Gi+ (`deltaLake.persistence.size`, default 500Gi).

## Security

### Best Practices

1. Use non-root user in containers
2. Enable Redis password authentication
3. Use secrets management for credentials
4. Restrict network access with security groups
5. Enable TLS for external connections

### Secrets Management

```bash
# Create Kubernetes secrets
kubectl create secret generic redis-credentials \
  --from-literal=password=your-password \
  -n uconn-scraper
```

## Backup and Recovery

### Delta Lake Backup

```bash
# Backup Delta tables
rsync -av /data/delta/ /backup/delta/

# Restore from backup
rsync -av /backup/delta/ /data/delta/
```

### Redis Backup

```bash
# Enable AOF persistence
docker-compose exec redis redis-cli CONFIG SET appendonly yes

# Backup RDB file
docker cp uconn-redis:/data/dump.rdb ./backup/
```

### Cross-region Delta mirror

The Helm chart stores Delta on one PVC (`deltaLake.persistence`, default
500Gi, `ReadWriteMany`, claim `*-delta-lake`). That is a single region.
This repository does not create a second bucket, a VolumeSnapshot schedule,
or a live rclone job.

The lake root is `DELTA_LAKE_PATH` when that is set, otherwise
`delta_lake.base_path` (`./data/delta_lake`). Mirror that directory, not one
table. On the Helm claim the directory is `delta_lake/` at the volume root:
workers mount the claim at `/app/data` (lake `/app/data/delta_lake`) and
kafka-delta-ingest mounts the same claim at `/delta` (it writes the table
`/delta/delta_lake/scraped_data`). Compose overrides the root to `/data/delta`
inside the container (`./data/delta` on the host).

`make delta-replicate` (or `./scripts/delta_replicate.sh`) prints an
`rclone sync --dry-run` plan. It does not call rclone, read the lake, or
contact a remote. `DRY_RUN=0` is refused. The default destination
`dr:delta-lake` is a placeholder name, not a configured remote. Set
`LAKE_SRC` and `RCLONE_DEST` to change the printed paths. Do not put
credentials in either variable; configure the remote with `rclone config`.

**Concurrent writers.** Scrapy, the stage workers, `LakehouseManager`, and
kafka-delta-ingest commit to this lake. Stop them and let the write queue
drain before a real copy. A sync taken while a commit is in flight can pair
a new `_delta_log` entry with data files that were not copied, or the
reverse. `rclone sync` also deletes destination files the source no longer
has, so a vacuum shows up as deletions on the replica. This target does not
check that writers are stopped.

After writers are stopped, an operator (not Make) can run:

```bash
rclone sync /path/to/delta_lake remote:bucket/delta-lake
```

Restore is the reverse sync onto an empty lake, still with writers stopped.
This is a file mirror, not Delta shallow clone or change-data capture.

## Maintenance

### Log Rotation

```bash
# Configure logrotate
/app/logs/*.log {
    daily
    rotate 7
    compress
    delaycompress
    missingok
    notifempty
}
```

### Database Cleanup

```bash
# Compact Delta tables
python -m src.utils.maintenance compact

# Remove old logs
find /app/logs -name "*.log" -mtime +30 -delete
```

## Crawl artifact retention (`data gc`)

Long Kafka→Delta runs fill `data/logs`, `data/cache`, `data/temp`, and `logs`.
Use the CLI (also exposed as `scrapy-ops` when packaged):

```bash
# Dry-run: print candidate counts/bytes, delete nothing
python -m cli data gc --ttl-days 14 --verbose

# Apply: delete only files older than the TTL
python -m cli data gc --ttl-days 14 --apply
```

`--apply` is required to delete. Default roots: `data/logs`, `data/cache`,
`data/temp`, `logs`, `data/raw/tmp`.


## Seed registry CLI (#1100)

```bash
python -m cli seeds add https://example.com/page
python -m cli seeds list
python -m cli seeds disable https://example.com/page
python -m cli seeds audit
```

Registry: `data/ops/seeds.json`. Append-only audit: `data/ops/seed_audit.jsonl`.
Disable keeps the URL for history but removes it from active scheduling lists.
