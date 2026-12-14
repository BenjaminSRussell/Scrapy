# FINISH: Scrapy

Worktree: `E:\Github\_wt\hc-Scrapy-events\Scraping_project`, branch `rust/run-and-use-scrapy` (base `df2f37af`, 14 commits ahead of it, the latest `07d29b70`).
Sources: `HANDOFF.md` Scrapy row, `DECISIONS_FOR_REVIEW.md` merge-train (Scrapy), `_handoff/Scrapy.md`.
Status key: TODO = mine to do, OWNER = needs a decision or merge from the owner, DONE = proven locally.

## Open PRs, in merge order
1. Merge queue, already in order (all CI pending billing): #1732 stage3 MinHash, #1733 stage4 chunker, #1734 stage2 metrics, #1735 stage1 sitemap loader, #1736 stage2 citations, #1737 stage3 LSH index (on #1732), #1738 stage4 deterministic core (on #1737), #1739 stage1 content policy (on #1738). OWNER merges.
2. PR #1740 `rust/stage2-events` (pushed at df2f37af, not a draft). Flag-off ports; merge after #1732 to #1739 once the owner decides the Scrapy stack. OWNER.
3. This branch `rust/run-and-use-scrapy` (14 new commits: run-and-use fixes, bridge process reuse, parity fixes, Windows platform fixes, the review fixes). Push and PR are OWNER-only. Stack it on #1740 after the owner's decision.

## Not in Rust, or not verified
1. Owner decision on the Scrapy stack (HANDOFF: "Next: owner's decision on the Scrapy stack"). OWNER.
2. Full-stack crawl with Kafka and Redis (flag-on): DONE with fakes. The repo's fakeredis and the in-memory Kafka producer (fake_kafka.py) were used, against the localhost fixture on 127.0.0.1:8781. Flag-off and flag-on ScoutSpider crawls both finished (exit 0). For the 20,013 URLs both runs reached, the records are identical after dropping per-run fields (queued_at, crawl_job_id). The stage-1 error sets differ (1210 vs 1189 URLs; 72 in common) because the page-count cutoff stops each run at a different point; not proven equal. Stage-2 events flag: `run_events.py` 19 pages, 0 diffs.
3. Stage 4 entity summarization, batch loop and drain: DONE / DECIDED 2026-12-13. Clustering and entity sentences ported flag-off (`STAGE4_RUST_ENTITY`); the models, date parsing and the I/O batch loops stay in Python, reasons in `docs/RUST_SCOPE.md`. PR #1755.
4. Stage 1 spiders: DECIDED 2026-12-13. The last pure rule (`content_hint`) is ported flag-off (`UTILS_RUST_URL_PROCESSOR`); the Scrapy spider classes stay in Python (platform: Scrapy/Twisted), reasons in `docs/RUST_SCOPE.md`. A Rust crawl engine would be a rewrite, OWNER call. PR #1755.
5. Pedantic lints: 74 `# Panics`/`# Errors` doc sections and about 25 numeric casts. DECIDED 2026-12-09: not a correctness item; deferred as an owner-optional follow-up (DECISIONS_FOR_REVIEW.md).
6. Python parity: the logged `test_entrypoints_are_executable` failures are stale: the test skips the mode check off POSIX. Re-run 2026-12-09: `tests/unit/test_fixed_bug_regressions.py` 11 passed on Windows. DONE.
7. Stage 2 rule flags (`STAGE2_RUST_QUEUE_RULES`, `_RETRY_RULES`, `_CLAIM_RULES`, `_SPLIT_RULES`, `_JITTER_RULES`, `_BODY_RULES`): DONE 2026-12-13 on the PC. All six crates: fmt, clippy `--release --all-targets -D warnings` and `cargo test --release` clean; binaries built. Each parity suite run with its flag on and its `*_BIN`: queue 5, retry 4, claim 4, split 5, jitter 6, body 9 passed (33/33). Pointing `*_BIN` at a missing file fails the Rust-backed cases (2/2/2/3/4/6), so the suites do exercise the binaries. The stage-2 crawl driver does not reach these rules, so a full-stack flag-on run cannot add coverage; the parity suites are the proof.
8. Pi Linux/ARM run of the Rust suites: DONE 2026-12-14. `cargo test --no-fail-fast` for each of the 52 crates (every `Scraping_project/*` crate plus `stage2_events`) on main 1d7fb7c9, Raspberry Pi (aarch64 Linux, 1 GB RAM, pi-heavy.sh at -j2, one shared target dir): all 52 exit 0, 0 failed (16:53 to 18:04 UTC). Not run there: kafka-delta-ingest (rdkafka plus deltalake is too heavy for 1 GB; it still needs a Linux build for the held PRs #1751 and #1754) and the flag-on crawl (needs Kafka and Redis; the full-stack flag-on crawl was proven on the PC, 20,013 URLs identical).
9. Windows-only failures found in this pass (SIGKILL, statvfs): fixed in 409f267b and 26cd2c54. DONE.

## Proven locally so far
- Python: the bridge and policy fuzz against Python: zero divergences (about 15,000 seeded inputs after the fixes).
- Scrapy Rust crates `stage1_keys`, `stage1_url_extractor`, `stage1_url_policy`: `cargo test` green on Windows (PC) and macOS (iMac, 2026-12-09).
- Selected Python stage-1, parity and disk-guard tests: 471 passed on Windows.

   - queue (queue_rules): PROVEN. Python parity with STAGE2_RUST_QUEUE_RULES=1 and its built binary: queue 5 passed; crate `cargo test` green on the iMac (macOS). The stage-2 crawl driver does not reach this rule, so the parity suite is the proof.
   - retry (retry_rules): PROVEN. Python parity with STAGE2_RUST_RETRY_RULES=1 and its built binary: retry 4 passed; crate `cargo test` green on the iMac (macOS). The stage-2 crawl driver does not reach this rule, so the parity suite is the proof.
   - claim (claim_rules): PROVEN. Python parity with STAGE2_RUST_CLAIM_RULES=1 and its built binary: claim 4 passed; crate `cargo test` green on the iMac (macOS). The stage-2 crawl driver does not reach this rule, so the parity suite is the proof.
   - split (split_rules): PROVEN. Python parity with STAGE2_RUST_SPLIT_RULES=1 and its built binary: split 5 passed; crate `cargo test` green on the iMac (macOS). The stage-2 crawl driver does not reach this rule, so the parity suite is the proof.
   - jitter (jitter_rules): PROVEN. Python parity with STAGE2_RUST_JITTER_RULES=1 and its built binary: jitter 6 passed; crate `cargo test` green on the iMac (macOS). The stage-2 crawl driver does not reach this rule, so the parity suite is the proof.
   - body (body_rules): PROVEN. Python parity with STAGE2_RUST_BODY_RULES=1 and its built binary: body 9 passed; crate `cargo test` green on the iMac (macOS). The stage-2 crawl driver does not reach this rule, so the parity suite is the proof.