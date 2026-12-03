#!/usr/bin/env python3
"""Unified Pipeline CLI - Single entry point for all operations

Provides commands for running Scrapy, orchestrating the full pipeline,
and handling operational utilities from one tool.

Commands:
  scrapy      Run Scrapy spiders (simple Docker entrypoint)
  pipeline    Run full multi-stage pipeline
  setup       Download and validate models
  drain       Drain Delta Lake tables
  export      Export Delta Lake data
  health      Check pipeline health
"""

#!/usr/bin/env python3
"""Unified Pipeline CLI - Single entry point for all operations

Provides commands for running Scrapy, orchestrating the full pipeline,
and handling operational utilities from one tool.

Commands:
  scrapy      Run Scrapy spiders (simple Docker entrypoint)
  pipeline    Run full multi-stage pipeline
  setup       Download and validate models
  drain       Drain Delta Lake tables
  export      Export Delta Lake data
  health      Check pipeline health
"""

import argparse
import asyncio
import logging
import os
import signal
import sys
from pathlib import Path

# Add src to path
sys.path.insert(0, str(Path(__file__).parent))

# Setup logging: same human format by default; LOG_FORMAT=json for Loki (#238), with
# stage/worker_id/crawl_job_id correlation fields on every line (#466).
from src.utils.logging_config import configure_logging  # noqa: E402

configure_logging("cli")
logger = logging.getLogger(__name__)


# ============================================================================
# SCRAPY COMMAND (Docker entrypoint)
# ============================================================================


def _gate_experimental_spiders(names, opt_in: bool) -> bool:
    """Warn for lab spiders; refuse unless --experimental / ENABLE_EXPERIMENTAL_SPIDERS (#391/#442).

    Returns True when the run may proceed. On opt-in the env var is exported so
    the spider's own from_crawler gate (src/stage1/experimental/gate.py) agrees.
    """
    from src.stage1.experimental.gate import EXPERIMENTAL_SPIDERS, FLAG, experimental_enabled, warning_text

    lab = [n for n in (names or []) if n in EXPERIMENTAL_SPIDERS]
    if not lab:
        return True
    for name in lab:
        print(f"WARNING: {warning_text(name)}", file=sys.stderr)
    if opt_in or experimental_enabled():
        os.environ[FLAG] = "1"
        return True
    print(
        f"Refusing to run experimental spider(s) {', '.join(lab)}: pass --experimental "
        f"or set {FLAG}=1. Supported production spider: scout.",
        file=sys.stderr,
    )
    return False


def _run_spiders(spider_names) -> int:
    """Crawl the named spiders in one reactor and return the process exit code (#1559).

    0: every crawl finished, or stopped on a closespider_* limit.
    1: a crawl raised, logged an ERROR, ended on another finish_reason, or was interrupted.
    2: a spider name is not registered. Checked before the reactor starts, so it never hangs.
    """
    from scrapy.crawler import CrawlerRunner
    from scrapy.spiderloader import SpiderLoader
    from scrapy.utils.log import configure_logging
    from scrapy.utils.project import get_project_settings
    from scrapy.utils.reactor import install_reactor
    from twisted.internet import defer

    settings = get_project_settings()
    configure_logging(settings)
    # Install the project's reactor before anything imports twisted.internet.reactor;
    # importing it first installs the platform default and Scrapy then refuses to run.
    install_reactor(settings.get("TWISTED_REACTOR") or "twisted.internet.asyncioreactor.AsyncioSelectorReactor")
    from twisted.internet import reactor

    available = SpiderLoader.from_settings(settings).list()
    unknown = [name for name in spider_names if name not in available]
    if unknown:
        print(
            f"Unknown spider(s): {', '.join(unknown)}. Available: {', '.join(sorted(available))}",
            file=sys.stderr,
        )
        return 2

    logger.info(f"Spiders to run: {', '.join(spider_names)}")
    runner = CrawlerRunner(settings)
    failures = []
    finished = []

    def signal_handler(signum, frame):
        logger.info(f"Received {signal.Signals(signum).name}, shutting down...")
        if reactor.running:
            reactor.callFromThread(reactor.stop)

    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)

    @defer.inlineCallbacks
    def crawl_all():
        crawlers = [runner.create_crawler(name) for name in spider_names]
        logger.info("Starting spiders...")
        # consumeErrors keeps a failed crawl from being logged as an unhandled error; it is read below.
        results = yield defer.DeferredList([runner.crawl(c) for c in crawlers], consumeErrors=True)
        for crawler, (ok, value) in zip(crawlers, results):
            name = crawler.spidercls.name
            reason = crawler.stats.get_value("finish_reason")
            # Scrapy logs a spider whose start_requests raises as ERROR and still finishes, so count ERRORs too.
            errors = crawler.stats.get_value("log_count/ERROR", 0)
            if not ok:
                failures.append(name)
                logger.error(f"Spider {name} raised: {value.getErrorMessage()}")
            elif errors:
                failures.append(name)
                logger.error(f"Spider {name} logged {errors} error(s) (finish_reason={reason})")
            elif reason != "finished" and not str(reason).startswith("closespider_"):
                failures.append(name)
                logger.error(f"Spider {name} ended with finish_reason={reason}")
            else:
                logger.info(f"Spider {name} completed (finish_reason={reason})")

    def on_error(failure):
        failures.append("startup")
        logger.error(f"Crawl failed: {failure.getErrorMessage()}")

    def stop_reactor(_):
        finished.append(True)
        if reactor.running:
            reactor.stop()

    # callWhenRunning, not a direct call: the crawl is scheduled inside the reactor, and stop_reactor always runs.
    reactor.callWhenRunning(lambda: crawl_all().addErrback(on_error).addBoth(stop_reactor))
    reactor.run()

    if not finished:
        logger.error("Crawl interrupted before all spiders finished")
        return 1
    if failures:
        logger.error(f"Failed spider(s): {', '.join(failures)}")
        return 1
    logger.info("All spiders completed")
    return 0


