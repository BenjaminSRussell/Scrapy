# Rust migration plan

## Current stack

The pipeline is Python 3.11/3.12 (`Scraping_project/`, about 40,000 lines under `src/`):

- **Crawling:** Scrapy 2.13+ spiders in `src/stage1/`, with Playwright (`playwright`, `scrapy-playwright`) for JavaScript pages.
- **Processing:** URL discovery, canonicalization and scoring (`src/stage1/processors/url_processor.py`, `src/common/url_value_assessor.py`), plus Stage 2 and Stage 3 workers.
- **Storage:** Delta Lake through `deltalake` and `pyarrow`, Redis for seen-URL sets and queues, optional Postgres (`psycopg2`) for metrics.
- **Streaming:** `confluent-kafka` for the optional Kafka path.
- **ML and OCR:** `torch` and `transformers` (Stage 4), plus separate OCR requirements.
- **Ops:** Docker Compose profiles, Prometheus, Grafana, Kubernetes manifests, Terraform under `infra/`.

Rust code already in the repo, before this branch:

- `Scraping_project/rustmapper_contract/`: the six-field rustmapper JSONL record shared with SeedManager (#936). It has a CI workflow and no crawling logic.
- `Scraping_project/kafka-delta-ingest/`: a Kafka-to-Delta ingest binary (`rdkafka`, `deltalake`, `arrow`, `tokio`).

## What converts to Rust, and why

Rust fits the parts that are pure, CPU-bound and run once per URL or per row. These are called on every discovered link, and they must produce identical hashes across Redis, Kafka and Delta:

| Component | Python source | Why Rust |
|---|---|---|
| URL canonicalization and `url_hash` | `src/utils/url_canon.py` (138 lines) | Hot path on every discovered link. Dedup depends on byte-identical output. Pure function with a fixed spec. |
| URL value scoring | `src/common/url_value_assessor.py` (479 lines) | Pure scoring, a good second candidate once the URL rules are settled. |
| Priority and filter rules | `URLProcessor.calculate_priority`, `should_follow_url` | Small pure functions. |
| rustmapper emitter | `rustmapper_contract` (already Rust) | Keep as is and extend. |
| Kafka-to-Delta ingest | `kafka-delta-ingest` (already Rust) | Already Rust. Its Delta schema has to stay in step with the Python writer. |

## What stays, and why

- **Scrapy spiders and the Scrapy engine.** No Rust equivalent with the same ecosystem (middlewares, pipelines, retry and cache). Rewriting it would be a large, risky change with little gain, since the network is the bottleneck.
- **Playwright JavaScript rendering.** Python bindings are the maintained path.
- **ML (`torch`, `transformers`) and OCR.** Stay in Python. Rust ML inference is possible later, but the models and tooling are Python-first.
- **Grafana, Prometheus, Compose, Kubernetes, Terraform.** Configuration, not code to port.
- **The Python `LakehouseManager` writer.** Stays until the Rust side is proven. Delta writes will move later, probably through the `deltalake` crate.

## Phase 1 (this branch)

Delivered in `rust/url_canon/`, a standalone crate in the same style as `rustmapper_contract/`:

- `canonicalize_url`, `canonical_or_raw` and `url_hash` ported from `src/utils/url_canon.py`. The rules are the ones listed in that module's docstring (#728, #207).
- Unit tests that mirror `tests/unit/test_url_canonicalization.py`.
- A parity test, `tests/parity.rs`, that checks about 40 URLs against outputs produced by running the Python module. The inputs and generator are in `tests/fixtures/`.
- Python is not changed. Nothing in the pipeline calls the Rust crate yet.

Dependencies: `idna` (UTS #46 host encoding), `unicode-normalization` (NFKC), `sha2` (hash). Clippy and rustfmt are clean.

## Later phases

1. **Phase 2:** Port `URLValueAssessor` scoring and the priority and filter rules, using the same parity-fixture approach. Expose the crate to Python through PyO3 or a `maturin` wheel, or run it as a CLI that reads JSONL on stdin, so Python callers can switch over one function at a time.
2. **Phase 3:** Port the Stage 2 HTML-to-record parsing that is pure transformation (no network), reusing `rustmapper_contract` for the output shape.
3. **Phase 4:** Evaluate moving the Delta writer to the `deltalake` crate, reusing the `kafka-delta-ingest` work. This needs a schema contract test against `docs/contracts/`.
4. **Keep in Python:** the Scrapy engine, Playwright, ML and OCR, unless a later measurement shows a clear win.

## How to build and test

```bash
cd rust/url_canon
cargo test          # unit tests and the parity test
cargo clippy --all-targets
cargo fmt --check
```

The Python reference is unchanged. To regenerate the parity fixture after a change to `src/utils/url_canon.py`:

```bash
python3 -I rust/url_canon/tests/fixtures/generate_parity.py Scraping_project/src/utils/url_canon.py > rust/url_canon/tests/fixtures/parity.tsv
```

The Python side can be checked with the existing `tests/unit/test_url_canonicalization.py` and `tests/unit/test_url_validation_properties_757_760.py` tests.

## Risks

- **IDNA divergence.** Python's `idna` codec uses IDNA 2003. The Rust port uses UTS #46 through the `idna` crate. Some characters, such as the final sigma, can map to different punycode. The fixture does not cover these, so hosts with such characters could produce different `url_hash` values until the mapping is aligned. Check before switching production traffic.
- **Quirks kept on purpose.** Path parameters after `;` are dropped, as `urllib.parse.urlparse` does. Changing this would change existing hashes, so it stays unless the data is migrated.
- **Partial parity.** Python's `isdigit()` accepts some non-ASCII digits, and Python checks NFKC characters in netloc, which the port does not. Neither case is in the fixture.
- **Two Rust crates already exist,** with different dependency stacks (`rdkafka`, `deltalake` 0.29). New crates should pin versions the same way so the workspace stays buildable.
- **Build cost.** The `idna` and ICU-based dependency tree adds a full build on a cold cache (about 1.5 minutes here). CI should cache `target/`.
- **No runtime integration yet.** Until a Python caller uses the crate, the speedup is unmeasured. Phase 2 should include a benchmark against the Python function before it is wired in.
