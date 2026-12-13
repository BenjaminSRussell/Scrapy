# What stays in Python, and why

The standing rule is Rust wherever possible, and other languages only where a platform needs them. Each pure
decision in the pipeline is ported flag-off: a Rust crate, a `rust_*` bridge, the Python body kept, and
goldens or seeded parity against Python. This file records the pieces that stay in Python on purpose, so
the next session doesn't reopen them.

## Stage 4 entity summarization, the batch loops and drain (FINISH item 3)

**Ported** (flag `STAGE4_RUST_ENTITY`, default off, crate `stage4_entity`):
- fact merge, the cluster signature, citation numbering and marker embedding (earlier);
- `FactAggregator._cluster_facts`, the greedy threshold clustering, which follows the matrix dtype. NumPy 2
  compares a float32 cell with a Python float in float32 (NEP 50), and so does the port;
- `_extract_sentences` and `_filter_entity_sentences`, for ASCII text. Non-ASCII text is declined and runs in
  Python, because Python's Unicode `strip`, `lower` and `len` are not reproduced.

Parity: `tests/unit/stage4/test_stage4_rust_entity_cluster_parity.py` (seeded; float32/float64 cells at
the threshold, `float32(threshold)` and NaN; terminator- and whitespace-dense ASCII text).

**Stays in Python:**
- **The models.** The sentence-transformers embedding and the BART summarizer (`AbstractiveSummarizer`)
  are PyTorch/transformers. `_compute_similarity_matrix` is three NumPy calls on the model's output.
  Porting them means replacing the model runtime, not translating logic.
- **`_parse_date` and `ChronologicalSorter`.** These are `datetime.fromisoformat`, `strftime` and sorting
  on `datetime` objects. A port would serialize datetimes across the boundary to reproduce Python's
  own date parsing and formatting.
- **The batch loops and the drain check** (Stage 2 `_run_traced`, `run_stage2_worker`, and Stage 3,
  decided earlier in `_handoff/Scrapy.md`). The loop's own logic is index arithmetic; everything else
  is I/O (Delta, Redis, Kafka, HTTP) and the process-wide shutdown flag (`_drain_requested`). A crate
  would cost a process per batch for arithmetic. Its decisions are already ported:
  `plan_queue_updates`, the retry, claim and body rules.
- **`EntitySummaryStorage` and `Stage4EntityWorker` orchestration.** These are Delta reads and writes
  around the ported core.

## Stage 1 spiders (FINISH item 4)

**Ported:** the spiders' decisions live in the `stage1_*` crates, each flag-off with goldens.
- URL policy: `stage1_url_policy`, `stage1_policy`.
- Extraction and processing: `stage1_url_extractor`, `stage1_url_processor`.
- Keys: `stage1_keys`.
- Feed links: `stage1_feed_links`.
- JS detection and queue rules: `stage1_js_detection`, `stage1_js_queue_rules`.
- Sitemap watermark: `stage1_sitemap_watermark`.
- Crawl delays: `stage1_spider_delays`.

The last pure rule left inside the spider classes, `_guess_content_type` (pdf/doc/media/html), is now one
shared `content_hint` in `url_processor.py`. It has a scout variant and a depth variant, and Rust handles it
in `stage1_url_processor` behind `UTILS_RUST_URL_PROCESSOR` (non-ASCII URLs are declined).

**Stays in Python:** the spider classes themselves (`ScoutSpider`, `BaseSpider`, the experimental spiders),
the downloader and spider middlewares, and the extensions. They are Scrapy framework code: subclasses of
`scrapy.Spider` driven by Twisted's reactor, and Scrapy's `Request`/`Response`, settings, signals and
middleware chain. Scrapy is Python-only. Porting the spiders means replacing the crawler (scheduler,
downloader, politeness, retries, robots, the HTTP cache) with a Rust crawl engine. That is a rewrite of
the crawl stage, not a port, and it is the owner's call. The rule keeps other languages where a platform
needs them, and Scrapy is that platform here.
