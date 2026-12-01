# Deferred infra branches, pass 2

Verdicts for the 66 branches that the #1701 table marked Deferred. Method: for each branch, every file it adds was checked against `origin/main`, and `CHANGELOG.md` was searched for the issue number. A branch is "covered" when its added files already exist on main and/or main's CHANGELOG cites the issue. That is a signal, not a line-by-line verification. Needs-owner rows need a human to decide the design or port the larger change.

**Counts:** 0 Included (no code ported in this pass), 45 Dropped, 21 Needs owner.

| Branch | Status | Reason |
|---|---|---|
| `dx/239-342-345-379-382-482-env-compose-cli` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `feat/486-465-model-lock-profile` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `feat/788-config-env-overlay` | Needs owner | CONFIG_ENV overlay deep-merge; 3 new files absent; touches config loading |
| `feat/retention-batch-602-632-878` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/142-docker-entrypoints` | Needs owner | Stale v1 (5505-line deletions); v2 and main cover the same files |
| `fix/142-docker-entrypoints-v2` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/143-pyproject-packaging` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/144-optional-ml-ocr-extras` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/145-unify-compose-profiles` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/145-unify-compose-profiles-v2` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/146-otel-tracing` | Needs owner | Covered by #146 files only in part; OTEL worker spans not verified |
| `fix/146-otel-tracing-rebased` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/149-harden-ci` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/151-settings-use-config-yml` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/154-activity-log-xss-chart-resize` | Dropped | XSS fix covered by #906 DOM-API change already on main; chart resize tests are doc-level |
| `fix/156-metrics-honesty-defaults` | Needs owner | Dashboard error/unknown metrics state; 3 new files absent; dashboard overlaps UI owners |
| `fix/607-restore-seed-manager` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/608-register-queue-item-pipeline` | Needs owner | Restores pipelines modules that main no longer has in this shape; needs owner review of the module split |
| `fix/645-js-queue-drain` | Needs owner | JS queue drain v1; superseded in part by v2 which is covered; remaining parts need owner |
| `fix/645-js-queue-drain-v2` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/645-js-spider-queue-drain` | Needs owner | JS spider queue drain; new modules absent on main; large rewrite |
| `fix/646-hop-reconciliation-barrier` | Needs owner | Stage 2 barrier and hop reconciliation; one file of three present; needs owner |
| `fix/647-dual-discovery-dedup-handoff` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/738-stage4-chunk-overlap` | Needs owner | Stage 4 chunk overlap validation; 1 new file absent; 212-line change in stage4 code |
| `fix/787-one-concurrency-knob` | Needs owner | One concurrency knob per profile; config and settings conflict; needs owner |
| `fix/906-910-cc-safe-activity-metrics-config` | Dropped | #906 DOM-API activity rows already on main (CHANGELOG) |
| `fix/945-title-connection-state` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/948-pipeline-contract` | Needs owner | Authoritative hop table and drift check; 2 new files absent; needs owner |
| `fix/962-activity-live-announce` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/975-sticky-refresh-bar` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/976-stage-card-active` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/977-routing-legend` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/978-activity-seed` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/982-forced-colors` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/983-chartjs-fallback` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/issue-1052-scrapy` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/issue-1097-scrapy` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/issue-1101-scrapy` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/issue-1103-scrapy` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/issue-1104-scrapy` | Needs owner | Helm resource profiles: 2 of 3 new files present, ci-helm.yml still conflicts; needs owner |
| `fix/issue-215-scrapy` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/issue-216-scrapy` | Dropped | Redis HA docs cited in CHANGELOG (#216) on main |
| `fix/issue-243-scrapy` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/issue-264-scrapy` | Dropped | Redis capacity doc already on main; DEPLOYMENT section is doc-only |
| `fix/issue-474-scrapy` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/issue-478-scrapy` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/issue-487-scrapy` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/issue-501-scrapy` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/issue-528-scrapy` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/issue-534-scrapy` | Dropped | Deletes 655 lines of root doc; looks destructive and out of date |
| `fix/issue-545-scrapy` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/issue-568-scrapy` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/issue-581-scrapy` | Dropped | Labeler areas and bug-template labels already present on main |
| `fix/issue-624-scrapy` | Needs owner | Separate Kafka consumer groups; 3 new files absent; touches Kafka config |
| `fix/issue-630-scrapy` | Needs owner | Optional JS-spider screenshots; 3 new files absent; new deps surface |
| `fix/issue-642-scrapy` | Needs owner | Faculty directory parser; 22 new files absent; large feature |
| `fix/issue-643-scrapy` | Needs owner | RSS/Atom feed ingest; 5 new files absent; large feature |
| `fix/issue-644-scrapy` | Needs owner | Playwright Chromium image target and CI smoke; 3 new files absent; touches Docker and CI |
| `fix/issue-648-scrapy` | Needs owner | Calendar event stubs in Stage 2; 2 new files absent; needs owner |
| `fix/issue-763-scrapy` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/issue-769-scrapy` | Dropped | Covered on main: every file the branch adds is already present and/or CHANGELOG cites the issue (not line-verified) |
| `fix/issue-820-scrapy` | Dropped | Optional Stage 4 install doc; conflicts in README and Makefile; owner decision |
| `fix/issue-842-scrapy` | Dropped | Emoji-removal and layout-test edits; cosmetic and touches tests; owner decision |
| `swarm2/spec-03` | Needs owner | Crawl minutes ballpark; 3 new files absent; cost model needs owner |
| `swarm2/test-kafka-01` | Needs owner | Kafka golden-fixture contract tests; 4 new files absent; needs owner |
| `test/contracts-623-659-667-668-686` | Needs owner | Versioned hand-off contracts and recorded fixtures; 7 new files absent; large |