def cmd_scrapy(args):
    """Run Scrapy spiders using CrawlerRunner (Docker entrypoint)."""
    if not _gate_experimental_spiders(args.spiders, getattr(args, "experimental", False)):
        sys.exit(2)
    if getattr(args, "seed_set", None):
        _attach_seed_set(args.seed_set)
    sys.exit(_run_spiders(args.spiders or ["scout"]))


def _seed_sets_registry():
    from src.common.seed_sets import SeedSetRegistry

    return SeedSetRegistry(Path(__file__).parent / "data" / "ops" / "seed_sets.json")


def _attach_seed_set(name):
    """Seed the lake from a named seed set for this job and stamp its last-used time (#431)."""
    from src.lakehouse import SeedManager, get_lakehouse_manager

    registry = _seed_sets_registry()
    try:
        seed_set = registry.get(name)
    except KeyError as exc:
        raise SystemExit(str(exc))
    result = SeedManager(get_lakehouse_manager()).add_urls_to_seeds(
        seed_set.urls, source_url=f"seed_set:{name}", source_spider="seed_set"
    )
    registry.mark_used(name)
    logger.info(f"Attached seed set {name} ({seed_set.url_count} URL(s)): {result}")


def cmd_deep_dive(args):
    """Run the deep dive spider for thorough, respectful crawling."""
    if not _gate_experimental_spiders(["deep_dive"], getattr(args, "experimental", False)):
        sys.exit(2)
    sys.exit(_run_spiders(["deep_dive"]))


# ============================================================================
# PIPELINE COMMAND (multi-stage pipeline)
# ============================================================================


async def run_scrapy_crawler():
    """Run Scrapy crawler async."""
    logger.info("Stage 1: Scrapy Discovery")
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "scrapy",
        "crawl",
        "scout",
        cwd=str(Path(__file__).parent),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )

    async def log_stream(stream, prefix):
        async for line in stream:
            logger.info(f"[{prefix}] {line.decode(errors='ignore').strip()}")

    await asyncio.gather(log_stream(process.stdout, "SCRAPY"), log_stream(process.stderr, "SCRAPY-ERR"))
    await process.wait()
    logger.info(f"Scrapy finished: {process.returncode}")


async def run_stage2_workers(num_workers=100, batch_size=200):
    """Run Stage 2 analytics."""
    from src.stage2.stage2_worker import Stage2Worker

    logger.info(f"Stage 2: {num_workers} workers")
    worker = Stage2Worker(max_concurrent=num_workers, batch_size=batch_size)
    await worker.run()


async def run_stage3_workers(num_workers=50, batch_size=100):
    """Run Stage 3 summarization."""
    from src.stage3.stage3_worker import Stage3Worker

    logger.info(f"Stage 3: {num_workers} workers")
    worker = Stage3Worker(max_concurrent=num_workers, batch_size=batch_size)
    await worker.run()


def cmd_pipeline(args):
    """Run full multi-stage pipeline."""

    async def run():
        logger.info("🚀 Starting Multi-Stage Pipeline")

        # Stage 1: Discovery
        if not args.skip_stage1:
            await run_scrapy_crawler()

        # Stage 2: Analytics
        if not args.skip_stage2:
            await run_stage2_workers(num_workers=args.stage2_workers, batch_size=args.stage2_batch)

        # Stage 3: Summarization
        if not args.skip_stage3:
            await run_stage3_workers(num_workers=args.stage3_workers, batch_size=args.stage3_batch)

        logger.info("✅ Pipeline Complete")

    asyncio.run(run())


# ============================================================================
# UTILITY COMMANDS
# ============================================================================


def cmd_drain(args):
    """Drain Delta Lake tables."""
    # drain_lake.py moved under scripts/ (#568). Import name is unchanged.
    sys.path.insert(0, str(Path(__file__).resolve().parent / "scripts"))
    from drain_lake import drain_tables

    logger.info("Draining Delta Lake...")
    drain_tables()


def cmd_scoring_export(args):
    """Write a daily URL-scoring Parquet snapshot (#1103). Offline; no crawl and no lake."""
    from src.common.scoring_snapshot import run_cli

    code = run_cli(args)
    if code:
        raise SystemExit(code)


def cmd_export(args):
    """Export Delta Lake tables."""
    from src.lakehouse.lakehouse_manager import get_delta_manager

    manager = get_delta_manager()

    if args.table:
        logger.info(f"Exporting table: {args.table}")
        result = manager.export(args.table, args.output, format=args.format)
        if "error" in result:
            raise RuntimeError(f"Export failed for table {args.table}: {result['error']}")
        logger.info(f"✅ Exported to {result.get('path')}")
    else:
        logger.info(f"Exporting all tables to: {args.output}")
        results = manager.export_all(args.output, format=args.format)
        has_errors = False
        for r in results:
            if "error" in r:
                logger.warning(f"  ✗ {r['table']}: {r['error']}")
                has_errors = True
            else:
                logger.info(f"  ✓ {r['table']}: {r['rows']} rows, {r['size_mb']:.2f} MB")

        if has_errors:
            raise RuntimeError("One or more table exports failed.")


