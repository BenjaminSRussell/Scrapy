# Kubernetes Deployment - Scraping Pipeline

This directory contains Kubernetes manifests for deploying the UConn Scraping Pipeline.

**Supported install path: the Helm chart** (`helm/scraping-pipeline`, below).
`deployment.yaml` is a minimal quick-start: stage1/stage2 workers and Redis, with no Postgres, Kafka, monitoring or network policies.
It keeps probe parity with the chart (#181):
- **Liveness:** `python -m src.utils.probe alive <worker>`.
- **Readiness:** `python -m src.utils.probe ready-redis`.
- **Shutdown:** a preStop grace sleep.

`src/utils/probe.py` is stdlib-only, because the `python:3.11-slim` image has no `pgrep`.

## Quick Start

```bash
# 1. Create namespace
kubectl create namespace scraping-pipeline

# 2. Create secrets (the chart reads these keys; see templates/secrets.yaml)
#    Use a URL-safe password: it is embedded in the DATA_SOURCE_NAME/DATABASE_URL values.
#    The host in those URLs is <release>-postgresql, so it assumes the release name below.
PG_PASSWORD='YOUR_PASSWORD'
kubectl create secret generic postgres-credentials \
  --from-literal=password="$PG_PASSWORD" \
  --from-literal=POSTGRES_PASSWORD="$PG_PASSWORD" \
  --from-literal=DB_PASSWORD="$PG_PASSWORD" \
  --from-literal=DATA_SOURCE_NAME="postgresql://postgres:$PG_PASSWORD@scraping-pipeline-postgresql:5432/scraping_pipeline?sslmode=disable" \
  --from-literal=DATABASE_URL="postgresql://postgres:$PG_PASSWORD@scraping-pipeline-postgresql:5432/scraping_pipeline" \
  -n scraping-pipeline

kubectl create secret generic grafana-credentials \
  --from-literal=admin-user='admin' \
  --from-literal=admin-password='YOUR_PASSWORD' \
  -n scraping-pipeline

kubectl create secret generic redis-credentials \
  --from-literal=REDIS_PASSWORD='YOUR_REDIS_PASSWORD' \
  -n scraping-pipeline

# 3. Customize values
cp helm/scraping-pipeline/values.yaml values-custom.yaml
# Edit values-custom.yaml with your settings

# 4. Install
helm install scraping-pipeline helm/scraping-pipeline \
  -f values-custom.yaml \
  -n scraping-pipeline
```

## Directory Structure

```
k8s/
├── helm/
│   └── scraping-pipeline/         # Helm chart
│       ├── Chart.yaml             # Chart metadata
│       ├── values.yaml            # Default values
│       ├── values-tenant.example.yaml  # Per-tenant quota and LimitRange (#676)
│       └── templates/             # Kubernetes manifests
│           ├── _helpers.tpl       # Template helpers
│           ├── secrets.yaml       # Secret management
│           ├── redis-statefulset.yaml
│           ├── kafka-statefulset.yaml
│           ├── scrapy-deployment.yaml
│           └── delta-lake-pvc.yaml
├── terraform/
│   └── scraping-pipeline/         # Terraform wrapper for an existing cluster
└── README.md                      # This file
```

Detailed deployment steps: [../DEPLOYMENT.md](../DEPLOYMENT.md#kubernetes-deployment).

## Architecture

### Stateful Services (StatefulSets)
- **Redis**: Message queue and seen-sets. Non-prod is 1 replica with AOF (not HA). Production uses an external endpoint (`values-prod.yaml`, #216).
- **PostgreSQL**: Metrics database (1 replica)
- **Zookeeper**: Kafka coordination (1 replica)
- **Kafka**: Event streaming (1+ replicas)

- **Prometheus**: Metrics collection (2 replicas for HA)
- **Alertmanager**: Alert management (3 replicas for HA)
- **Grafana**: Dashboards (1 replica)

### Stateless Services (Deployments)
- **Scrapy App**: Web crawling (scalable)
- **Stage 2 Worker**: Page analysis (scalable)
- **Stage 3 Worker**: Summarization (scalable)
- **Stage 4 Worker**: Large documents / PDF + OCR (`stage4Worker`, **off by default**; see below)
- **Kafka Delta Ingestor**: Streaming to Delta Lake (scalable)
- **Metrics Exporter**: Custom metrics (1 replica)
- **Exporters**: Redis, PostgreSQL, Kafka JMX, StatsD

## Per-tenant namespaces

`templates/resourcequota.yaml` renders one [ResourceQuota](helm/scraping-pipeline/templates/resourcequota.yaml) in the release namespace when `namespaceQuota.enabled` is true (the default). A ResourceQuota counts only pods in that namespace. Sharing `scraping-pipeline` across tenants shares one quota; the chart does not split it.

Use one namespace and one Helm release per tenant. Copy [values-tenant.example.yaml](helm/scraping-pipeline/values-tenant.example.yaml), set that tenant's `namespaceQuota.hard`, and install into the tenant namespace. Helm loads `values.yaml` first; the example only overlays the quota and the LimitRange.

```bash
kubectl create namespace tenant-a
helm upgrade --install scraping-pipeline helm/scraping-pipeline \
  -n tenant-a \
  -f helm/scraping-pipeline/values-tenant.example.yaml
```

Repeat for `tenant-b` with its own copy of the file when the caps differ. Do not install two tenants into one namespace. Do not commit passwords into the values file. Clients keep `REDIS_HOST`, `REDIS_PORT`, `REDIS_PASSWORD`, and `REDIS_DB`. Do not set `REDIS_URL`.

The example sets `limitRange.enabled=true`, which renders `templates/limitrange.yaml`. A default install does not pass that flag, so it does not render a LimitRange. The sample LimitRange is per container:

| | Sample |
|---|---|
| ResourceQuota requests | 8 CPU, 32Gi (same compute as `values.yaml`) |
| ResourceQuota limits | 16 CPU, 64Gi |
| Pods / PVCs / Services | 80 / 20 / 40 |
| LoadBalancer and NodePort Services | 0 |
| LimitRange default request | 100m, 128Mi |
| LimitRange default limit | 500m, 512Mi |
| LimitRange max | 2 CPU, 8Gi |
| LimitRange min | 50m, 64Mi |

`requests.storage` is omitted, so storage stays uncapped until you set it. The compute numbers match the shared-namespace default and do not cover every replica at HPA max; raise `namespaceQuota.hard` or turn workloads off. `limitRange.max` covers the largest container in `values.yaml` (Prometheus at 2 CPU and 8Gi). Raise it before any container limit goes above that. `limitRange.min` is under the smallest chart request (exporters at 100m / 128Mi).

A smaller tenant that does not run in-chart data stores can start from the commented quota in the example (2 CPU / 4Gi requests, 4 CPU / 8Gi limits, 20 pods) and set `redis.enabled`, `kafka.enabled`, and `postgresql.enabled` to false. Production still must not use the chart's single-replica Redis; point `redis.external.host` at the shared endpoint (#216).

## Configuration

### Image Registry

Update in `values-custom.yaml`:
```yaml
scrapyApp:
  image:
    repository: your-registry.com/scraping-pipeline/scrapy-app
    tag: v1.0.0
```

### Storage

Ensure your cluster has:
1. **ReadWriteOnce** storage for StatefulSets (standard SSD)
2. **ReadWriteMany** storage for Delta Lake (NFS, EFS, etc.)

```yaml
global:
  storageClass: "fast-ssd"

deltaLake:
  persistence:
    storageClass: "efs-sc"  # Must support ReadWriteMany
```

### Secrets

**Production**: Use External Secrets Operator or your cloud provider's secret manager.

```yaml
secrets:
  useExternalSecrets: true
  externalSecretsProvider: "aws-secrets-manager"
```

### Scaling

```yaml
# Horizontal scaling
scrapyApp:
  replicaCount: 3

stage2Worker:
  replicaCount: 5

# Queue depth as well as CPU (#653). CPU stays. Pending stage2_queue rows
# are the gauge stage2_queue_pending (one value per worker pod, same table).
# desiredReplicas = ceil(max(stage2_queue_pending) / targetPendingPerReplica).
# helm upgrade --install ... -f helm/scraping-pipeline/values-stage2-queue-hpa.example.yaml
# Needs prometheus-adapter: merge helm/scraping-pipeline/examples/prometheus-adapter-stage2-queue.yaml
# into the adapter config. KEDA is the other switch (stage2Worker.autoscaling.keda.enabled);
# do not enable both. Prometheus query ingress allows Grafana only, so allow
# the adapter or KEDA to query Prometheus. Alert Stage2QueuePendingWithoutScale
# fires when pending stays above 100 rows per reporting worker for 10m.

# Resource scaling
scrapyApp:
  resources:
    limits:
      cpu: 16000m
      memory: 32Gi
```

#### Queue-depth autoscaling with KEDA (optional, #512)

The chart's HPAs scale on CPU and memory only. A Stage 2 backlog can build while CPU stays low (I/O waits, polite delays), so Stage 2 can also scale on its queue through [KEDA](https://keda.sh). It is off by default, and a plain install renders what it did before.

1. Install the KEDA operator once per cluster. Its CRDs must exist before you enable the option below, or Helm fails to apply the ScaledObject:

   ```bash
   helm repo add kedacore https://kedacore.github.io/charts
   helm install keda kedacore/keda --namespace keda --create-namespace
   ```

2. Turn it on for Stage 2. Leave `prometheus.enabled` and `workerMetrics.enabled` at their defaults, because KEDA reads the queue gauge through the chart's own Prometheus:

   ```bash
   helm upgrade --install scraping-pipeline helm/scraping-pipeline \
     -n scraping-pipeline \
     --set stage2Worker.autoscaling.keda.enabled=true
   ```

3. Check it. `kubectl get scaledobject -n scraping-pipeline` should show `READY` as `True`. KEDA manages an HPA named `keda-hpa-<ScaledObject name>`, which is `keda-hpa-scraping-pipeline-stage2` for the release above. The chart stops rendering its own Stage 2 HPA while KEDA is on.

How it scales: each Stage 2 pod serves `stage2_queue_pending` on the worker metrics port (9430). Prometheus scrapes it every 15 s, and KEDA sizes Stage 2 so each replica covers about `threshold` (500 by default) pending rows. The CPU and memory targets stay as triggers, so the stage still scales on CPU.

Limits:

- Use `max()`, not `sum()`. The default query is `max(stage2_queue_pending)`. Every replica reads the same `stage2_queue` table, so a sum counts the backlog once per pod.
- The gauge is set once per Stage 2 cycle, from the pending count at the start of that cycle. A pod waits about 30 s between cycles, so the signal trails the queue by roughly a minute. A long cycle that drains the queue leaves the value high until the next cycle.
- `threshold` is an untuned starting point. Tune it from the queue depth and throughput you observe.
- Only Stage 2 has a backlog gauge. Stage 3 keeps CPU and memory scaling.
- With `networkPolicy.enabled=true` (the prod profile), the chart admits the KEDA operator namespace to the Prometheus port. That namespace is `stage2Worker.autoscaling.keda.operatorNamespace` (default `keda`). Change it if KEDA runs elsewhere.
- The render fails when the metrics path is off (`prometheus.enabled=false` or `workerMetrics.enabled=false`), so the ScaledObject never points at a gauge that is not scraped.

### Deploying stages separately (`start.py --stage`)

`python start.py --env k8s --stage <stage>` deploys one stage as its own release and
namespace. Every stage sets all four workload toggles explicitly, so a stage release
never depends on chart defaults (#504):

| `--stage` | scrapyApp | stage2Worker | stage3Worker | stage4Worker |
|---|---|---|---|---|
| `stage1` | on | off | off | off |
| `stage2` | off | on | off | off |
| `stage3` | off | off | on | off |
| `stage4` | off | off | off | on |
| `all-stages` | one release per row above (stage1 → stage4) | | | |
| `pipeline` (default) | chart defaults: Stage 4 off | | | |

Stage 4 needs an image with the PDF/OCR toolchain (`stage4Worker.image`), so it's off
in `values.yaml`. Include it in a full-pipeline release with
`--set stage4Worker.enabled=true`. Preview any of these without touching the cluster:
`python start.py --env k8s --stage stage4 --dry-run`.

## Monitoring

### Prometheus Metrics

Access Prometheus:
```bash
kubectl port-forward svc/scraping-pipeline-prometheus-a 9090:9090 -n scraping-pipeline
```

#### What gets scraped (#789)

The bundled Prometheus uses its own scrape config (no prometheus-operator, so
no ServiceMonitor). Pod annotations are set too, for an external
annotation-based Prometheus.

| Job | Target | Port | Discovery |
|-----|--------|------|-----------|
| `scrapy_app` | Scrapy pods | 9410-9419 | Service + `prometheus.io/*` annotations |
| `stage2_worker`, `stage3_worker` | every worker pod | `workerMetrics.port` (9430) | headless `<release>-stageN-metrics` Service, `dns_sd_configs` (one target per replica) + `prometheus.io/*` annotations |
| `scraping_pipeline` | metrics-exporter | 9100 | Service (plain HTTP unless `metricsExporter.mtls.enabled`, #678) |
| `redis`, `postgres`, `kafka_jmx` | exporters | 9121 / 9187 / 5556 | Service |
| `statsd` | statsd-exporter (kafka-delta-ingestor pushes StatsD) | 9102 | Service |

Workers start the endpoint from `src/utils/worker_metrics.py`
(`WORKER_METRICS_ENABLED`, `WORKER_METRICS_PORT`, `WORKER_METRICS_ADDR`); a
port clash is logged and the worker keeps consuming. Set
`workerMetrics.enabled=false` to drop the port, annotations, Services and jobs.
With `networkPolicy.enabled=true`, each target gets a
`<target>-metrics-ingress` policy admitting only Prometheus on its metrics
port(s); default-deny previously blocked every scrape.

#### Optional mTLS (#678)

`metricsExporter.mtls.enabled` is `false` in `values.yaml`. `values-prod.yaml`
does not turn it on. A default install, and docker compose, stay on plain HTTP.
Compose does not run this exporter, and `monitoring/prometheus.yml` does not
scrape it.

To require mutual TLS on that one scrape, point `issuerRef` at a cert-manager
Issuer or ClusterIssuer that uses an internal CA (`spec.ca.secretName`). Do
not use the public Let's Encrypt issuer from the Grafana ingress. It will not
issue a client certificate for this in-cluster scrape. Create the CA Secret
out of band and do not commit the private key.

```yaml
apiVersion: cert-manager.io/v1
kind: Issuer
metadata:
  name: pipeline-ca
  namespace: scraping-pipeline
spec:
  ca:
    secretName: pipeline-ca-key-pair   # kubernetes.io/tls, not in git
```

```yaml
metricsExporter:
  mtls:
    enabled: true
    issuerRef:
      name: pipeline-ca
      kind: Issuer          # or ClusterIssuer
      group: cert-manager.io
```

With `issueCerts: true` (the default) the chart renders two Certificate
objects from that issuer:

| Secret | Mounted by | Use |
|---|---|---|
| `<release>-metrics-exporter-tls` | metrics exporter | server cert (`tls.crt`, `tls.key`) and the CA (`ca.crt`) that checks Prometheus |
| `<release>-prometheus-scrape-client` | bundled Prometheus | client cert and the same CA, at `/etc/prometheus-mtls` |

Override either name with `serverSecretName` or `clientSecretName`. Set
`issueCerts: false` to mount secrets you already have. Both names are then
required, and the chart renders no Certificate. The render fails if the flag
is on without an issuer (when issuing) or without both secret names (when not).

The bundled Prometheus job `scraping_pipeline` is then:

```yaml
scheme: https
tls_config:
  ca_file: /etc/prometheus-mtls/ca.crt
  cert_file: /etc/prometheus-mtls/tls.crt
  key_file: /etc/prometheus-mtls/tls.key
  server_name: <fullname>-metrics-exporter.<namespace>.svc
```

`serverName` overrides that DNS name. The server certificate includes
`<fullname>-metrics-exporter`, plus the `.namespace`, `.namespace.svc`, and
`.namespace.svc.cluster.local` forms, and `serverName` when it differs. An
external Prometheus copies the same `tls_config` and mounts the client secret.
The TCP port stays 9100, so NetworkPolicy does not change.

The exporter reads `METRICS_EXPORTER_TLS_CERT`, `METRICS_EXPORTER_TLS_KEY`, and
`METRICS_EXPORTER_TLS_CA`. `/metrics` answers only when the client certificate
chains to that CA. `/healthz` and `/readyz` stay open so the kubelet can probe
with `scheme: HTTPS` and no client certificate. The pod may restart until
cert-manager fills the Secrets. The process loads the files at start, so
restart the exporter and Prometheus after a renewal. Unset the three variables
and the process serves plain HTTP again.

### Grafana Dashboards

Grafana's Service defaults to **ClusterIP** (#233). Do **not** flip it to
`LoadBalancer` without SSO or an IP allowlist: that puts the admin UI on a public
address. Reach it with:

```bash
kubectl port-forward svc/scraping-pipeline-grafana 3000:3000 -n scraping-pipeline
# or via the TLS ingress below (values-prod.yaml)
```

`profile: production` (or `-f values-prod.yaml`) **fails to render** when Grafana is a
LoadBalancer without `grafana.service.allowPublicLoadBalancer=true`, or when the
ingress is enabled without `ingress.tls` (#451). See the Security section.

### Logs

```bash
# View scrapy logs
kubectl logs -f deployment/scraping-pipeline-scrapy -n scraping-pipeline

# View all logs for a component
kubectl logs -f -l app.kubernetes.io/component=scrapy -n scraping-pipeline
```

### Graceful shutdown and Kafka delivery

On SIGTERM, Scrapy closes the spider and `KafkaPipeline` flushes the producer
for `KAFKA_CLOSE_FLUSH_TIMEOUT` seconds (default 30). Anything still
undelivered after that, plus produce/delivery failures during the crawl, is
written to `KAFKA_SPILL_DIR/<topic>.jsonl` (default `data/kafka_spill/`) and
counted in `kafka_produce_failures_total{reason}` /
`kafka_spilled_messages_total`, instead of being dropped.

Keep `scrapyApp.terminationGracePeriodSeconds` (Helm default 120) comfortably
above that flush timeout plus the rest of spider shutdown. If the kubelet
SIGKILLs the pod mid-flush, neither the flush nor the spill can finish. Put
the spill directory on a persistent volume if spilled messages must survive
pod replacement.

## Upgrading

```bash
# Update image tags in values-custom.yaml
# Then upgrade
helm upgrade scraping-pipeline helm/scraping-pipeline \
  -f values-custom.yaml \
  -n scraping-pipeline
```

## Uninstall

```bash
# Delete Helm release
helm uninstall scraping-pipeline -n scraping-pipeline

# Delete namespace and all resources
kubectl delete namespace scraping-pipeline
```

## Documentation

- **[DEPLOYMENT.md](../DEPLOYMENT.md#kubernetes-deployment)**: Comprehensive deployment guide
- **[terraform/scraping-pipeline/README.md](terraform/scraping-pipeline/README.md)**: Terraform wrapper around this chart (existing cluster only)
- **[values.yaml](helm/scraping-pipeline/values.yaml)**: Configuration options
- **[Chart.yaml](helm/scraping-pipeline/Chart.yaml)**: Chart metadata

## Security

- **Grafana:** ClusterIP by default; prefer the TLS ingress in `values-prod.yaml`
  (cert-manager annotation + `ingress.tls`). Never leave a LoadBalancer on without
  SSO / an IP allowlist (#233 / #451).
- **Kafka durability:** the chart ships RF=1 for a single local broker. Production
  must use `values-prod.yaml` (3 brokers, RF=3, minISR=2). Producers already use
  `acks=all` (#174); with RF=1 that only waits for the leader (#176).
- **NetworkPolicy (#190):** `values-prod.yaml` sets `networkPolicy.enabled=true`
  (default-deny ingress and egress). Scrapers and stage workers may reach Redis,
  Kafka and Postgres, and may open public TCP 80/443 only (not RFC1918 or
  link-local — see `networkPolicy.scrapeExcept`). Prometheus may scrape metrics
  ports. Exporters may dial the store they scrape. Grafana's ingress is limited
  to `networkPolicy.ingressNamespace` (the overlay uses `ingress-nginx`).
  `kubectl port-forward` does not traverse NetworkPolicy.
  **Break-glass:** if a flow is denied and port-forward is not enough, upgrade
  with `--set networkPolicy.breakGlass=true`. That is the only way
  `profile=production` renders with policies off. It drops every NetworkPolicy
  in this chart. Turn it off on the next upgrade; do not commit it.
  Alertmanager Slack/PagerDuty receivers are not given egress; add a rule before
  enabling them.
  Grafana may egress public HTTPS (TCP 443) with the same `networkPolicy.scrapeExcept`
  CIDRs (10/8, 172.16/12, 192.168/16, 169.254/16) so the stock `grafana/grafana`
  image can install `redis-datasource` from grafana.com. The plugin is not baked
  into the image. That allow does not open RFC1918 or link-local, and it does not
  give Alertmanager receivers egress.
- **Crawl profile egress (#677):** with `networkPolicy.enabled=true`, scrapers
  still have the coarse public TCP 80/443 allow unless
  `networkPolicy.profileAllowlist=true`. That flag replaces the allow with the
  IPv4 `egressCIDRs` on `networkPolicy.crawlProfiles` (the bundled profile is
  `uconn` / `uconn.edu`, and its CIDR list ships empty). `allowedDomains` are
  copied onto the policy as `scraping-pipeline/profile-<name>-domains`. They
  are not selectors. **DNS:** a NetworkPolicy cannot match a hostname. Pods
  resolve names through the `allow-dns` rule (UDP and TCP 53 to `kube-dns` in
  `kube-system` only). The address that comes back must sit in `egressCIDRs`
  or the TCP connection is dropped. External resolvers such as `8.8.8.8` are
  not allowed. AAAA answers are not covered (this chart's exceptions and
  profile CIDRs are IPv4). CDN answers change, so a tight list goes stale.
  `uconn.edu` in the app also matches subdomains; the CIDRs must cover every
  address those names return, and any egress proxy in `stage1.proxy.urls`.
  An empty CIDR list with `profileAllowlist=true` fails the render, because
  default-deny would drop every crawl. Port 53 does not open port 80 or 443.
  The example (documentation range `203.0.113.0/24`, TEST-NET-3, not for
  install) is `k8s/examples/networkpolicy-crawl-profile-egress.yaml`.
  **Break-glass annotation:** the chart renders
  `scraping-pipeline/break-glass: "true"` on `*-break-glass-egress`. That
  policy matches only pods labeled `scraping-pipeline/network-break-glass=true`.
  No Deployment sets the label. Add it to one pod, then remove it.
  `networkPolicy.breakGlass=true` is wider: it renders no policy at all.
  `kubectl port-forward` needs neither.
- **Secrets:** never put credentials in values committed to git; use
  `existingSecret` (Grafana) and Kubernetes Secrets. See the root `SECURITY.md`.

## Support

For issues or questions:
1. Check pod logs: `kubectl logs <pod-name> -n scraping-pipeline`
2. Check events: `kubectl get events -n scraping-pipeline`
3. Verify resources: `kubectl get all -n scraping-pipeline`
4. Review configuration: `helm get values scraping-pipeline -n scraping-pipeline`

## Development vs Production

### Development

Stage 1–4 sizing (dev / small / prod) is the table in [DEPLOYMENT.md](../DEPLOYMENT.md#helm-resource-profiles). `values.yaml` is dev, `values-small.yaml` is one replica with HPA off, and `values-prod.yaml` raises worker memory so a Kafka lag spike does not OOM the pod. Every enabled workload sets requests and limits; the chart fails the render otherwise.

```yaml
# Example only: smaller Redis for a local cluster. Not a stage-worker profile.
redis:
  persistence:
    enabled: false
  resources:
    requests:
      cpu: 100m
      memory: 128Mi
    limits:
      cpu: 500m
      memory: 512Mi
```

### Production

Use the production overlay (TLS for Grafana, Kafka RF=3 / minISR=2, ClusterIP Grafana):

```bash
helm upgrade --install scraping-pipeline ./k8s/helm/scraping-pipeline \
  -f ./k8s/helm/scraping-pipeline/values.yaml \
  -f ./k8s/helm/scraping-pipeline/values-prod.yaml \
  --set ingress.hosts[0].host=grafana.example.edu \
  --set ingress.tls[0].hosts[0]=grafana.example.edu \
  -n scraping-pipeline
```

Break-glass while debugging a denied flow (revert on the next upgrade; `kubectl port-forward` does not need this):

```bash
helm upgrade --install scraping-pipeline ./k8s/helm/scraping-pipeline \
  -f ./k8s/helm/scraping-pipeline/values.yaml \
  -f ./k8s/helm/scraping-pipeline/values-prod.yaml \
  --set networkPolicy.breakGlass=true \
  -n scraping-pipeline
```

`values-prod.yaml` also sets `profile: production`, which turns the exposure,
durability and network-policy checks into hard render failures (#176 / #233 / #451 / #190):

| Guardrail | Development default | Production requirement |
|---|---|---|
| Grafana Service | ClusterIP | ClusterIP (or LoadBalancer only with `allowPublicLoadBalancer`) |
| Ingress TLS | empty (plain HTTP ok locally) | non-empty `ingress.tls` + cert-manager annotation example |
| Kafka RF / ISR | 1 / 1 | RF ≥ 2 (3 recommended), `minInsyncReplicas` = RF − 1, `kafka.replicas` ≥ RF |
| NetworkPolicy | off | default-deny (`networkPolicy.enabled=true`); `breakGlass=true` only while debugging |
| Redis | in-chart StatefulSet, 1 replica | `redis.enabled=false` and `redis.external.host` (#216) |

### Redis availability (#216)

The chart Redis (`templates/redis-statefulset.yaml`) is a single replica with AOF (`appendonly yes`). Non-prod keeps that StatefulSet. **AOF can recover data after the node returns, and it does not keep the queue available during node loss.**

| | Single-replica chart Redis | Production external endpoint |
|---|---|---|
| RPO | After the node returns, AOF replay restores writes Redis had already fsynced. This chart does not set `appendfsync`, so Redis's default `everysec` applies: about one second of writes can be missing. | Whatever the external service promises. |
| RTO | The queue and seen-sets are unavailable until that same node and its volume are back. There is no failover. | Failover time of the managed Redis or Sentinel deployment you run outside this chart. |

`profile: production` refuses to render when `redis.external.host` is empty or `redis.enabled` is still true. The overlay writes `redis.external.host` to `REDIS_HOST` and `redis.external.port` to `REDIS_PORT`. `REDIS_PASSWORD` still comes from the `redis-credentials` Secret. `REDIS_DB` stays the process default (`0`) unless you set it on the process. Do not set `REDIS_URL`. This chart does not speak the Sentinel wire protocol; point `REDIS_HOST` at a hostname that already reaches the primary (managed Redis, or a name you keep on the current primary).

NetworkPolicy is on in `values-prod.yaml` and cannot match a DNS name. Set `redis.external.egressCIDRs` to the endpoint's CIDRs or default-deny drops the Redis port. Replace `redis.example.edu` and the documentation range `203.0.113.0/24` (TEST-NET-3) before you install.

```yaml
redis:
  enabled: false
  external:
    host: redis.prod.example.edu   # hostname only
    port: 6379
    egressCIDRs:
      - 10.1.2.0/24                # CIDR of that endpoint
```

Sentinel (or any other HA Redis) stays outside this chart. Clients keep using `REDIS_HOST`, `REDIS_PORT`, `REDIS_PASSWORD`, and `REDIS_DB`.

```mermaid
flowchart LR
  subgraph nonprod [Non-prod chart Redis]
    devApps[Workers]
    sts["StatefulSet replicas 1 with AOF"]
    devApps -->|REDIS_HOST REDIS_PORT| sts
  end
  subgraph production [Production external HA]
    apps[Workers exporter Grafana]
    endpoint["redis.external.host"]
    sentinel[Sentinel]
    primary[Primary]
    replica[Replica]
    apps -->|REDIS_HOST REDIS_PORT REDIS_PASSWORD REDIS_DB| endpoint
    endpoint --> primary
    sentinel --> primary
    sentinel --> replica
    primary -->|replication| replica
  end
```

## Requirements

- Kubernetes 1.24+
- Helm 3.10+
- kubectl configured
- Container registry access
- Minimum: 16 CPUs, 32GB RAM, 500GB storage
- Recommended: 32 CPUs, 64GB RAM, 1TB+ storage