def cmd_health(args):
    """Check pipeline health."""
    from src.lakehouse.lakehouse_manager import get_delta_manager

    manager = get_delta_manager()

    logger.info("Pipeline Health Check")
    logger.info("=" * 60)

    tables = manager.list_tables()
    for table in tables:
        status = "✓" if table["exists"] else "✗"
        logger.info(f"{status} {table['name']}: {table['row_count']} rows, {table['parquet_files']} files")

    logger.info("=" * 60)


def cmd_setup(args):
    """Download pinned models and verify them against models.lock.json (#486). Fails closed."""
    from src.utils.model_integrity import DEFAULT_LOCK, ModelIntegrityError, setup_models

    lock = Path(args.lock) if getattr(args, "lock", None) else DEFAULT_LOCK
    mode = "Verifying cached" if args.verify_only else "Downloading + verifying"
    logger.info(f"{mode} models pinned in {lock}")
    try:
        results = setup_models(lock, download=not args.verify_only, only=args.model or None)
    except ModelIntegrityError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
    for r in results:
        logger.info(f"verified {r.repo_id}@{r.revision[:10]} ({r.path})")
    logger.info(f"Setup complete: {len(results)} model(s) verified")


def cmd_reset(args):
    """Reset Delta Lake tables and re-seed from CSV."""
    import hashlib

    import pandas as pd

    from src.core.constants import DELTA_LAKE
    from src.lakehouse.lakehouse_manager import get_delta_manager
    from src.lakehouse.seed_preflight import confirm_seed_load, select_seeds
    from src.utils.destructive_guard import guard_flags, guarded_lake_wipe

    # Read the seed CSV before the wipe so the large-load check can run first (#453).
    csv_path = Path(__file__).parent / "data" / "raw" / "uconn_urls.csv"
    if not csv_path.exists():
        logger.error(f"Seed file not found: {csv_path}")
        return

    logger.info(f"Loading seed URLs from: {csv_path}")
    df = pd.read_csv(csv_path, header=None, names=["url"])

    # Add url_hash column
    df["url_hash"] = df["url"].apply(lambda url: hashlib.sha256(url.encode("utf-8")).hexdigest())
    df["added_at"] = pd.Timestamp.now().isoformat()

    seed_records = df.to_dict("records")
    flags = guard_flags(args)
    if flags["confirm"]:
        # Preflight before the wipe: a declined or non-interactive large load leaves the lake untouched.
        keep = confirm_seed_load(
            len(seed_records),
            sample=getattr(args, "sample", None),
            assume_yes=flags["assume_yes"],
            interactive=sys.stdin.isatty(),
        )
        if keep is None:
            sys.exit(1)
        seed_records = select_seeds(seed_records, keep)

    logger.info("🔥 RESETTING DELTA LAKE...")
    # Dry-run unless --confirm; dual confirmation; production break-glass; audited (#522, #573, #576).
    decision = guarded_lake_wipe(DELTA_LAKE, args, action="wipe the Delta lake and re-seed")
    if not decision.proceed:
        sys.exit(decision.exit_code)
    logger.info("✅ Delta Lake wiped")

    # Recreate Delta Lake manager (will recreate directories)
    logger.info("Recreating Delta Lake structure...")
    manager = get_delta_manager()
    logger.info("✅ Delta Lake structure recreated")

    # Re-seed from CSV
    logger.info(f"Seeding {len(seed_records)} URLs...")

    manager.write("seed_urls", seed_records, mode="overwrite", async_write=False)
    logger.info("✅ Seed URLs loaded")
    logger.info("🎉 Reset complete!")


def cmd_clean(args):
    """Clean temporary files and caches."""
    import shutil

    logger.info("🧹 Cleaning temporary files...")

    cleaned = []

    # Find and delete __pycache__ directories
    for pycache in Path(__file__).parent.rglob("__pycache__"):
        shutil.rmtree(pycache)
        cleaned.append(str(pycache))

    # Find and delete .pyc files
    for pyc_file in Path(__file__).parent.rglob("*.pyc"):
        pyc_file.unlink()
        cleaned.append(str(pyc_file))

    # Find and delete .DS_Store files (macOS)
    for ds_store in Path(__file__).parent.rglob(".DS_Store"):
        ds_store.unlink()
        cleaned.append(str(ds_store))

    # Clean Scrapy .scrapy directories
    for scrapy_dir in Path(__file__).parent.rglob(".scrapy"):
        if scrapy_dir.is_dir():
            shutil.rmtree(scrapy_dir)
            cleaned.append(str(scrapy_dir))

    logger.info(f"✅ Cleaned {len(cleaned)} files/directories")
    if args.verbose:
        for item in cleaned[:20]:  # Show first 20
            logger.info(f"  - {item}")
        if len(cleaned) > 20:
            logger.info(f"  ... and {len(cleaned) - 20} more")


def cmd_validate(args):
    """Validate Delta Lake tables."""
    from src.lakehouse.lakehouse_manager import get_delta_manager

    logger.info("🔍 Validating Delta Lake tables...")
    manager = get_delta_manager()

    tables = manager.list_tables()
    issues = []

    for table in tables:
        logger.info(f"\nValidating: {table['name']}")
        logger.info(f"  Exists: {table['exists']}")
        logger.info(f"  Row count: {table['row_count']}")
        logger.info(f"  Parquet files: {table['parquet_files']}")

        # Check for issues
        if table["exists"] and table["row_count"] == 0:
            issue = f"{table['name']}: Table exists but has 0 rows"
            issues.append(issue)
            logger.warning(f"  ⚠️  {issue}")

        if table["parquet_files"] > 0 and not table["exists"]:
            issue = f"{table['name']}: Has parquet files but no Delta log"
            issues.append(issue)
            logger.warning(f"  ⚠️  {issue}")

        if "error" in table:
            issue = f"{table['name']}: Error reading table - {table['error']}"
            issues.append(issue)
            logger.error(f"  ❌ {issue}")

        # Sample data validation
        if table["exists"] and table["row_count"] > 0:
            try:
                sample = manager.read(table["name"])[:5]  # Read first 5 records
                if sample:
                    logger.info(f"  Sample record keys: {list(sample[0].keys())}")
                    logger.info("  ✅ Schema appears valid")
                else:
                    issue = f"{table['name']}: Could not read sample data"
                    issues.append(issue)
                    logger.warning(f"  ⚠️  {issue}")
            except Exception as e:
                issue = f"{table['name']}: Error reading sample - {str(e)}"
                issues.append(issue)
                logger.error(f"  ❌ {issue}")

    logger.info("\n" + "=" * 60)
    if issues:
        logger.warning(f"⚠️  Found {len(issues)} issues:")
        for issue in issues:
            logger.warning(f"  - {issue}")
    else:
        logger.info("✅ All tables validated successfully!")
    logger.info("=" * 60)



def cmd_data_gc(args):
    """TTL GC for crawl artifacts (logs/cache/temp). Dry-run by default."""
    from src.common.crawl_artifact_gc import apply_gc, format_report, plan_gc

    base = Path(__file__).parent
    report = plan_gc(base_dir=base, ttl_days=args.ttl_days, roots=args.roots)
    if args.apply:
        if args.dry_run:
            logger.error("Pass --apply without --dry-run to delete (or omit --dry-run).")
            # still allow --apply alone
        report = apply_gc(report)
    else:
        report.dry_run = True
    print(format_report(report, verbose=args.verbose))
    logger.info(
        "[monitoring] crawl_artifact_gc mode=%s files=%d bytes=%d deleted_files=%d",
        "apply" if args.apply else "dry-run",
        report.total_files,
        report.total_bytes,
        report.deleted_files,
    )



def cmd_ml(args):
    """ML ops (#422): export low-confidence ZSC records for human labeling."""
    if args.ml_command != "review-export":
        raise SystemExit("unknown ml command")
    import os
    import uuid

    from confluent_kafka import Consumer

    from src.ml_service import export_low_confidence

    topic = args.topic or os.getenv("ZSC_LOW_CONF_TOPIC", "low_confidence_review")
    consumer = Consumer(
        {
            "bootstrap.servers": os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"),
            # Throwaway group + no commits: an export never moves anyone's offsets.
            "group.id": f"zsc-review-export-{uuid.uuid4().hex[:8]}",
            "auto.offset.reset": "earliest",
            "enable.auto.commit": False,
        }
    )
    consumer.subscribe([topic])
    try:
        n = export_low_confidence(consumer, Path(args.output), max_records=args.limit, idle_timeout=args.idle_timeout)
    finally:
        consumer.close()
    print(f"wrote {n} low-confidence record(s) from {topic} to {args.output}")


def cmd_queue_gc(args):
    """Delete expired completed/failed rows from the stage queue tables (#754)."""
    from src.lakehouse.lakehouse_manager import LakehouseManager

    manager = LakehouseManager(start_workers=False)
    hours = args.retention_hours if args.retention_hours is not None else manager.queue_retention_hours
    if not hours or hours <= 0:
        logger.error("Queue retention is disabled (delta_lake.queue_retention_hours <= 0).")
        return 1
    results = manager.gc_all_queues(
        hours, archive=not args.no_archive, dry_run=args.dry_run, vacuum=not args.dry_run
    )
    verb = "would delete" if args.dry_run else "deleted"
    for res in results:
        n = res["matched"] if args.dry_run else res["deleted"]
        extra = f" (skipped: {res['skipped']})" if res["skipped"] else ""
        print(f"{res['table']}: {verb} {n} rows older than {hours}h{extra}")
    return 0


def cmd_lake_vacuum(args):
    """Preview (default) or apply Delta vacuum with per-table retention tiers (#602, #632)."""
    from src.lakehouse.lakehouse_manager import LakehouseManager

    manager = LakehouseManager(start_workers=False)
    tables = [args.table] if args.table else list(manager.tables)
    total_files = total_bytes = 0
    for table in tables:
        hours = args.retention_hours if args.retention_hours is not None else manager.retention_hours_for(table)
        preview = manager.vacuum_preview(table, hours)
        total_files += len(preview["files"])
        total_bytes += preview["bytes"]
        print(f"{table}: {len(preview['files'])} files, {preview['bytes']} bytes older than {hours}h")
        if args.verbose:
            for f in preview["files"]:
                print(f"    {f}")
        if args.apply and preview["files"]:
            manager._vacuum_table(table, hours, enforce_retention_duration=hours >= 168)
    verb = "Reclaimed" if args.apply else "Would reclaim (preview; pass --apply to delete)"
    print(f"{verb}: {total_files} files, {total_bytes} bytes")


def cmd_offsite(args):
    """Review offsite candidates: list / accept / reject / promote / gc (#878)."""
    from src.lakehouse.lakehouse_manager import LakehouseManager
    from src.lakehouse.offsite_review import OffsiteReview

    review = OffsiteReview(LakehouseManager(start_workers=False))
    if args.action == "list":
        for e in review.summary():
            if args.status and e["status"] != args.status:
                continue
            print(f"{e['status']:9} {e['sightings']:4}x  {e['external_url']}  (last seen {e['last_seen']})")
        print(review.counts())
    elif args.action in ("accept", "reject"):
        status = "accepted" if args.action == "accept" else "rejected"
        print(f"{review.set_status(args.urls, status)} rows marked {status}")
    elif args.action == "promote":
        promoted = review.promote_accepted()
        print(f"Promoted {len(promoted)} URLs to seeds")
    elif args.action == "gc":
        print(review.gc(dry_run=args.dry_run))


def cmd_seed_set(args):
    """Named seed sets (#431): create, import from a data/raw CSV, list, delete."""
    registry = _seed_sets_registry()
    try:
        if args.seed_set_command == "list":
            rows = registry.list_sets()
            for s in rows:
                print(f"{s.name}  {s.url_count} URL(s)  last_used={s.last_used_at or 'never'}  source={s.source}")
            print(f"{len(rows)} seed set(s)")
        elif args.seed_set_command == "create":
            seed_set, rejected = registry.create(args.name, args.urls)
            print(f"created {seed_set.name} ({seed_set.url_count} URL(s), {rejected} rejected)")
        elif args.seed_set_command == "import":
            seed_set, rejected = registry.import_csv(args.name, args.csv)
            print(f"imported {seed_set.name} ({seed_set.url_count} URL(s), {rejected} rejected)")
        elif args.seed_set_command == "delete":
            seed_set = registry.delete(args.name)
            print(f"deleted {seed_set.name} ({seed_set.url_count} URL(s))")
    except (KeyError, ValueError, FileNotFoundError) as exc:
        raise SystemExit(str(exc))


def cmd_seeds(args):
    """List/add/disable seed URLs with append-only audit log."""
    from src.common.seed_ops import SeedRegistry

    base = Path(__file__).parent / "data" / "ops"
    registry = SeedRegistry(base / "seeds.json", base / "seed_audit.jsonl")
    if args.seeds_command == "list":
        rows = registry.list_seeds(include_disabled=not args.active_only)
        for r in rows:
            print(f"{r.status:8}  {r.updated_at}  {r.url}")
        print(f"{len(rows)} seed(s)")
        return
    if args.seeds_command == "add":
        rec = registry.add(args.url, note=args.note or "", actor=args.actor)
        print(f"added {rec.url} ({rec.status})")
        return
    if args.seeds_command == "disable":
        rec = registry.disable(args.url, actor=args.actor)
        print(f"disabled {rec.url}")
        return
    if args.seeds_command == "audit":
        for row in registry.read_audit(limit=args.limit):
            print(row)
        return
    raise SystemExit("unknown seeds command")


def cmd_url_policy(args):
    """Add/remove URL allow and block rules on the Redis overlay (#633)."""
    import json as _json

    from src.stage1.url_policy import UrlPolicy

    policy = UrlPolicy.from_config()
    command = args.url_policy_command
    if command == "list":
        print(_json.dumps(policy.snapshot(), indent=2))
        return
    if command == "audit":
        for row in policy.audit(limit=args.limit):
            print(_json.dumps(row))
        return
    try:
        if command == "add":
            changed = policy.add(args.kind, args.pattern, actor=args.actor, reason=args.reason or "")
        elif command == "remove":
            changed = policy.remove(args.kind, args.pattern, actor=args.actor, reason=args.reason or "")
        else:
            raise SystemExit("unknown url-policy command")
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    if changed:
        print(
            f"{command} {args.kind} {args.pattern} "
            f"(workers reload within {policy.reload_seconds:g}s)"
        )
    else:
        print(f"unchanged {args.kind} {args.pattern}")


def cmd_killswitch(args):
    """Global crawl kill switch (#456): stops Stage 1/2 downloads cluster-wide."""
    import json as _json

    from src.utils.crawl_guard import CrawlGuard

    guard = CrawlGuard.from_config()
    sw = guard.switch
    if args.killswitch_command == "on":
        st = sw.engage(reason=args.reason, actor=args.actor)
        print(f"KILL SWITCH ENGAGED by {st.actor}: {st.reason} (workers stop within {sw.check_secs:.0f}s)")
        return
    if args.killswitch_command == "off":
        sw.release(actor=args.actor, reason=args.reason or "")
        print("kill switch released")
        return
    if args.killswitch_command == "status":
        print(_json.dumps(guard.status(), indent=2, default=str))
        return
    if args.killswitch_command == "audit":
        for row in sw.audit(limit=args.limit):
            print(_json.dumps(row))
        return
    raise SystemExit("unknown killswitch command")


# ============================================================================
# MAIN CLI
# ============================================================================


_DEFAULT_PROFILE_DIR = "data/exports/profiles"


def _normalize_profile_argv(argv: list[str], commands: set[str]) -> list[str]:
    """Put optional `--profile [DIR]` before the subcommand (#465).

    The flag takes an optional directory, so `cli.py --profile pipeline` would
    store the subcommand as DIR, and `cli.py pipeline --profile` is rejected
    by argparse. A following token that is a known command or a flag means
    "use the default directory", written as `--profile=DIR` (a bare `--` is
    itself parsed as the subcommand on Python 3.11). An explicit path stays put.
    """
    if "--profile" not in argv and not any(a.startswith("--profile=") for a in argv):
        return list(argv)
    default = f"--profile={_DEFAULT_PROFILE_DIR}"
    profile: list[str] = []
    rest: list[str] = []
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--profile":
            nxt = argv[i + 1] if i + 1 < len(argv) else None
            if nxt == "--":
                profile = [default]
                i += 2
                continue
            if nxt in ("-h", "--help"):
                profile = ["--profile"]
                i += 1
                continue
            if nxt is not None and not nxt.startswith("-") and nxt not in commands:
                profile = ["--profile", nxt]
                i += 2
                continue
            profile = [default]
            i += 1
            continue
        if tok.startswith("--profile="):
            profile = [tok]
            i += 1
            continue
        rest.append(tok)
        i += 1
    return profile + rest


def cmd_stage1_job_mode(_args):
    """Print Stage 1 job-mode copy for rustmapper degraded discovery (#941). No crawl."""
    from src.stage1.rustmapper_degraded_copy import format_job_mode_text

    print(format_job_mode_text())


def main():
    """Main CLI entry point."""
    parser = argparse.ArgumentParser(
        description="Unified Pipeline CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    parser.add_argument(
        "--profile", nargs="?", const=_DEFAULT_PROFILE_DIR, default=None, metavar="DIR",
        help="Profile this run with cProfile; writes profile_<command>_<ts>.json/.pstats to DIR "
        "(default data/exports/profiles). Off by default (#465).",
    )

    subparsers = parser.add_subparsers(dest="command", help="Commands")

    # Scrapy command
    scrapy_parser = subparsers.add_parser("scrapy", help="Run Scrapy spiders")
    scrapy_parser.add_argument("--spiders", nargs="+", help="Spider names")
    scrapy_parser.add_argument(
        "--seed-set", metavar="NAME", help="Seed this run from a named seed set (see `seeds set list`) (#431)"
    )
    scrapy_parser.add_argument(
        "--experimental", action="store_true",
        help="Allow experimental spiders (javascript, deep_dive, depth); see src/stage1/experimental/README.md",
    )
    scrapy_parser.set_defaults(func=cmd_scrapy)

    # Deep dive command
    deep_dive_parser = subparsers.add_parser(
        "deep_dive", help="[EXPERIMENTAL] Run deep dive spider; requires --experimental"
    )
    deep_dive_parser.add_argument(
        "--experimental", action="store_true",
        help="Acknowledge this lab spider is unsupported (needs Redis, ~4 GB RAM)",
    )
    deep_dive_parser.set_defaults(func=cmd_deep_dive)

    # Pipeline command
    pipeline_parser = subparsers.add_parser("pipeline", help="Run full pipeline")
    pipeline_parser.add_argument("--skip-stage1", action="store_true")
    pipeline_parser.add_argument("--skip-stage2", action="store_true")
    pipeline_parser.add_argument("--skip-stage3", action="store_true")
    pipeline_parser.add_argument("--stage2-workers", type=int, default=100)
    pipeline_parser.add_argument("--stage2-batch", type=int, default=200)
    pipeline_parser.add_argument("--stage3-workers", type=int, default=50)
    pipeline_parser.add_argument("--stage3-batch", type=int, default=100)
    pipeline_parser.set_defaults(func=cmd_pipeline)

    # Drain command
    drain_parser = subparsers.add_parser("drain", help="Drain Delta Lake")
    drain_parser.set_defaults(func=cmd_drain)

    # Export command
    export_parser = subparsers.add_parser("export", help="Export Delta Lake")
    export_parser.add_argument("--table", help="Specific table to export")
    export_parser.add_argument("--output", default="exports", help="Output directory")
    export_parser.add_argument("--format", choices=["csv", "json", "parquet"], default="csv")
    export_parser.set_defaults(func=cmd_export)

    # URL-scoring Parquet snapshot for offline analysis (#1103). No crawl, no lake.
    from src.common.scoring_snapshot import add_cli_arguments

    scoring_export_parser = subparsers.add_parser(
        "scoring-export",
        help="Daily URL-scoring Parquet snapshot (data/exports/scoring_YYYYMMDD.parquet)",
    )
    add_cli_arguments(scoring_export_parser)
    scoring_export_parser.set_defaults(func=cmd_scoring_export)

    # Health command
    health_parser = subparsers.add_parser("health", help="Check health")
    health_parser.set_defaults(func=cmd_health)

    # Setup command
    setup_parser = subparsers.add_parser(
        "setup", help="Download pinned ML models and verify checksums (models.lock.json); fails closed"
    )
    setup_parser.add_argument("--verify-only", action="store_true", help="Verify the local HF cache; no download")
    setup_parser.add_argument("--model", action="append", help="Limit to a lock entry name or repo id (repeatable)")
    setup_parser.add_argument("--lock", help="Alternate lock file (default: models.lock.json)")
    setup_parser.set_defaults(func=cmd_setup)

    # Reset command
    reset_parser = subparsers.add_parser("reset", help="Reset Delta Lake and re-seed")
    reset_parser.add_argument("--force", action="store_true", help="Deprecated: same as --confirm --yes")
    from src.utils.destructive_guard import add_backup_argument, add_guard_arguments

    add_guard_arguments(reset_parser)
    add_backup_argument(reset_parser)
    reset_parser.add_argument(
        "--sample", type=int, default=None, metavar="N",
        help="Seed only N random URLs from the CSV (skips the large-load prompt, #453)",
    )
    reset_parser.set_defaults(func=cmd_reset)

    # Clean command
    clean_parser = subparsers.add_parser("clean", help="Clean temporary files")
    clean_parser.add_argument("--verbose", action="store_true", help="Show all cleaned files")
    clean_parser.set_defaults(func=cmd_clean)

    # Validate command
    validate_parser = subparsers.add_parser("validate", help="Validate Delta Lake tables")
    validate_parser.set_defaults(func=cmd_validate)

    # data gc — TTL retention for on-disk crawl artifacts (#1102)
    data_parser = subparsers.add_parser("data", help="Data / artifact operations")
    data_sub = data_parser.add_subparsers(dest="data_command")
    gc_parser = data_sub.add_parser("gc", help="TTL delete for logs/cache/temp artifacts")
    gc_parser.add_argument("--ttl-days", type=float, default=14.0, help="Delete files older than N days")
    gc_parser.add_argument(
        "--dry-run",
        action="store_true",
        default=True,
        help="Report only (default). Ignored when --apply is set.",
    )
    gc_parser.add_argument(
        "--apply",
        action="store_true",
        help="Actually delete expired files (required to mutate disk)",
    )
    gc_parser.add_argument("--verbose", action="store_true", help="List candidate paths")
    gc_parser.add_argument(
        "--roots",
        nargs="*",
        default=None,
        help="Override artifact roots relative to Scraping_project/",
    )
    gc_parser.set_defaults(func=cmd_data_gc)

    queue_gc_parser = subparsers.add_parser(
        "queue-gc", help="Delete expired completed/failed rows from stage queue tables"
    )
    queue_gc_parser.add_argument(
        "--retention-hours",
        type=float,
        default=None,
        help="Override delta_lake.queue_retention_hours",
    )
    queue_gc_parser.add_argument("--dry-run", action="store_true", help="Only count rows")
    queue_gc_parser.add_argument(
        "--no-archive", action="store_true", help="Do not copy rows to <table>_history first"
    )
    queue_gc_parser.set_defaults(func=cmd_queue_gc)

    vacuum_parser = subparsers.add_parser(
        "lake-vacuum", help="Preview (default) or apply Delta vacuum with retention tiers"
    )
    vacuum_parser.add_argument("--apply", action="store_true", help="Actually delete files")
    vacuum_parser.add_argument("--table", default=None, help="Only this table")
    vacuum_parser.add_argument("--retention-hours", type=int, default=None, help="Override the tier")
    vacuum_parser.add_argument("--verbose", action="store_true", help="List candidate files")
    vacuum_parser.set_defaults(func=cmd_lake_vacuum)

    offsite_parser = subparsers.add_parser("offsite", help="Review offsite candidates (#878)")
    offsite_parser.add_argument("action", choices=["list", "accept", "reject", "promote", "gc"])
    offsite_parser.add_argument("urls", nargs="*", help="URLs for accept/reject")
    offsite_parser.add_argument("--status", choices=["pending", "accepted", "rejected"], default=None)
    offsite_parser.add_argument("--dry-run", action="store_true", help="gc: only count")
    offsite_parser.set_defaults(func=cmd_offsite)

    # seeds — operator seed registry + audit (#1100)
    ks_parser = subparsers.add_parser("killswitch", help="Global crawl kill switch and budgets (#456)")
    ks_sub = ks_parser.add_subparsers(dest="killswitch_command", required=True)
    ks_on = ks_sub.add_parser("on", help="Stop all Stage 1/2 downloads cluster-wide")
    ks_on.add_argument("--reason", required=True)
    ks_on.add_argument("--actor", required=True)
    ks_off = ks_sub.add_parser("off", help="Release the kill switch")
    ks_off.add_argument("--actor", required=True)
    ks_off.add_argument("--reason", default="")
    ks_sub.add_parser("status", help="Show switch state and budget usage")
    ks_audit = ks_sub.add_parser("audit", help="Show recent engage/release events")
    ks_audit.add_argument("--limit", type=int, default=20)
    ks_parser.set_defaults(func=cmd_killswitch)

    # URL allow/block: YAML baseline + Redis hot overlay (#633)
    up_parser = subparsers.add_parser(
        "url-policy",
        help="Add/remove URL allow and block rules (Redis overlay, hot within reload_seconds)",
    )
    up_sub = up_parser.add_subparsers(dest="url_policy_command", required=True)
    up_add = up_sub.add_parser("add", help="Add a rule to the Redis overlay")
    up_add.add_argument("kind", choices=["block", "allow"])
    up_add.add_argument("pattern", help="Glob, URL prefix, path prefix, host/path, or host")
    up_add.add_argument("--actor", required=True)
    up_add.add_argument("--reason", default="", help="Required when kind is block")
    up_rm = up_sub.add_parser("remove", help="Remove a rule from the Redis overlay")
    up_rm.add_argument("kind", choices=["block", "allow"])
    up_rm.add_argument("pattern")
    up_rm.add_argument("--actor", required=True)
    up_rm.add_argument("--reason", default="")
    up_sub.add_parser("list", help="Show YAML rules and the Redis overlay")
    up_audit = up_sub.add_parser("audit", help="Show recent allow/block changes")
    up_audit.add_argument("--limit", type=int, default=20)
    up_parser.set_defaults(func=cmd_url_policy)

    seeds_parser = subparsers.add_parser("seeds", help="List/add/disable seed URLs with audit log")
    seeds_sub = seeds_parser.add_subparsers(dest="seeds_command", required=True)
    seeds_list = seeds_sub.add_parser("list", help="List seeds")
    seeds_list.add_argument("--active-only", action="store_true")
    seeds_list.set_defaults(func=cmd_seeds)
    seeds_add = seeds_sub.add_parser("add", help="Add or re-enable a seed URL")
    seeds_add.add_argument("url")
    seeds_add.add_argument("--note", default="")
    seeds_add.add_argument("--actor", default="operator")
    seeds_add.set_defaults(func=cmd_seeds)
    seeds_dis = seeds_sub.add_parser("disable", help="Disable a seed without deleting")
    seeds_dis.add_argument("url")
    seeds_dis.add_argument("--actor", default="operator")
    seeds_dis.set_defaults(func=cmd_seeds)
    seeds_audit = seeds_sub.add_parser("audit", help="Show recent audit log rows")
    seeds_audit.add_argument("--limit", type=int, default=50)
    seeds_audit.set_defaults(func=cmd_seeds)
    seed_set_parser = seeds_sub.add_parser("set", help="Named, reusable seed sets (#431)")
    seed_set_sub = seed_set_parser.add_subparsers(dest="seed_set_command", required=True)
    seed_set_sub.add_parser("list", help="List seed sets with URL count and last-used time").set_defaults(
        func=cmd_seed_set
    )
    seed_set_create = seed_set_sub.add_parser("create", help="Create a seed set from URLs")
    seed_set_create.add_argument("name")
    seed_set_create.add_argument("urls", nargs="+")
    seed_set_create.set_defaults(func=cmd_seed_set)
    seed_set_import = seed_set_sub.add_parser("import", help="Create a seed set from a CSV under data/raw/")
    seed_set_import.add_argument("name")
    seed_set_import.add_argument("csv", help="Path to a CSV under data/raw/ (one URL per line)")
    seed_set_import.set_defaults(func=cmd_seed_set)
    seed_set_delete = seed_set_sub.add_parser("delete", help="Delete a seed set")
    seed_set_delete.add_argument("name")
    seed_set_delete.set_defaults(func=cmd_seed_set)

    ml_parser = subparsers.add_parser("ml", help="ML service operations")
    ml_sub = ml_parser.add_subparsers(dest="ml_command", required=True)
    ml_export = ml_sub.add_parser("review-export", help="Dump low-confidence ZSC records to JSONL (#422)")
    ml_export.add_argument("--output", default="exports/low_confidence_review.jsonl")
    ml_export.add_argument("--limit", type=int, default=1000, help="Max records to export")
    ml_export.add_argument("--topic", default=None, help="Default: $ZSC_LOW_CONF_TOPIC or low_confidence_review")
    ml_export.add_argument("--idle-timeout", type=float, default=5.0, help="Stop after N seconds without messages")
    ml_parser.set_defaults(func=cmd_ml)

    # Stage 1 job mode: operator copy only. Does not crawl (#941).
    from src.stage1.rustmapper_degraded_copy import format_job_mode_text

    stage1_parser = subparsers.add_parser(
        "stage1",
        help="Stage 1 job mode: rustmapper degraded-discovery copy (no crawl)",
    )
    stage1_sub = stage1_parser.add_subparsers(dest="stage1_command")
    job_mode_parser = stage1_sub.add_parser(
        "job-mode",
        help="Print status strings and next actions for abort, fallback Python, and resume data-dir",
        description=format_job_mode_text(),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    job_mode_parser.set_defaults(func=cmd_stage1_job_mode)

    # Parse and execute. `--profile` is optional-DIR, so normalize before argparse
    # can swallow the subcommand or reject the flag when it follows the command.
    args = parser.parse_args(_normalize_profile_argv(sys.argv[1:], set(subparsers.choices)))

    if not args.command:
        parser.print_help()
        sys.exit(1)

    if not hasattr(args, "func"):
        # A command group without its subcommand (e.g. `cli.py data`): show that group's
        # usage and exit 2 like any other argparse usage error, not a logged traceback (#297).
        subparsers.choices[args.command].print_help(sys.stderr)
        sys.exit(2)

    # Schema-check config.yml before any command. --help already exited in argparse.
    # --profile stays opt-in and is unchanged (#465); model lock checks stay in setup (#486).
    try:
        from src.utils.validation import ConfigValidationError, validate_startup_config

        validate_startup_config()
    except ConfigValidationError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)

    try:
        if args.profile:
            from src.utils.profiler import run_profiled

            run_profiled(lambda: args.func(args), label=args.command, out_dir=args.profile)
        else:
            args.func(args)
        sys.exit(0)
    except KeyboardInterrupt:
        logger.warning("Interrupted")
        sys.exit(130)
    except Exception as e:
        logger.error(f"Error: {e}", exc_info=True)
        sys.exit(1)


if __name__ == "__main__":
    main()
