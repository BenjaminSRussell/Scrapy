import logging
import os
import queue
import re
import signal
import sys
import threading
import time
from collections import deque
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, TypeAlias

from src.core.config import Config
from src.core.schemas import SCHEMA_REGISTRY
from src.schemas import TombstoneRecord
from src.core.schemas import DEFAULT_TENANT_ID, TENANT_ID_COLUMN
from src.scrapy_prometheus import (
    DELTA_MANAGER_CONTEXT_ENTER_TOTAL,
    DELTA_MANAGER_CONTEXT_EXIT_TOTAL,
    DELTA_MANAGER_SHUTDOWN_DURATION_SECONDS,
    DELTA_MANAGER_SHUTDOWN_TOTAL,
)
from src.utils.disk_guard import VolumeStatus, check_volume

try:
    import pyarrow as pa
    import pyarrow.csv as pa_csv
    import pyarrow.parquet as pq
    from deltalake import DeltaTable, WriterProperties, write_deltalake

    DELTA_AVAILABLE = True
except ImportError:
    DELTA_AVAILABLE = False
    DeltaTable = None  # type: ignore
    write_deltalake = None
    WriterProperties = None  # type: ignore
    pa = None
    pa_csv = None
    pq = None

logger = logging.getLogger(__name__)

CAST_QUARANTINE_TABLE = "cast_quarantine"
# Rows of domain-partitioned tables whose URL has no usable host (#458). They
# used to be written under domain="unknown", one hot, skewed partition.
DOMAIN_QUARANTINE_TABLE = "domain_quarantine"
CastMode: TypeAlias = Literal["strict", "coerce"]

try:  # cast failures by table/column (#818)
    from prometheus_client import Counter as _Counter

    DELTA_CAST_FAILURES = _Counter(
        "delta_cast_failures_total",
        "Values that failed to cast to the cached Arrow schema, by table and column.",
        ["table", "column"],
    )
except Exception:  # prometheus_client missing or metric already registered
    DELTA_CAST_FAILURES = None

try:  # undomainable rows quarantined instead of partitioned as "unknown" (#458)
    from prometheus_client import Counter as _DCounter

    DELTA_UNKNOWN_DOMAIN = _DCounter(
        "delta_unknown_domain_rows_total",
        "Rows for domain-partitioned tables quarantined because their URL has no usable host.",
        ["table"],
    )
except Exception:  # prometheus_client missing or metric already registered
    DELTA_UNKNOWN_DOMAIN = None

try:  # partition drift (#261) and undeclared tables (#433)
    from prometheus_client import Counter as _PCounter
    from prometheus_client import Gauge as _PGauge

    DELTA_PARTITION_DRIFT = _PGauge(
        "delta_partition_config_drift",
        "1 when a table's partition columns differ from delta_lake.partitions (existing layout is kept).",
        ["table"],
    )
    DELTA_UNDECLARED_WRITES = _PCounter(
        "delta_undeclared_table_writes_total",
        "Writes/merges addressed to a table not declared in config (warned or rejected).",
        ["table", "action"],
    )
except Exception:  # prometheus_client missing or metric already registered
    DELTA_PARTITION_DRIFT = None
    DELTA_UNDECLARED_WRITES = None

try:  # async write durability (#225) and queue backpressure (#167)
    from prometheus_client import Counter as _WCounter
    from prometheus_client import Gauge as _WGauge

    DELTA_WRITE_FAILURES = _WCounter(
        "delta_write_failures_total",
        "Failed Delta write attempts, by table and outcome (retry|spilled|lost: spill also failed).",
        ["table", "outcome"],
    )
    DELTA_WRITE_QUEUE_FULL = _WCounter(
        "delta_write_queue_full_total",
        "Async writes that hit a full write queue and were spilled instead of blocking.",
        ["table"],
    )
    DELTA_WRITE_QUEUE_DEPTH = _WGauge(
        "delta_write_queue_depth", "Batches waiting in the async Delta write queue."
    )
except Exception:
    DELTA_WRITE_FAILURES = DELTA_WRITE_QUEUE_FULL = DELTA_WRITE_QUEUE_DEPTH = None

try:  # lake volume watermarks (#561): the DeltaVolumeLow alert reads these
    from prometheus_client import Gauge as _VGauge

    DELTA_VOLUME_FREE_PERCENT = _VGauge(
        "lakehouse_volume_free_percent", "Free space (percent of blocks) on the lake volume, for non-root users."
    )
    DELTA_VOLUME_FREE_INODES_PERCENT = _VGauge(
        "lakehouse_volume_free_inodes_percent", "Free inodes (percent) on the lake volume, for non-root users."
    )
except Exception:
    DELTA_VOLUME_FREE_PERCENT = DELTA_VOLUME_FREE_INODES_PERCENT = None

try:  # Delta log checkpoints (#274)
    from prometheus_client import Counter as _CCounter

    DELTA_CHECKPOINTS = _CCounter(
        "delta_checkpoints_total",
        "Explicit Delta log checkpoints, by table and outcome (created|failed).",
        ["table", "outcome"],
    )
except Exception:
    DELTA_CHECKPOINTS = None

try:  # stage queue row GC (#754)
    from prometheus_client import Counter as _QCounter
    from prometheus_client import Gauge as _QGauge

    DELTA_QUEUE_ROWS = _QGauge(
        "delta_queue_rows",
        "Rows in stage queue Delta tables by status (refreshed by each queue GC pass).",
        ["table", "status"],
    )
    DELTA_QUEUE_ROWS_GC = _QCounter(
        "delta_queue_rows_gc_total",
        "Terminal (completed/failed) queue rows removed by retention GC.",
        ["table"],
    )
except Exception:
    DELTA_QUEUE_ROWS = DELTA_QUEUE_ROWS_GC = None

# #754: queue tables whose terminal rows are garbage-collected after a TTL.
QUEUE_TABLES: tuple[str, ...] = ("stage2_queue", "js_spider_queue", "stage4_large_docs")
TERMINAL_QUEUE_STATUSES: tuple[str, ...] = ("completed", "failed")
QUEUE_STATUSES: tuple[str, ...] = ("pending", "processing", "completed", "failed")
QUEUE_HISTORY_SUFFIX = "_history"

SPILL_DIR_NAME = "_write_spill"
CHECKPOINT_INTERVAL_PROPERTY = "delta.checkpointInterval"


def last_checkpoint_version(table_path: Path) -> int | None:
    """Version recorded in ``_delta_log/_last_checkpoint``, or None if absent/unreadable."""
    import json as _json

    marker = Path(table_path) / "_delta_log" / "_last_checkpoint"
    try:
        return int(_json.loads(marker.read_text())["version"])
    except (OSError, ValueError, KeyError, TypeError):
        return None

# merge_into (#169): real Delta MERGE, retried on optimistic-concurrency conflicts.
MERGE_MAX_ATTEMPTS = 6
MERGE_RETRY_BACKOFF_SECONDS = 0.05

try:
    from prometheus_client import Counter as _MCounter

    DELTA_MERGE_FAILURES = _MCounter(
        "delta_merge_failures_total",
        "merge_into calls that failed after retries (nothing committed), by table.",
        ["table"],
    )
except Exception:
    DELTA_MERGE_FAILURES = None


def _dedupe_by_key(rows: list[dict[str, Any]], keys: list[str]) -> list[dict[str, Any]]:
    """Keep the last row per key; MERGE rejects multiple source rows matching one target row."""
    by_key: dict[tuple, dict[str, Any]] = {}
    for row in rows:
        by_key[tuple(row.get(k) for k in keys)] = row
    return list(by_key.values())


def _source_table(rows: list[dict[str, Any]], target_schema: Any) -> Any:
    """Arrow table for ``rows``, casting columns the target already has to its types."""
    columns: list[str] = []
    for row in rows:
        for col in row:
            if col not in columns:
                columns.append(col)
    target_types = {f.name: f.type for f in target_schema}
    arrays = []
    for col in columns:
        arr = pa.array([row.get(col) for row in rows])
        want = target_types.get(col)
        if want is not None and arr.type != want:
            try:
                arr = arr.cast(want)
            except (pa.ArrowInvalid, pa.ArrowNotImplementedError):
                pass  # let MERGE report the mismatch
        arrays.append(arr)
    return pa.Table.from_arrays(arrays, names=columns)


def cast_rows_to_schema(
    rows: list[dict[str, Any]], schema: Any, mode: str = "strict"
) -> tuple[Any, list[dict[str, Any]], list[dict[str, Any]]]:
    """Build an Arrow table for ``rows`` under ``schema`` without poisoning the batch (#818).

    Fast path: one vectorized cast per column. If any column fails, each row is
    cast individually. ``strict`` drops rows with any bad value; ``coerce``
    nulls bad values in nullable columns and keeps the row (non-nullable
    failures are still dropped).

    Returns ``(table_or_None, kept_rows, failures)``. Each failure carries the
    row index, column, value, error and the row itself.
    """
    columns = {f.name: [row.get(f.name) for row in rows] for f in schema}
    # Non-nullable (required) fields must never be null-filled (#226).
    required_ok = all(v is not None for f in schema if not f.nullable for v in columns[f.name])
    if required_ok:
        try:
            arrays = [pa.array(columns[f.name], type=f.type) for f in schema]
            return pa.Table.from_arrays(arrays, schema=schema), rows, []
        except (pa.ArrowInvalid, pa.ArrowTypeError, TypeError, ValueError, OverflowError):
            pass

    kept: list[dict[str, Any]] = []
    failures: list[dict[str, Any]] = []
    for idx, row in enumerate(rows):
        fixed = dict(row)
        drop = False
        for f in schema:
            value = row.get(f.name)
            if value is None and not f.nullable:
                failures.append(
                    {
                        "row_index": idx,
                        "column": f.name,
                        "value": None,
                        "error": "required (non-nullable) field is missing or null",
                        "row": row,
                    }
                )
                drop = True
                continue
            try:
                pa.array([value], type=f.type)
            except (pa.ArrowInvalid, pa.ArrowTypeError, TypeError, ValueError, OverflowError) as e:
                failures.append(
                    {"row_index": idx, "column": f.name, "value": value, "error": str(e), "row": row}
                )
                if mode == "coerce" and f.nullable:
                    fixed[f.name] = None
                else:
                    drop = True
        if not drop:
            kept.append(fixed)

    if not kept:
        return None, [], failures
    arrays = [pa.array([r.get(f.name) for r in kept], type=f.type) for f in schema]
    return pa.Table.from_arrays(arrays, schema=schema), kept, failures


def evolve_table(table: Any, rows: list[dict[str, Any]], known: set[str]) -> tuple[Any, list[str]]:
    """Append columns present in ``rows`` but not in ``known`` (additive evolution, #229).

    Types are inferred from the batch. Columns that are null in every row carry
    no data and no usable type, so they are skipped until a value shows up.
    Returns ``(table, added_column_names)``.
    """
    new_cols: list[str] = []
    for row in rows:
        for col in row:
            if col not in known and col not in new_cols:
                new_cols.append(col)
    added: list[str] = []
    for col in new_cols:
        arr = pa.array([row.get(col) for row in rows])
        if pa.types.is_null(arr.type):
            continue
        table = table.append_column(col, arr)
        added.append(col)
    return table, added


def infer_table(rows: list[dict[str, Any]]) -> Any:
    """Arrow table inferred from ``rows``, dropping all-null (untyped) columns."""
    table = pa.Table.from_pylist(rows)
    keep = [name for name, typ in zip(table.column_names, table.schema.types) if not pa.types.is_null(typ)]
    return table.select(keep)


# Same alphabet as site ids (#191): safe in a Delta predicate, no colon or whitespace.
_TENANT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_BAD_TENANT_LOGGED: set[str] = set()


def _warn_bad_tenant(value: str) -> None:
    if value in _BAD_TENANT_LOGGED:
        return
    _BAD_TENANT_LOGGED.add(value)
    logger.warning(
        "tenant_id %r does not match %s; using %r (#670)",
        value,
        _TENANT_ID_RE.pattern,
        DEFAULT_TENANT_ID,
    )


def resolve_profile_tenant_id(explicit: str | None = None) -> str:
    """Tenant stamped on new lake rows and used by the query helper (#670).

    Precedence: a non-empty ``explicit`` argument, else the ``DELTA_TENANT_ID``
    environment variable, else ``delta_lake.tenant_id`` in the crawl profile,
    else ``default``. A blank or pattern-invalid value is ``default`` so a bad
    setting cannot block a write or inject predicate metacharacters.
    """
    if explicit is not None and str(explicit).strip():
        candidate = str(explicit).strip()
    else:
        env = os.getenv("DELTA_TENANT_ID")
        if env and env.strip():
            candidate = env.strip()
        else:
            try:
                configured = Config.get_instance().get("delta_lake.tenant_id", DEFAULT_TENANT_ID)
            except Exception:
                configured = DEFAULT_TENANT_ID
            candidate = str(configured).strip() if configured is not None else ""
    if candidate and _TENANT_ID_RE.fullmatch(candidate):
        return candidate
    if candidate:
        _warn_bad_tenant(candidate)
    return DEFAULT_TENANT_ID


def _stamp_tenant_id(records: list[dict[str, Any]], tenant_id: str | None = None) -> str:
    """Fill missing ``tenant_id`` in place. A non-empty valid value already on the row wins."""
    tenant = resolve_profile_tenant_id(tenant_id)
    for record in records:
        raw = record.get(TENANT_ID_COLUMN)
        if isinstance(raw, str) and raw.strip():
            chosen = raw.strip()
            if _TENANT_ID_RE.fullmatch(chosen):
                record[TENANT_ID_COLUMN] = chosen
                continue
            _warn_bad_tenant(chosen)
        record[TENANT_ID_COLUMN] = tenant
    return tenant


def filter_rows_by_tenant(
    rows: list[dict[str, Any]],
    tenant_id: str | None = None,
    *,
    include_legacy: bool | None = None,
) -> list[dict[str, Any]]:
    """Keep rows for one tenant (#670).

    ``tenant_id`` defaults to :func:`resolve_profile_tenant_id`. Rows with a
    null, missing, or blank ``tenant_id`` were written before the column
    existed. They are included only when ``include_legacy`` is true, which
    defaults to true for ``default`` and false for any other tenant. The
    column is not a partition key; this filters already-scanned rows.
    """
    tenant = resolve_profile_tenant_id(tenant_id)
    if include_legacy is None:
        include_legacy = tenant == DEFAULT_TENANT_ID
    kept: list[dict[str, Any]] = []
    for row in rows:
        raw = row.get(TENANT_ID_COLUMN)
        if not isinstance(raw, str) or not raw.strip():
            if include_legacy:
                kept.append(row)
            continue
        if raw.strip() == tenant:
            kept.append(row)
    return kept


def apply_tenant_read(
    reader: Any,
    table_name: str,
    tenant_id: str | None = None,
    *,
    include_legacy: bool | None = None,
    **kwargs: Any,
) -> list[dict]:
    """``reader.read`` then :func:`filter_rows_by_tenant`.

    ``columns`` is applied after the tenant check so a projection that omits
    ``tenant_id`` still works, including on tables that do not have the column
    yet (those rows are legacy nulls).
    """
    columns = kwargs.pop("columns", None)
    rows = reader.read(table_name, **kwargs)
    filtered = filter_rows_by_tenant(rows, tenant_id, include_legacy=include_legacy)
    if not columns:
        return filtered
    return [{col: row.get(col) for col in columns} for row in filtered]


def _with_nullable_tenant(table: Any) -> Any:
    """Force ``tenant_id`` to a nullable string so evolution can add it (#670).

    Inference marks the column non-nullable when every new row has a value.
    Delta cannot add a required column onto files that lack it.
    """
    if pa is None or TENANT_ID_COLUMN not in getattr(table, "column_names", ()):
        return table
    idx = table.schema.get_field_index(TENANT_ID_COLUMN)
    field = table.schema.field(idx)
    if field.nullable and pa.types.is_string(field.type):
        return table
    updated = table.schema.set(idx, pa.field(TENANT_ID_COLUMN, pa.string(), nullable=True))
    return table.cast(updated)


try:  # schema evolution visibility (#226)
    from prometheus_client import Counter as _SCounter

    DELTA_SCHEMA_EVOLUTIONS = _SCounter(
        "delta_schema_evolutions_total",
        "Columns added to a Delta table by additive schema evolution, by table.",
        ["table"],
    )
except Exception:
    DELTA_SCHEMA_EVOLUTIONS = None

try:  # explicit destructive schema replacement (#509)
    from prometheus_client import Counter as _SOCounter

    DELTA_SCHEMA_OVERWRITES = _SOCounter(
        "delta_schema_overwrites_total",
        "Writes that replaced a Delta table's schema (explicit schema_overwrite=True), by table.",
        ["table"],
    )
except Exception:
    DELTA_SCHEMA_OVERWRITES = None

try:  # optimize/vacuum vs concurrent writers (#702)
    from prometheus_client import Counter as _MCCounter

    DELTA_MAINTENANCE_CONFLICTS = _MCCounter(
        "delta_maintenance_conflicts_total",
        "Delta maintenance commits (compact/z_order/vacuum) that lost a concurrent-commit race and were retried.",
        ["table", "operation"],
    )
except Exception:
    DELTA_MAINTENANCE_CONFLICTS = None


def metadata_row_count(table: Any) -> int | None:
    """Exact row count from the Delta log's per-file ``num_records`` stats (#372).

    Returns None when any live file lacks stats (caller falls back to parquet
    footers). Assumes no deletion vectors, which delta-rs does not write.
    """
    # delta-rs panics in get_add_actions() when a table has no live files (e.g.
    # after a full DELETE) and the panic poisons the table handle, so ask first.
    if not table.file_uris():
        return 0
    actions = pa.table(table.get_add_actions(flatten=True))
    if actions.num_rows == 0:
        return 0
    if "num_records" not in actions.column_names:
        return None
    counts = actions.column("num_records")
    if counts.null_count:
        return None
    return int(sum(counts.to_pylist()))  # one entry per data file


class MissingColumnsError(ValueError):
    """A read named columns the table (at that version) doesn't have (#301).

    Subclasses ValueError, as pyarrow's ArrowInvalid does, so existing ``except ValueError``
    callers keep working. The message names the table, the version and the missing columns
    instead of dumping the whole Arrow schema.
    """

    def __init__(self, table_name: str, missing: list[str], available: list[str], version: int | None):
        at = f" at version {version}" if version is not None else ""
        super().__init__(f"{table_name}{at} has no column(s) {missing}; available: {available}")
        self.table_name = table_name
        self.missing = missing
        self.available = available
        self.version = version


def _filter_columns(filters: Any) -> set[str] | None:
    """Column names referenced by DNF filters ``[(col, op, val)]`` / ``[[(...)], [(...)]]``.

    Returns None for anything else (e.g. a pyarrow expression): those aren't validated here.
    """
    if not filters:
        return set()
    if not isinstance(filters, (list, tuple)):
        return None
    first = filters[0]
    nested = isinstance(first, (list, tuple)) and bool(first) and isinstance(first[0], (list, tuple))
    groups = filters if nested else [filters]
    names: set[str] = set()
    for group in groups:
        for clause in group:
            if not (isinstance(clause, (list, tuple)) and len(clause) == 3 and isinstance(clause[0], str)):
                return None
            names.add(clause[0])
    return names


PARTITIONED_TABLES = {"stage1_discovery", "stage2_page_analysis"}

# #261/#236/#268: partition keys per table come from config.yml
# (delta_lake.partitions). Two derived keys are filled in on write:
#   domain - registrable domain of the row's url (#251/#458)
#   date   - YYYY-MM-DD of the row's event time; same column name and format
#            as kafka-delta-ingest's `date` partition (#268)
# Partitioning is fixed when a table is created: an existing table keeps the
# columns recorded in its _delta_log (see _effective_partitions), so editing
# config never breaks writes to an existing lake. docs/DELTA_PARTITIONING.md
DEFAULT_PARTITIONS: dict[str, list[str]] = {name: ["domain"] for name in sorted(PARTITIONED_TABLES)}
DATE_PARTITION_COLUMN = "date"
DEFAULT_DATE_SOURCE_FIELDS = ("scraped_at_utc", "discovered_at", "processed_at", "created_at", "_ingestion_time")
_ISO_DAY = re.compile(r"^(\d{4}-\d{2}-\d{2})")
UNDECLARED_TABLE_MODES = ("warn", "reject")

_partition_settings_cache: tuple[dict[str, list[str]], tuple[str, ...]] | None = None


def partition_settings(config: Any = None) -> tuple[dict[str, list[str]], tuple[str, ...]]:
    """``(partitions per table, date source fields)`` from ``delta_lake.*`` config.

    ``delta_lake.partitions`` replaces DEFAULT_PARTITIONS when present; a table
    mapped to ``[]`` (or absent) is unpartitioned. Raises ValueError on a
    malformed mapping so a typo fails at startup, not on the first write.
    """
    global _partition_settings_cache
    if config is None and _partition_settings_cache is not None:
        return _partition_settings_cache
    cfg = config if config is not None else Config.get_instance()
    raw = cfg.get("delta_lake.partitions", None)
    partitions: dict[str, list[str]] = {k: list(v) for k, v in DEFAULT_PARTITIONS.items()}
    if raw is not None:
        if not isinstance(raw, dict):
            raise ValueError("delta_lake.partitions must map table name -> list of column names")
        partitions = {}
        for table, cols in raw.items():
            if cols is None or cols == []:
                continue
            if isinstance(cols, str):
                cols = [cols]
            if not isinstance(cols, list) or not all(isinstance(c, str) and c.strip() for c in cols):
                raise ValueError(f"delta_lake.partitions.{table} must be a list of column names, got {cols!r}")
            if len(set(cols)) != len(cols):
                raise ValueError(f"delta_lake.partitions.{table} repeats a column: {cols!r}")
            partitions[str(table)] = [c.strip() for c in cols]
    sources = cfg.get("delta_lake.date_partition_source_fields", None) or DEFAULT_DATE_SOURCE_FIELDS
    if isinstance(sources, str):
        sources = [sources]
    result = (partitions, tuple(str(f) for f in sources))
    if config is None:
        _partition_settings_cache = result
    return result


def reset_partition_settings() -> None:
    """Forget cached partition config (tests / config reload)."""
    global _partition_settings_cache
    _partition_settings_cache = None


def _partition_columns(table_name: str) -> list[str] | None:
    """Configured partition columns for a NEW ``table_name`` (None = unpartitioned)."""
    cols = partition_settings()[0].get(table_name)
    return list(cols) if cols else None


def _iso_day(value: Any) -> str | None:
    """``YYYY-MM-DD`` for a datetime/date/epoch/ISO string, else None."""
    from datetime import date  # local: keeps the module's datetime import line untouched
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return (value.astimezone(UTC) if value.tzinfo else value).date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, int | float):
        seconds = value / 1000 if value > 1e11 else value  # epoch millis
        try:
            return datetime.fromtimestamp(seconds, UTC).date().isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    match = _ISO_DAY.match(str(value).strip())
    if not match:
        return None
    try:
        return date.fromisoformat(match.group(1)).isoformat()
    except ValueError:
        return None


def partition_date(record: dict[str, Any], source_fields: tuple[str, ...] = DEFAULT_DATE_SOURCE_FIELDS) -> str:
    """The ``date`` partition value: day of the first usable event-time field (#268).

    Like kafka-delta-ingest this is the ``YYYY-MM-DD`` prefix of the timestamp
    (``scraped_at_utc`` first); falls back to today (UTC) so a row is never
    written with a null/garbage partition.
    """
    for field in source_fields:
        day = _iso_day(record.get(field))
        if day is not None:
            return day
    return datetime.now(UTC).date().isoformat()


def partition_domain(url: Any) -> str | None:
    """Partition key for an http(s) URL, or None when it has no usable host (#458).

    registrable_domain() returns "unknown" for empty/unparsable input and passes
    other junk through (``"not a url"`` -> ``"not a url"``, ``mailto:x`` ->
    ``"mailto"``), so non-http(s) or host-less URLs are rejected here first.
    """
    from urllib.parse import urlparse

    from src.utils.validation import registrable_domain

    value = str(url or "").strip()
    try:
        parsed = urlparse(value)
        host = parsed.hostname
    except ValueError:
        return None
    if parsed.scheme not in ("http", "https") or not host:
        return None
    domain = registrable_domain(value)
    return None if not domain or domain == "unknown" else domain


WriteMode: TypeAlias = Literal["append", "overwrite", "error", "ignore"]
WriteTask: TypeAlias = tuple[str, list[dict[str, Any]], WriteMode]
# (task_type, table_name, retention_hours); retention_hours is only used by "vacuum".
MaintenanceTask: TypeAlias = tuple[str, str, int]

# Z-order columns per table (#272); override with delta_lake.z_order_columns.
DEFAULT_Z_ORDER_COLUMNS: dict[str, list[str]] = {
    "stage1_discovery": ["url_hash", "discovered_at"],
    "stage2_page_analysis": ["url_hash", "processed_at"],
}

try:
    from prometheus_client import Counter as _OptCounter

    DELTA_OPTIMIZE_SKIPPED = _OptCounter(
        "delta_optimize_skipped_total",
        "Optimize steps skipped or failed, by table and reason (zorder_missing_columns|zorder_failed|compact_failed).",
        ["table", "reason"],
    )
except Exception:  # prometheus_client missing or metric already registered
    DELTA_OPTIMIZE_SKIPPED = None


def _z_order_config(raw: Any) -> dict[str, list[str]]:
    """Validate the configured mapping; fall back to defaults on bad input."""
    if raw is None:
        return {k: list(v) for k, v in DEFAULT_Z_ORDER_COLUMNS.items()}
    if not isinstance(raw, dict):
        logger.warning(f"delta_lake.z_order_columns must be a mapping, got {type(raw).__name__}; using defaults")
        return {k: list(v) for k, v in DEFAULT_Z_ORDER_COLUMNS.items()}
    out: dict[str, list[str]] = {}
    for table, cols in raw.items():
        if isinstance(cols, (list, tuple)) and all(isinstance(c, str) and c for c in cols):
            out[str(table)] = list(cols)
        elif cols in (None, [], ()):
            out[str(table)] = []  # explicit opt-out for this table
        else:
            logger.warning(f"Ignoring invalid z_order_columns for {table}: {cols!r}")
    return out


TRASH_DIR = "_trash"
AUDIT_DIR = "_audit"


def table_file_stats(table: Any) -> tuple[int, int]:
    """(live data files, distinct partitions) from the Delta log's add actions (#600)."""
    if not table.file_uris():  # see metadata_row_count: empty tables panic in delta-rs
        return 0, 0
    actions = pa.table(table.get_add_actions(flatten=True))
    if actions.num_rows == 0:
        return 0, 0
    part_cols = [c for c in actions.column_names if c.startswith("partition.")]
    if not part_cols:
        return actions.num_rows, 0
    keys = set(zip(*(actions.column(c).to_pylist() for c in part_cols)))
    return actions.num_rows, len(keys)

MEMORY_HISTORY_DEPTH = 10  # InMemoryBackend versions retained per table (#484)

MAINTENANCE_MAX_ATTEMPTS = 4
MAINTENANCE_RETRY_BACKOFF = 0.2  # seconds, doubled per attempt


def _maintenance_failure_reason(step: str, error: Exception) -> str:
    """``<step>_conflict`` when retries ran out on commit conflicts, else ``<step>_failed``."""
    try:
        from deltalake.exceptions import CommitFailedError
    except Exception:  # pragma: no cover
        return f"{step}_failed"
    return f"{step}_conflict" if isinstance(error, CommitFailedError) else f"{step}_failed"


EXPORT_FORMATS = ("csv", "json", "parquet")
EXPORT_DEFAULT_BATCH_SIZE = 65_536
EXPORT_BATCH_READAHEAD = 2


def _export_part_path(base: Path, index: int) -> Path:
    return base.with_name(f"{base.stem}.part-{index:05d}{base.suffix}")


class _ExportSink:
    """One export output file, written batch by batch (#373)."""

    def __init__(self, path: Path, schema: Any, format: str):
        import pyarrow as pa
        import pyarrow.csv as pa_csv
        import pyarrow.parquet as pq

        self.path = path
        self.format = format
        self.rows = 0
        self._writer: Any = None
        if format == "json":
            self._stream: Any = open(path, "w", encoding="utf-8")
        else:
            self._stream = pa.OSFile(str(path), "wb")
            if format == "csv":
                self._writer = pa_csv.CSVWriter(self._stream, schema)
            else:
                self._writer = pq.ParquetWriter(self._stream, schema, compression="ZSTD")

    def write(self, batch: Any) -> None:
        if batch.num_rows == 0:
            return
        if self.format == "json":
            text = batch.to_pandas().to_json(orient="records", lines=True)
            self._stream.write(text if text.endswith("\n") else text + "\n")
        else:
            self._writer.write_batch(batch)
        self.rows += batch.num_rows

    def bytes_written(self) -> int:
        return int(self._stream.tell())

    def close(self) -> None:
        try:
            if self._writer is not None:
                self._writer.close()
        finally:
            self._stream.close()


# #671: optional {root}/{tenant_id} layout. Off unless the flag is set, so
# existing tables stay at {root}/{table}. Applied only to a root this process
# resolved itself. An explicit constructor path is already final.
_PREFIX_ON = frozenset({"1", "true", "yes", "on"})
_PREFIX_OFF = frozenset({"0", "false", "no", "off"})


def _prefix_flag(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and not isinstance(value, bool) and value in (0, 1):
        return bool(value)
    text = str(value).strip().lower()
    if text in _PREFIX_ON:
        return True
    if text in _PREFIX_OFF:
        return False
    raise ValueError(
        "delta_lake.tenant_path_prefix must be true or false "
        f"(env DELTA_TENANT_PATH_PREFIX), got {value!r}"
    )


def tenant_path_prefix_enabled(config: Any | None = None) -> bool:
    """True when tables should live under ``{root}/{tenant_id}`` (#671)."""
    raw = os.getenv("DELTA_TENANT_PATH_PREFIX")
    if raw is not None and raw.strip() != "":
        return _prefix_flag(raw)
    if config is None:
        config = Config.get_instance()
    return _prefix_flag(config.get("delta_lake.tenant_path_prefix", False))


def resolve_delta_tenant_id() -> str:
    """Directory segment for the prefix. Same id Redis seen-sets use (#191)."""
    from src.utils.redis import resolve_site_id

    try:
        return resolve_site_id()
    except ValueError as exc:
        raise ValueError(
            f"{exc} Refusing to use it as a Delta directory name (#671)."
        ) from exc


def tenant_lake_layout(root: str | Path, config: Any | None = None) -> tuple[Path, str | None]:
    """``(directory, tenant id)``. The id is None when the prefix flag is off."""
    path = Path(root)
    if not tenant_path_prefix_enabled(config):
        return path, None
    tenant = resolve_delta_tenant_id()
    return path / tenant, tenant


class LakehouseManager:

    def __init__(self, base_path: str | None = None, start_workers: bool = True):

        config = Config.get_instance()

        self.tenant_id: str | None = None
        if base_path is None:
            # Same contract as DeltaHelper (src/utils/delta.py): DELTA_LAKE_PATH
            # wins so compose/k8s workers and the metrics exporter share a lake.
            # #671: that resolved root may gain a /{tenant_id} segment. A caller
            # that passes base_path already chose the directory.
            root = os.getenv("DELTA_LAKE_PATH") or config.get(
                "delta_lake.base_path", "./data/delta_lake"
            )
            lake_dir, self.tenant_id = tenant_lake_layout(root, config)
            base_path = str(lake_dir)
        self.base_path = Path(base_path)
        self.base_path.mkdir(parents=True, exist_ok=True)
        if self.tenant_id is not None:
            logger.info(
                f"Delta tenant path prefix on; lake root is {self.base_path} (tenant {self.tenant_id})"
            )
        # #818: "strict" quarantines rows with uncastable values; "coerce"
        # nulls the bad value (nullable columns) and keeps the row.
        self.cast_mode = str(config.get("delta_lake.cast_mode", "strict")).lower()
        self.z_order_columns = _z_order_config(config.get("delta_lake.z_order_columns", None))

        self.tables = {
            "seed_urls": self.base_path / "seed_urls",
            "uconn_urls": self.base_path / "uconn_urls",
            "stage1_discovery": self.base_path / "stage1_discovery",
            "stage1_errors": self.base_path / "stage1_errors",
            "stage1_offsite_candidates": self.base_path / "stage1_offsite_candidates",
            "js_spider_queue": self.base_path / "js_spider_queue",
            "stage2_queue": self.base_path / "stage2_queue",
            "stage2_page_analysis": self.base_path / "stage2_page_analysis",
            "stage2_errors": self.base_path / "stage2_errors",
            "stage3_analytics": self.base_path / "stage3_analytics",
            "stage3_summaries": self.base_path / "stage3_summaries",
            "stage4_large_docs": self.base_path / "stage4_large_docs",
            "stage4_large_doc_summaries": self.base_path / "stage4_large_doc_summaries",
            "stage4_summaries": self.base_path / "stage4_summaries",
            # #433: MetadataExtractionPipeline output; declared so it gets
            # vacuum/retention and a partition policy instead of being a shadow table.
            "metadata_queue": self.base_path / "metadata_queue",
        }

        for table_path in self.tables.values():
            table_path.mkdir(parents=True, exist_ok=True)

        # #261: fail fast on a malformed delta_lake.partitions mapping.
        partitions, _ = partition_settings()
        # #433: tables a write may address without being "undeclared".
        configured_tables = config.get("delta_lake.tables", None) or {}
        self.declared_tables: set[str] = (
            set(self.tables)
            | set(partitions)
            | {CAST_QUARANTINE_TABLE, DOMAIN_QUARANTINE_TABLE}
            | {str(k) for k in configured_tables}
            | {str(v) for v in configured_tables.values() if isinstance(v, str)}
            | {str(t) for t in (config.get("delta_lake.extra_tables", None) or [])}
        )
        mode = str(
            os.getenv("DELTA_UNDECLARED_TABLES") or config.get("delta_lake.undeclared_tables", "warn")
        ).lower()
        if mode not in UNDECLARED_TABLE_MODES:
            raise ValueError(f"delta_lake.undeclared_tables must be one of {UNDECLARED_TABLE_MODES}, got {mode!r}")
        self.undeclared_tables_mode = mode

        queue_maxsize = config.get("delta_lake.queue_maxsize", 1000)
        self.write_queue: queue.Queue[WriteTask | None] = queue.Queue(maxsize=queue_maxsize)
        # #167: producers wait at most this long for queue space, then spill.
        self.queue_put_timeout = float(config.get("delta_lake.queue_put_timeout_seconds", 30))
        # #225: async writes retry this many times (exponential backoff), then spill.
        self.write_retries = max(1, int(config.get("delta_lake.write_retries", 3)))
        self.write_retry_backoff = float(config.get("delta_lake.write_retry_backoff_seconds", 0.5))
        # #561: refuse writes below these free-space / free-inode percentages.
        self.disk_min_free_percent = float(config.get("delta_lake.disk_min_free_percent", 5))
        self.disk_min_free_inodes_percent = float(config.get("delta_lake.disk_min_free_inodes_percent", 5))
        self.spill_path = self.base_path / SPILL_DIR_NAME
        # #274: delta-rs writes a log checkpoint every N commits, where N is the
        # table property delta.checkpointInterval. Keep it in sync with config.
        self.checkpoint_interval = max(1, int(config.get("delta_lake.checkpoint_interval", 100)))
        self._checkpoint_interval_synced: set[str] = set()
        # #754: TTL GC of terminal queue rows, run by the idle maintenance worker.
        self.queue_retention_hours = float(config.get("delta_lake.queue_retention_hours", 168) or 0)
        self.queue_gc_interval_s = 60.0 * float(
            config.get("delta_lake.queue_gc_interval_minutes", 60) or 0
        )
        self.queue_gc_archive = bool(config.get("delta_lake.queue_gc_archive", True))
        # #632: vacuum retention tiers ({"default": 168, "stage1_errors": 720, ...}).
        tiers = config.get("delta_lake.table_retention_hours", None) or {}
        self.table_retention_hours = {"default": 168, **{str(k): int(v) for k, v in dict(tiers).items()}}
        # #632: file DLQ entries older than this are removed by the idle maintenance worker (0 = keep).
        self.dlq_retention_days = int(config.get("delta_lake.dlq_retention_days", 30) or 0)
        self._last_queue_gc = time.monotonic()

        self.schema_cache: dict[str, Any] = {}

        # Delta Lake commits are optimistic: two threads in this process
        # writing the same table race (e.g. both try to create version 0).
        # Serialize in-process writes per table; cross-process conflicts are
        # still handled by the commit retry loop in _write_sync_locked.
        self._table_locks: dict[str, threading.Lock] = {}
        self._table_locks_guard = threading.Lock()

        self.maintenance_queue: queue.Queue[MaintenanceTask | None] = queue.Queue()

        self.worker_thread: threading.Thread | None = None
        self.maintenance_worker_thread: threading.Thread | None = None
        self.shutdown_event = threading.Event()

        self._workers_started = start_workers

        if start_workers:
            self._start_worker()
            self._start_maintenance_worker()

            # Shared process drain (#183): a signal no longer sys.exit()s from
            # inside whatever a stage worker is doing. With a worker drain loop
            # running, the loop finishes its batch and this manager's queue is
            # flushed at exit; without one (scripts), the signal flushes and
            # exits 0 immediately, as before (#166).
            from src.utils.graceful_shutdown import get_shutdown, install_signal_handlers

            get_shutdown().add_cleanup(self._drain_on_exit, name="lakehouse write queue")
            if install_signal_handlers():
                logger.info("Signal handlers registered for graceful shutdown")

    def _start_worker(self):
        self.worker_thread = threading.Thread(target=self._process_queue, daemon=True)
        self.worker_thread.start()
        logger.info("Lakehouse queue worker started")

    def _start_maintenance_worker(self):
        self.maintenance_worker_thread = threading.Thread(target=self._process_maintenance_queue, daemon=True)
        self.maintenance_worker_thread.start()
        logger.info("Lakehouse maintenance worker started")

    def _process_maintenance_queue(self):
        while not self.shutdown_event.is_set():
            try:
                task = self.maintenance_queue.get(timeout=1.0)
                if task is None:
                    break

                task_type, table_name, retention_hours = task

                try:
                    if task_type == "optimize":
                        self._optimize_table(table_name)
                    elif task_type == "vacuum":
                        self._vacuum_table(table_name, retention_hours)
                except Exception as e:
                    logger.error(f"Maintenance task failed ({task_type}): {e}", exc_info=True)
                finally:
                    self.maintenance_queue.task_done()

            except queue.Empty:
                self._volume_status()  # keep the volume gauges fresh while idle (#561)
                self._maybe_gc_queues()
                continue
            except Exception as e:
                logger.error(f"Maintenance worker error: {e}", exc_info=True)

    def _maybe_gc_queues(self) -> None:
        """Run gc_all_queues() every queue_gc_interval_minutes while idle (#754)."""
        # Interval is the switch. Queue-row GC stays off when its TTL is 0, but
        # file-DLQ and quarantine-table cleanup still run (#632).
        if self.queue_gc_interval_s <= 0:
            return
        now = time.monotonic()
        if now - self._last_queue_gc < self.queue_gc_interval_s:
            return
        self._last_queue_gc = now
        if self.queue_retention_hours > 0:
            try:
                self.gc_all_queues(self.queue_retention_hours, archive=self.queue_gc_archive)
            except Exception as e:
                logger.error(f"Queue GC failed: {e}", exc_info=True)
        self._cleanup_file_dlq()
        try:
            self.gc_quarantine_tables()
        except Exception as e:
            logger.error(f"Quarantine table GC failed: {e}", exc_info=True)
        try:
            from src.lakehouse.offsite_review import OffsiteReview

            OffsiteReview(self).gc()  # #878: stale pending / old rejected offsite candidates
        except Exception as e:
            logger.error(f"Offsite candidate GC failed: {e}", exc_info=True)

    def _cleanup_file_dlq(self) -> int:
        """Remove file-DLQ entries older than delta_lake.dlq_retention_days (#632)."""
        if self.dlq_retention_days <= 0:
            return 0
        try:
            from src.utils.dead_letter_queue import DeadLetterQueue

            removed = DeadLetterQueue().cleanup_old(days=self.dlq_retention_days)
            if removed:
                logger.info(f"[monitoring] dlq_cleanup removed={removed} days={self.dlq_retention_days}")
            return removed
        except Exception as e:
            logger.error(f"File DLQ cleanup failed: {e}", exc_info=True)
            return 0

    def gc_quarantine_tables(
        self,
        *,
        dry_run: bool = False,
        now: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Delete quarantine rows older than their tier, then vacuum that table (#632).

        Only names in ``delta_lake.table_retention_hours`` other than ``default``
        are touched, so silver and gold rows are not deleted. A full-lake vacuum
        schedule stays #266. A tier ``<= 0`` keeps every row (forensic hold).
        Rows are removed by the ``date`` partition (``YYYY-MM-DD``); a row with
        no ``date`` is kept. ``dry_run`` counts matches and writes nothing.
        """
        moment = now or datetime.now(UTC)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=UTC)
        results: list[dict[str, Any]] = []
        for table_name, raw_hours in self.table_retention_hours.items():
            if table_name == "default":
                continue
            hours = int(raw_hours)
            try:
                results.append(
                    self._gc_one_quarantine_table(table_name, hours, dry_run=dry_run, now=moment)
                )
            except Exception as e:
                logger.error(f"Quarantine GC failed for {table_name}: {e}", exc_info=True)
                results.append({
                    "table": table_name,
                    "retention_hours": hours,
                    "matched": 0,
                    "deleted": 0,
                    "vacuumed": False,
                    "skipped": f"error: {e}",
                })
        return results

    def _gc_one_quarantine_table(
        self,
        table_name: str,
        hours: int,
        *,
        dry_run: bool,
        now: datetime,
    ) -> dict[str, Any]:
        result: dict[str, Any] = {
            "table": table_name,
            "retention_hours": hours,
            "matched": 0,
            "deleted": 0,
            "vacuumed": False,
            "skipped": None,
        }
        if hours <= 0:
            result["skipped"] = "retention disabled"
            return result
        if DeltaTable is None or pa is None:
            result["skipped"] = "deltalake/pyarrow not installed"
            return result
        table_path = Path(self.tables.get(table_name) or (self.base_path / table_name))
        if not (table_path / "_delta_log").exists():
            result["skipped"] = "table does not exist"
            return result

        cutoff = (now - timedelta(hours=hours)).astimezone(UTC).strftime("%Y-%m-%d")
        dt = DeltaTable(str(table_path))
        schema = pa.schema(dt.schema().to_arrow())
        if "date" not in schema.names:
            result["skipped"] = "no date column"
        else:
            ctype = schema.field("date").type
            if not (pa.types.is_string(ctype) or pa.types.is_large_string(ctype)):
                result["skipped"] = f"unsupported date type {ctype}"
            else:
                import pyarrow.compute as pc

                column = dt.to_pyarrow_table(columns=["date"])["date"]
                mask = pc.and_(pc.is_valid(column), pc.less(column, pa.scalar(cutoff)))
                summed = pc.sum(mask.cast(pa.int64())).as_py()
                result["matched"] = int(summed or 0)
                if not dry_run and result["matched"]:
                    predicate = f"date < '{cutoff}'"
                    holder: dict[str, int] = {"n": result["matched"]}

                    def _delete(table, predicate=predicate, holder=holder):
                        metrics = table.delete(predicate) or {}
                        counted = metrics.get("num_deleted_rows")
                        if counted is not None:
                            holder["n"] = int(counted or 0)

                    self._maintenance_commit(table_name, "quarantine_gc", _delete)
                    result["deleted"] = holder["n"]
        if not dry_run:
            self._vacuum_table(table_name, hours, enforce_retention_duration=hours >= 168)
            result["vacuumed"] = True
        return result

    def _process_queue(self):
        # Drain until the shutdown sentinel (#166): batches queued before
        # shutdown() are still written, not abandoned when shutdown_event is set.
        while True:
            try:
                task = self.write_queue.get(timeout=1.0)
                if task is None:
                    self.write_queue.task_done()
                    break

                table_name, data, mode = task

                try:
                    self._write_with_retry(table_name, data, mode)
                except Exception as e:
                    # Never ack a batch that was neither written nor spilled (#225, #661).
                    logger.error(f"Writer raised for {table_name}: {e!r}; spilling batch", exc_info=True)
                    self._spill_batch(table_name, data, mode, reason=f"writer raised: {e!r}")
                finally:
                    # Acked only after the batch is written or durably spilled (#225).
                    self.write_queue.task_done()
                    if DELTA_WRITE_QUEUE_DEPTH is not None:
                        DELTA_WRITE_QUEUE_DEPTH.set(self.write_queue.qsize())

            except queue.Empty:
                if self.shutdown_event.is_set():
                    break  # sentinel was consumed by _spill_queued_batches
                continue
            except Exception as e:
                logger.error(f"Queue worker error: {e}", exc_info=True)

    def _spill_queued_batches(self, reason: str) -> int:
        """Durably spill every batch still in the write queue (#166). Returns batches spilled."""
        spilled = 0
        while True:
            try:
                task = self.write_queue.get_nowait()
            except queue.Empty:
                break
            try:
                if task is not None:
                    table_name, data, mode = task
                    self._spill_batch(table_name, data, mode, reason=reason)
                    spilled += 1
            finally:
                self.write_queue.task_done()
        if DELTA_WRITE_QUEUE_DEPTH is not None:
            DELTA_WRITE_QUEUE_DEPTH.set(self.write_queue.qsize())
        return spilled

    def _handle_writer_exception(self, e: Exception, table_name: str):
        logger.error(f"Write failed for {table_name}: {e}", exc_info=True)

    def _volume_status(self) -> VolumeStatus:
        """Lake volume free space, exported to the gauges the alert reads (#561)."""
        status = check_volume(self.base_path, self.disk_min_free_percent, self.disk_min_free_inodes_percent)
        if DELTA_VOLUME_FREE_PERCENT is not None:
            DELTA_VOLUME_FREE_PERCENT.set(status.free_percent)
            DELTA_VOLUME_FREE_INODES_PERCENT.set(status.free_inodes_percent)
        return status

    def _refuse_for_disk(self, table_name: str, rows: int) -> bool:
        """True when the lake volume is below its watermark: the batch must not be written (#561)."""
        status = self._volume_status()
        if status.shortfall is None:
            return False
        logger.error(f"[DISK] refusing {rows} rows for {table_name}: {status.shortfall}")
        if DELTA_WRITE_FAILURES is not None:
            DELTA_WRITE_FAILURES.labels(table=table_name, outcome="refused").inc()
        return True

    def _write_with_retry(
        self,
        table_name: str,
        data: list[dict[str, Any]],
        mode: Literal["append", "overwrite", "error", "ignore"],
    ) -> bool:
        """Async-path write: retry with backoff, then spill to disk (#225).

        Returns True if written. A batch is never dropped without a record:
        once retries are exhausted it is written to ``_write_spill/`` as JSONL
        (replay with ``replay_spilled_writes()``). A batch refused for low disk
        (#561) is neither retried nor spilled: the spill needs the same full volume.
        """
        if self._refuse_for_disk(table_name, len(data)):
            return False
        for attempt in range(1, self.write_retries + 1):
            try:
                written = self._write_sync(table_name, data, mode)
            except Exception as e:  # any raise is a failed attempt: retry, then spill (#661)
                logger.error(f"Write to {table_name} raised on attempt {attempt}: {e!r}")
                written = False
            if written:
                return True
            if DELTA_WRITE_FAILURES is not None:
                DELTA_WRITE_FAILURES.labels(table=table_name, outcome="retry").inc()
            if attempt < self.write_retries:
                delay = min(self.write_retry_backoff * (2 ** (attempt - 1)), 30.0)
                logger.warning(
                    f"Write to {table_name} failed (attempt {attempt}/{self.write_retries}); retrying in {delay:.2f}s"
                )
                if self.shutdown_event.wait(delay):
                    break  # shutting down: spill now rather than sleep
        self._spill_batch(table_name, data, mode, reason=f"write failed after {self.write_retries} attempts")
        return False

    def _spill_batch(
        self,
        table_name: str,
        data: list[dict[str, Any]],
        mode: str,
        reason: str,
    ) -> Path | None:
        """Durably persist a batch that could not be written (fsync'd JSONL)."""
        import json
        import uuid

        try:
            target_dir = self.spill_path / table_name
            target_dir.mkdir(parents=True, exist_ok=True)
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%f")
            path = target_dir / f"{stamp}-{uuid.uuid4().hex[:8]}.jsonl"
            tmp = path.with_suffix(".tmp")
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(json.dumps({"_spill_meta": {"table": table_name, "mode": mode, "reason": reason}}) + "\n")
                for row in data:
                    fh.write(json.dumps(row, default=str) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            tmp.replace(path)
        except Exception as e:  # last line of defence: make the loss loud
            logger.critical(f"DATA LOSS: could not spill {len(data)} rows for {table_name} ({reason}): {e}")
            if DELTA_WRITE_FAILURES is not None:
                DELTA_WRITE_FAILURES.labels(table=table_name, outcome="lost").inc()
            return None
        if DELTA_WRITE_FAILURES is not None:
            DELTA_WRITE_FAILURES.labels(table=table_name, outcome="spilled").inc()
        logger.error(f"Spilled {len(data)} rows for {table_name} to {path} ({reason})")
        return path

    def replay_spilled_writes(self, table_name: str | None = None) -> dict[str, int]:
        """Re-write spilled batches; files are deleted only after a successful write."""
        import json

        replayed = {"files": 0, "rows": 0, "failed": 0}
        if not self.spill_path.is_dir():
            return replayed
        dirs = [self.spill_path / table_name] if table_name else sorted(self.spill_path.iterdir())
        for table_dir in dirs:
            if not table_dir.is_dir():
                continue
            for path in sorted(table_dir.glob("*.jsonl")):
                lines = path.read_text(encoding="utf-8").splitlines()
                if not lines:
                    path.unlink()
                    continue
                meta = json.loads(lines[0]).get("_spill_meta", {})
                rows = [json.loads(line) for line in lines[1:] if line.strip()]
                if self._write_sync(meta.get("table", table_dir.name), rows, meta.get("mode", "append")):
                    path.unlink()
                    replayed["files"] += 1
                    replayed["rows"] += len(rows)
                else:
                    replayed["failed"] += 1
        return replayed

    def _table_lock(self, table_name: str) -> threading.Lock:
        with self._table_locks_guard:
            lock = self._table_locks.get(table_name)
            if lock is None:
                lock = self._table_locks[table_name] = threading.Lock()
            return lock

    def _write_sync(
        self,
        table_name: str,
        data: list[dict[str, Any]],
        mode: Literal["append", "overwrite", "error", "ignore"] = "append",
        schema_overwrite: bool = False,
    ) -> bool:
        """Write synchronously. Returns False if the write failed (logged, not raised).

        Rows whose ``url_hash`` is under an active GDPR tombstone are dropped
        (#688). A tombstone read error fails open so a bad log cannot halt writes.
        """
        if not data:
            return True
        from src.lakehouse.gdpr_erasure import suppress_reingest

        data = suppress_reingest(self.base_path, table_name, data)
        if not data:
            return True
        if self._refuse_for_disk(table_name, len(data)):  # fail closed below the watermark (#561)
            return False
        with self._table_lock(table_name):
            return self._write_sync_locked(table_name, data, mode, schema_overwrite=schema_overwrite)

    @staticmethod
    def _enrich_records(
        table_name: str, data: list[dict[str, Any]], partitions: list[str] | None | Literal["config"] = "config"
    ) -> list[dict[str, Any]]:
        """Add partition keys and ingestion metadata in place (write and merge paths).

        ``partitions`` are the table's effective partition columns (default:
        the configured ones). For domain-partitioned tables, rows whose URL has
        no usable host are removed from ``data`` and returned, to be
        quarantined (#458) rather than written to a skewed domain="unknown"
        partition. For date-partitioned tables ``date`` is derived (#268).
        Every row gets ``tenant_id`` from the crawl profile when the caller
        did not set one (#670), including rows that are about to be quarantined.
        """
        if partitions == "config":
            partitions = _partition_columns(table_name)
        partitions = partitions or []
        _stamp_tenant_id(data)
        undomainable: list[dict[str, Any]] = []
        if "domain" in partitions:
            # Partition key: public-suffix-aware registrable domain (#251).
            kept: list[dict[str, Any]] = []
            for record in data:
                if record.get("domain") in (None, "", "unknown"):
                    record.pop("domain", None)
                    try:
                        domain = partition_domain(record.get("url"))
                    except Exception:
                        domain = None
                    if domain is None:
                        undomainable.append(record)
                        continue
                    record["domain"] = domain
                kept.append(record)
            data[:] = kept

        date_sources = partition_settings()[1] if DATE_PARTITION_COLUMN in partitions else ()
        for record in data:
            if "_ingestion_time" not in record:
                record["_ingestion_time"] = datetime.now(UTC).isoformat()
            if "_stage" not in record:
                record["_stage"] = table_name
            if date_sources:
                day = _iso_day(record.get(DATE_PARTITION_COLUMN))
                record[DATE_PARTITION_COLUMN] = day or partition_date(record, date_sources)
        return undomainable

    def _effective_partitions(self, table_name: str, table_path: Path) -> list[str] | None:
        """Partition columns a write must use: the existing table's, else the configured ones.

        delta-rs rejects a write whose partition_by differs from the table's
        ("Specified table partitioning does not match"), and cannot
        repartition in place, so a config change must never be applied to an
        existing table (#261). Drift is logged once and exported as
        ``delta_partition_config_drift{table}``; see docs/DELTA_PARTITIONING.md.
        """
        configured = _partition_columns(table_name)
        if not (table_path / "_delta_log").exists():
            return configured
        cache: dict[str, list[str] | None] = self.__dict__.setdefault("_partition_cache", {})
        if table_name in cache:
            return cache[table_name]
        try:
            existing = list(DeltaTable(str(table_path)).metadata().partition_columns) or None
        except Exception as e:  # unreadable log: let the write surface the real error
            logger.debug(f"[PARTITION] could not read partition columns of {table_name}: {e}")
            return configured
        drift = existing != configured
        if drift:
            logger.warning(
                f"[PARTITION] {table_name} is partitioned by {existing or []} but delta_lake.partitions "
                f"says {configured or []}; keeping the existing layout (see docs/DELTA_PARTITIONING.md)"
            )
        if DELTA_PARTITION_DRIFT is not None:
            DELTA_PARTITION_DRIFT.labels(table=table_name).set(1 if drift else 0)
        cache[table_name] = existing
        return existing

    def partition_report(self) -> dict[str, dict[str, Any]]:
        """Per table: configured vs existing partition columns (#236 migration aid)."""
        report: dict[str, dict[str, Any]] = {}
        names = set(self.tables) | set(partition_settings()[0])
        for name in sorted(names):
            path = self.tables.get(name) or self.base_path / name
            exists = (path / "_delta_log").exists()
            configured = _partition_columns(name) or []
            existing = (self._effective_partitions(name, path) or []) if exists else None
            report[name] = {
                "configured": configured,
                "existing": existing,
                "drift": exists and existing != configured,
            }
        return report

    def _undeclared_table_allowed(self, table_name: str) -> bool:
        """#433: warn about (or, in reject mode, refuse) writes to undeclared tables."""
        declared = getattr(self, "declared_tables", None)
        if declared is None or table_name in declared:
            return True
        reject = getattr(self, "undeclared_tables_mode", "warn") == "reject"
        if DELTA_UNDECLARED_WRITES is not None:
            DELTA_UNDECLARED_WRITES.labels(table=table_name, action="rejected" if reject else "warned").inc()
        warned: set[str] = self.__dict__.setdefault("_undeclared_warned", set())
        if reject:
            logger.error(
                f"[TABLES] write to undeclared table {table_name!r} rejected "
                "(declare it in delta_lake.tables or delta_lake.extra_tables)"
            )
            return False
        if table_name not in warned:
            warned.add(table_name)
            logger.warning(
                f"[TABLES] {table_name!r} is not declared in delta_lake.tables/extra_tables; "
                "it has no retention or partition policy (#433)"
            )
        return True

    def _quarantine_undomainable(self, table_name: str, rows: list[dict[str, Any]]) -> bool:
        """Count, log and park rows with no usable host in DOMAIN_QUARANTINE_TABLE (#458).

        Returns True when the rows are safely recorded (or there were none).
        """
        import json as _json

        if not rows:
            return True
        if DELTA_UNKNOWN_DOMAIN is not None:
            DELTA_UNKNOWN_DOMAIN.labels(table=table_name).inc(len(rows))
        sample = [str(r.get("url")) for r in rows[:5]]
        logger.warning(
            f"[DOMAIN] {len(rows)} row(s) for {table_name} have no usable host; "
            f"quarantined to {DOMAIN_QUARANTINE_TABLE}. e.g. URLs: {sample}"
        )
        now = datetime.now(UTC).isoformat()
        quarantine = [
            {
                "source_table": table_name,
                "url": str(r.get("url") or ""),
                "reason": "no_usable_host",
                "row_json": _json.dumps(r, default=str)[:10000],
                "quarantined_at": now,
            }
            for r in rows
        ]
        try:
            ok = bool(self._write_sync(DOMAIN_QUARANTINE_TABLE, quarantine, "append"))
        except Exception as e:
            logger.error(f"[DOMAIN] Failed to write {len(quarantine)} quarantine rows: {e}")
            return False
        if not ok:
            logger.error(f"[DOMAIN] Failed to write {len(quarantine)} quarantine rows")
        return ok

    def repair_unknown_domains(self, table_name: str, apply: bool = False) -> dict[str, int]:
        """Re-derive the partition key for rows already written as domain="unknown" (#458).

        Dry run by default: returns ``{"rows", "repairable", "quarantine"}``.
        With ``apply=True`` repairable rows are appended under their real
        domain, the rest go to DOMAIN_QUARANTINE_TABLE, then the "unknown"
        partition is deleted. The append happens before the delete, so a crash
        in between can duplicate rows but never loses them.
        """
        table_path = self.get_table_path(table_name)
        if "domain" not in (self._effective_partitions(table_name, table_path) or []):
            raise ValueError(f"{table_name} is not domain-partitioned")
        if not (table_path / "_delta_log").exists():
            return {"rows": 0, "repairable": 0, "quarantine": 0}
        dt = DeltaTable(str(table_path))
        rows = dt.to_pyarrow_table(partitions=[("domain", "=", "unknown")]).to_pylist()
        repaired, bad = [], []
        for row in rows:
            domain = partition_domain(row.get("url"))
            if domain is None:
                bad.append(row)
            else:
                repaired.append({**row, "domain": domain})
        report = {"rows": len(rows), "repairable": len(repaired), "quarantine": len(bad)}
        if apply and rows:
            if repaired and not self._write_sync(table_name, repaired, "append"):
                raise RuntimeError(f"repair append to {table_name} failed; unknown partition left intact")
            if not self._quarantine_undomainable(table_name, bad):
                raise RuntimeError(f"quarantine write for {table_name} failed; unknown partition left intact")
            DeltaTable(str(table_path)).delete("domain = 'unknown'")
            logger.warning(f"[DOMAIN] repaired {table_name}: {report}")
        return report

    def _write_sync_locked(
        self,
        table_name: str,
        data: list[dict[str, Any]],
        mode: Literal["append", "overwrite", "error", "ignore"],
        schema_overwrite: bool = False,
    ) -> bool:

        if not self._undeclared_table_allowed(table_name):
            return False
        table_path = self.tables.get(table_name)
        if not table_path:
            table_path = self.base_path / table_name
            try:
                table_path.mkdir(parents=True, exist_ok=True)
            except OSError as e:  # EACCES/ENOSPC/EROFS: a failed write, not a crash (#661)
                self._handle_writer_exception(e, table_name)
                return False
            self.tables[table_name] = table_path
            logger.info(f"Dynamically created new table path for: {table_name}")

        partition_by = self._effective_partitions(table_name, table_path)
        undomainable = self._enrich_records(table_name, data, partition_by)
        if undomainable:
            self._quarantine_undomainable(table_name, undomainable)
            if not data:
                return True  # handled: every row is recorded in quarantine

        try:
            import time

            import pyarrow as pa  # noqa: F401  (lazy import: loads pyarrow on first write)
            from deltalake import WriterProperties, write_deltalake
            from deltalake.exceptions import CommitFailedError, DeltaError

            # #226/#229: the authoritative schema is the table's own, read from
            # _delta_log on every write - not whatever this process happened to
            # infer from its first batch. Policy is additive-only: existing
            # columns keep their types (rows are cast, failures quarantined),
            # new columns are appended via schema_mode="merge", and required
            # (non-nullable) columns are never null-filled.
            # #509: overwrite replaces ROWS, not the schema. It goes through the
            # same cast/evolve path as append and commits with schema_mode="merge",
            # so columns evolved by other writers survive (null in the new rows).
            # Replacing the schema itself requires schema_overwrite=True.
            if schema_overwrite and mode != "overwrite":
                raise ValueError("schema_overwrite=True requires mode='overwrite'")
            keep_schema = mode in ("append", "overwrite") and not schema_overwrite
            table_schema = self._table_schema(table_path) if keep_schema else None
            if table_schema is None:
                table = _with_nullable_tenant(infer_table(data))
            else:
                cast_table, kept, failures = cast_rows_to_schema(
                    data, table_schema, getattr(self, "cast_mode", "strict")
                )
                if failures:
                    self._record_cast_failures(table_name, failures)
                if cast_table is None:
                    logger.error(
                        f"[CAST] All {len(data)} rows for {table_name} failed to cast; "
                        f"quarantined to {CAST_QUARANTINE_TABLE}"
                    )
                    return True  # handled: every row is recorded in quarantine
                data = kept
                table, added = evolve_table(cast_table, data, set(table_schema.names))
                table = _with_nullable_tenant(table)
                if added:
                    if DELTA_SCHEMA_EVOLUTIONS is not None:
                        DELTA_SCHEMA_EVOLUTIONS.labels(table=table_name).inc(len(added))
                    logger.warning(f"[SCHEMA EVOLUTION] {table_name}: adding columns {added}")
            self.schema_cache[table_name] = table.schema  # informational only

            writer_props = WriterProperties(compression="ZSTD")

            max_attempts = 5
            for attempt in range(1, max_attempts + 1):
                try:
                    write_deltalake(
                        str(table_path),
                        table,
                        mode=mode,
                        schema_mode="overwrite" if schema_overwrite else "merge",
                        writer_properties=writer_props,
                        partition_by=partition_by,
                        # Applied when this write creates the table (#274).
                        configuration=self._table_properties(),
                    )
                    break
                except (CommitFailedError, DeltaError) as commit_error:
                    # CommitFailedError: lost an optimistic-concurrency race.
                    # "version N already exists": another process committed
                    # the same version first (e.g. both creating the table).
                    is_conflict = isinstance(commit_error, CommitFailedError) or (
                        "already exists" in str(commit_error)
                    )
                    if not is_conflict or attempt == max_attempts:
                        raise
                    # Another writer committed a newer version between our
                    # read and this commit attempt (concurrent writers to
                    # the same table race on Delta Lake's optimistic
                    # concurrency control) - back off and retry against the
                    # now-current table state.
                    logger.warning(
                        f"Commit conflict writing {table_name} "
                        f"(attempt {attempt}/{max_attempts}), retrying"
                    )
                    time.sleep(0.05 * attempt)

            logger.info(f" Wrote {len(data)} records to {table_name}")
        except Exception as e:
            self._handle_writer_exception(e, table_name)
            return False

        self._sync_checkpoint_interval(table_name, table_path)

        if table_name in ["stage1_discovery", "stage2_page_analysis"] and len(data) >= 1000:
            self.maintenance_queue.put(("optimize", table_name, 0))
        return True

    def _table_schema(self, table_path: Path) -> Any:
        """Current Arrow schema from the table's _delta_log, or None if no table yet."""
        if not (table_path / "_delta_log").exists():
            return None
        return pa.schema(DeltaTable(str(table_path)).schema().to_arrow())

    def _record_cast_failures(self, table_name: str, failures: list[dict[str, Any]]) -> None:
        """Count, log and quarantine rows/values that failed to cast (#818)."""
        import json as _json

        for failure in failures:
            if DELTA_CAST_FAILURES is not None:
                DELTA_CAST_FAILURES.labels(table=table_name, column=failure["column"]).inc()
        urls = sorted({str(f["row"].get("url", "")) for f in failures if f["row"].get("url")})[:5]
        logger.warning(
            f"[CAST] {len(failures)} value(s) failed to cast for {table_name} "
            f"(mode={getattr(self, 'cast_mode', 'strict')}); e.g. URLs: {urls}"
        )
        if table_name == CAST_QUARANTINE_TABLE:
            return  # never recurse
        now = datetime.now(UTC).isoformat()
        rows = [
            {
                "source_table": table_name,
                "column": str(f["column"]),
                "value": repr(f["value"])[:500],
                "error": str(f["error"])[:500],
                "url": str(f["row"].get("url") or ""),
                "row_json": _json.dumps(f["row"], default=str)[:10000],
                "cast_mode": str(getattr(self, "cast_mode", "strict")),
                "quarantined_at": now,
            }
            for f in failures
        ]
        try:
            self._write_sync(CAST_QUARANTINE_TABLE, rows, "append")
        except Exception as e:
            logger.error(f"[CAST] Failed to write {len(rows)} quarantine rows: {e}")

    def write(
        self,
        table_name: str,
        data: list[dict[str, Any]],
        mode: Literal["append", "overwrite", "error", "ignore"] = "append",
        async_write: bool = True,
        schema_overwrite: bool = False,
    ):
        """Write data to a Delta table, optionally via the background queue.

        Returns False when the batch was not written: a failed sync write, or an
        async write that found the queue full for ``queue_put_timeout`` seconds
        and was spilled to ``_write_spill/`` instead of blocking forever (#167).

        ``mode="overwrite"`` replaces the rows but keeps the table schema
        (additive evolution only, #509). Pass ``schema_overwrite=True`` to
        deliberately replace the schema as well. That destructive write is
        always synchronous, logged, and counted.

        An undeclared table in ``reject`` mode returns False before the batch
        is queued. The default is async, and spilling a refused batch would
        replay it (#433, #225).
        """
        if (
            getattr(self, "undeclared_tables_mode", "warn") == "reject"
            and not self._undeclared_table_allowed(table_name)
        ):
            return False
        if schema_overwrite:
            if mode != "overwrite":
                raise ValueError("schema_overwrite=True requires mode='overwrite'")
            logger.warning(f"[SCHEMA OVERWRITE] {table_name}: replacing table schema (explicit schema_overwrite=True)")
            if DELTA_SCHEMA_OVERWRITES is not None:
                DELTA_SCHEMA_OVERWRITES.labels(table=table_name).inc()
            return self._write_sync(table_name, data, mode, schema_overwrite=True)
        if async_write and self.shutdown_event.is_set():
            # Shutting down: the worker may already be gone, so a queued batch
            # could sit unread. Write it synchronously instead (#166).
            logger.debug(f"Shutdown in progress; writing {len(data)} rows for {table_name} synchronously")
            return self._write_sync(table_name, data, mode)
        if async_write:
            # Refuse before queueing: a batch queued now would fail later in the worker,
            # and the caller would already have been told it was accepted (#561).
            if self._refuse_for_disk(table_name, len(data)):
                return False
            try:
                self.write_queue.put((table_name, data, mode), timeout=self.queue_put_timeout)
            except queue.Full:
                if DELTA_WRITE_QUEUE_FULL is not None:
                    DELTA_WRITE_QUEUE_FULL.labels(table=table_name).inc()
                logger.error(
                    f"Delta write queue full for {self.queue_put_timeout}s "
                    f"({self.write_queue.maxsize} batches); spilling {len(data)} rows for {table_name}"
                )
                self._spill_batch(table_name, data, mode, reason="write queue full")
                return False
            if DELTA_WRITE_QUEUE_DEPTH is not None:
                DELTA_WRITE_QUEUE_DEPTH.set(self.write_queue.qsize())
            logger.debug(f"Queued {len(data)} records for {table_name}")
            return True
        return self._write_sync(table_name, data, mode)

    def read(
        self,
        table_name: str,
        filters: Any = None,
        columns: list[str] | None = None,
        version: int | None = None,
    ) -> list[dict]:
        from deltalake import DeltaTable

        table_path = self.get_table_path(table_name)

        if not (table_path / "_delta_log").exists():
            logger.warning(f"No data found in {table_name}")
            return []

        try:
            table = DeltaTable(str(table_path), version=version)
        except Exception as e:
            if version is None:
                raise
            from deltalake.exceptions import DeltaError

            raise DeltaError(f"version {version} of {table_name} is not available: {e}") from e
        referenced = _filter_columns(filters)
        wanted = set(columns or ()) | (referenced or set())
        declared = {f.name: f for f in SCHEMA_REGISTRY.get(table_name, [])}
        absent_declared: list[str] = []
        if wanted:
            available = [f.name for f in table.schema().fields]
            missing = sorted(wanted - set(available))
            # A declared column the table predates (its first batch had only nulls for it)
            # reads as nulls; any other unknown column is an error.
            absent_declared = [m for m in missing if m in declared]
            missing = [m for m in missing if m not in declared]
            if missing:
                raise MissingColumnsError(table_name, missing, available, version)
            if set(absent_declared) & (referenced or set()):
                return []  # a filter on an absent column matches no row (null never equals)
        read_columns = [c for c in columns if c not in absent_declared] if columns else columns
        # Filtered reads use the datafusion engine: the pyarrow dataset engine fails on
        # string_view columns that appear after a MERGE (pyarrow 26 kernel gap).
        engine_kwargs: dict[str, Any] = {"engine": "datafusion"} if filters else {}
        pa_table = table.to_pyarrow_table(filters=filters, columns=read_columns, **engine_kwargs)
        if absent_declared:
            import pyarrow as pa

            for name in absent_declared:
                pa_table = pa_table.append_column(
                    declared[name], pa.nulls(pa_table.num_rows, type=declared[name].type)
                )
        rows: list[dict] = pa_table.to_pylist()
        return rows

    def read_for_tenant(
        self,
        table_name: str,
        tenant_id: str | None = None,
        *,
        include_legacy: bool | None = None,
        **kwargs: Any,
    ) -> list[dict]:
        """Read one tenant. See :func:`filter_rows_by_tenant` (#670)."""
        return apply_tenant_read(self, table_name, tenant_id, include_legacy=include_legacy, **kwargs)

    def count(self, table_name: str) -> int:
        from deltalake import DeltaTable

        table_path = self.get_table_path(table_name)

        if not (table_path / "_delta_log").exists():
            return 0

        # #372: never materialize rows to count them. The Delta log's add actions
        # carry per-file num_records, so the exact count costs no data I/O.
        table = DeltaTable(str(table_path))
        total = metadata_row_count(table)
        if total is not None:
            return total
        # Some files lack stats: count from parquet footers (still no data pages).
        return int(table.to_pyarrow_dataset().count_rows())

    def _optimize_table(self, table_name: str):
        from deltalake import DeltaTable

        table_path = self.tables.get(table_name)
        if not table_path or not (table_path / "_delta_log").exists():
            return

        try:
            logger.info(f"Optimizing {table_name} with compaction...")
            try:
                self._maintenance_commit(table_name, "compact", lambda dt: dt.optimize.compact())
            except Exception as e:
                self._optimize_skipped(table_name, _maintenance_failure_reason("compact", e), f"compaction failed: {e}")

            dt = DeltaTable(str(table_path))
            z_order_columns = self.z_order_columns.get(table_name)
            if z_order_columns:
                # Validate against the table schema before calling z_order (#272).
                schema_fields = {field.name for field in dt.schema().fields}
                missing = [col for col in z_order_columns if col not in schema_fields]
                if missing:
                    self._optimize_skipped(
                        table_name,
                        "zorder_missing_columns",
                        f"Z-order skipped: columns {missing} not in table schema "
                        f"(set delta_lake.z_order_columns.{table_name} to columns the writers always produce)",
                    )
                else:
                    logger.info(f"Z-ordering {table_name} by {', '.join(z_order_columns)}...")
                    try:
                        self._maintenance_commit(
                            table_name, "z_order", lambda fresh: fresh.optimize.z_order(z_order_columns)
                        )
                    except Exception as e:
                        self._optimize_skipped(table_name, _maintenance_failure_reason("zorder", e), f"Z-order failed: {e}")

            logger.info(f" Optimized {table_name}")

        except Exception as e:
            logger.warning(f"Optimization failed for {table_name}: {e}")

    def _maintenance_commit(self, table_name: str, operation: str, action: Any) -> None:
        """Run a maintenance commit (compact / z_order / vacuum) safely (#702).

        * In-process: holds the same per-table lock as ``_write_sync``, so
          maintenance and this process's writers never interleave on a table.
        * Across processes/replicas: a ``CommitFailedError`` (another writer
          committed first) is retried on a FRESH snapshot with backoff, up to
          ``MAINTENANCE_MAX_ATTEMPTS``; each conflict is counted in
          ``delta_maintenance_conflicts_total``. The lock is released between
          attempts so writers are not starved. The last error is re-raised.
        """
        import time

        from deltalake import DeltaTable
        from deltalake.exceptions import CommitFailedError

        table_path = self.tables.get(table_name) or self.get_table_path(table_name)
        for attempt in range(1, MAINTENANCE_MAX_ATTEMPTS + 1):
            try:
                with self._table_lock(table_name):
                    action(DeltaTable(str(table_path)))
                return
            except CommitFailedError as e:
                if DELTA_MAINTENANCE_CONFLICTS is not None:
                    DELTA_MAINTENANCE_CONFLICTS.labels(table=table_name, operation=operation).inc()
                if attempt == MAINTENANCE_MAX_ATTEMPTS:
                    raise
                delay = MAINTENANCE_RETRY_BACKOFF * (2 ** (attempt - 1))
                logger.warning(
                    f"[MAINTENANCE] {operation} on {table_name} hit a concurrent commit "
                    f"(attempt {attempt}/{MAINTENANCE_MAX_ATTEMPTS}): {e}; retrying in {delay:.2f}s"
                )
                time.sleep(delay)

    def _optimize_skipped(self, table_name: str, reason: str, message: str) -> None:
        """Make a skipped/failed optimize step loud: warning + metric (#272)."""
        logger.warning(f"[OPTIMIZE] {table_name}: {message}")
        if DELTA_OPTIMIZE_SKIPPED is not None:
            DELTA_OPTIMIZE_SKIPPED.labels(table=table_name, reason=reason).inc()

    def _vacuum_table(
        self,
        table_name: str,
        retention_hours: int | None = None,
        enforce_retention_duration: bool = True,
    ):
        """Vacuum Delta table to remove old data files.

        Args:
            table_name: Name of table to vacuum
            retention_hours: Retention period in hours. None (default) uses the
                table's delta.deletedFileRetentionDuration, which is set from
                delta_lake.retention.deleted_file_retention (#493).
            enforce_retention_duration: If False, allows retention shorter than
                delta.deletedFileRetentionDuration (DANGEROUS!)
        """
        table_path = self.tables.get(table_name)
        if not table_path or not (table_path / "_delta_log").exists():
            return

        try:
            logger.info(
                f"Vacuuming {table_name} (retention: {retention_hours}h, enforce={enforce_retention_duration})..."
            )
            self._maintenance_commit(
                table_name,
                "vacuum",
                lambda dt: dt.vacuum(
                    retention_hours=retention_hours,
                    enforce_retention_duration=enforce_retention_duration,
                    dry_run=False,
                ),
            )
            logger.info(f" Vacuumed {table_name}")
        except Exception as e:
            logger.warning(f"Vacuum failed for {table_name}: {e}")

    def retention_hours_for(self, table_name: str) -> int:
        """Vacuum retention for one table (#632): per-table tier, else the default."""
        tiers = self.table_retention_hours
        return int(tiers.get(table_name, tiers.get("default", 168)))

    def vacuum_preview(self, table_name: str, retention_hours: int | None = None) -> dict[str, Any]:
        """Files a vacuum would delete, without deleting anything (#602).

        Returns ``{"table", "retention_hours", "files", "bytes"}``; ``bytes``
        sums the sizes of files that exist on local storage.
        """
        hours = self.retention_hours_for(table_name) if retention_hours is None else int(retention_hours)
        result: dict[str, Any] = {"table": table_name, "retention_hours": hours, "files": [], "bytes": 0}
        table_path = self.tables.get(table_name) or (self.base_path / table_name)
        if DeltaTable is None or not (Path(table_path) / "_delta_log").exists():
            return result
        files = DeltaTable(str(table_path)).vacuum(
            retention_hours=hours, enforce_retention_duration=hours >= 168, dry_run=True
        )
        total = 0
        for f in files:
            p = Path(f) if os.path.isabs(f) else Path(table_path) / f
            try:
                total += p.stat().st_size
            except OSError:
                pass
        result["files"] = sorted(files)
        result["bytes"] = total
        return result

    def vacuum_all_tables(self, retention_hours: int | None = None, *, dry_run: bool = False):
        """Vacuum every table with its retention tier (#632); ``dry_run`` only previews (#602).

        An explicit ``retention_hours`` overrides the tiers for all tables.
        Returns one preview dict per table when ``dry_run``.
        """
        previews = []
        for table_name in self.tables.keys():
            hours = self.retention_hours_for(table_name) if retention_hours is None else retention_hours
            if dry_run:
                previews.append(self.vacuum_preview(table_name, hours))
            else:
                self._vacuum_table(table_name, hours, enforce_retention_duration=hours >= 168)
        return previews if dry_run else None

    # ------------------------------------------------------------------
    # Queue row GC (#754)
    # ------------------------------------------------------------------
    def gc_queue_table(
        self,
        table_name: str,
        retention_hours: float,
        *,
        archive: bool = True,
        dry_run: bool = False,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Delete completed/failed rows whose ``completed_at`` is older than the TTL.

        Rows still pending or processing, and terminal rows without a
        ``completed_at``, are never touched. With ``archive`` the expired rows
        are appended to ``<table>_history`` before the DELETE commits, so a
        crash between the two leaves duplicates in history, never lost rows.
        ``completed_at`` may be a timestamp (stage2_queue) or an ISO-8601
        string (js_spider_queue, stage4_large_docs); the predicate is built
        for whichever type the table has. ``now`` is naive local time, which
        is how the workers stamp ``completed_at``.
        """
        result: dict[str, Any] = {
            "table": table_name,
            "matched": 0,
            "archived": 0,
            "deleted": 0,
            "skipped": None,
        }
        if retention_hours is None or float(retention_hours) <= 0:
            raise ValueError("retention_hours must be > 0")
        if DeltaTable is None or pa is None:
            result["skipped"] = "deltalake/pyarrow not installed"
            return result
        table_path = self.tables.get(table_name, self.base_path / table_name)
        if not (Path(table_path) / "_delta_log").exists():
            result["skipped"] = "table does not exist"
            return result

        import pyarrow.compute as pc
        from deltalake.exceptions import CommitFailedError

        cutoff = (now or datetime.now()) - timedelta(hours=float(retention_hours))
        statuses = ", ".join(f"'{s}'" for s in TERMINAL_QUEUE_STATUSES)

        with self._table_lock(table_name):
            dt = DeltaTable(str(table_path))
            schema = pa.schema(dt.schema().to_arrow())
            if "status" not in schema.names or "completed_at" not in schema.names:
                result["skipped"] = "no status/completed_at column"
                return result
            ctype = schema.field("completed_at").type
            if pa.types.is_timestamp(ctype) and ctype.tz is None:
                literal = cutoff.strftime("%Y-%m-%d %H:%M:%S")
                age_sql = f"completed_at < CAST('{literal}' AS TIMESTAMP)"
                cutoff_scalar = pa.scalar(cutoff, type=ctype)
            elif pa.types.is_string(ctype) or pa.types.is_large_string(ctype):
                # ISO-8601 strings sort chronologically.
                literal = cutoff.strftime("%Y-%m-%dT%H:%M:%S")
                age_sql = f"completed_at < '{literal}'"
                cutoff_scalar = pa.scalar(literal, type=ctype)
            else:
                result["skipped"] = f"unsupported completed_at type {ctype}"
                return result
            predicate = (
                f"status IN ({statuses}) AND completed_at IS NOT NULL AND {age_sql}"
            )

            data = dt.to_pyarrow_table()
            mask = pc.and_(
                pc.fill_null(
                    pc.is_in(data["status"], value_set=pa.array(TERMINAL_QUEUE_STATUSES)), False
                ),
                pc.fill_null(pc.less(data["completed_at"], cutoff_scalar), False),
            )
            expired = data.filter(mask)
            result["matched"] = expired.num_rows
            if dry_run or expired.num_rows == 0:
                return result

            if archive:
                write_deltalake(
                    str(self.base_path / f"{table_name}{QUEUE_HISTORY_SUFFIX}"),
                    expired,
                    mode="append",
                    schema_mode="merge",
                )
                result["archived"] = expired.num_rows

            # Expired rows are terminal, so a concurrent writer can only add or
            # update other rows; re-running the same DELETE after a conflict is safe.
            for attempt in range(1, MERGE_MAX_ATTEMPTS + 1):
                try:
                    metrics = DeltaTable(str(table_path)).delete(predicate)
                    break
                except CommitFailedError as e:
                    if attempt == MERGE_MAX_ATTEMPTS:
                        raise
                    logger.warning(
                        f"Queue GC on {table_name} lost a commit race "
                        f"(attempt {attempt}/{MERGE_MAX_ATTEMPTS}): {e}"
                    )
                    time.sleep(0.05 * attempt)
            result["deleted"] = int((metrics or {}).get("num_deleted_rows", 0) or 0)

        if DELTA_QUEUE_ROWS_GC is not None and result["deleted"]:
            DELTA_QUEUE_ROWS_GC.labels(table=table_name).inc(result["deleted"])
        logger.info(
            f"[monitoring] queue_gc table={table_name} deleted={result['deleted']} "
            f"archived={result['archived']} retention_hours={retention_hours}"
        )
        return result

    def queue_row_counts(self, tables: tuple[str, ...] = QUEUE_TABLES) -> dict[str, dict[str, int]]:
        """Row counts by status for each queue table; also refreshes the gauge (#754)."""
        counts: dict[str, dict[str, int]] = {}
        if DeltaTable is None:
            return counts
        for table_name in tables:
            table_path = self.tables.get(table_name, self.base_path / table_name)
            if not (Path(table_path) / "_delta_log").exists():
                continue
            try:
                column = DeltaTable(str(table_path)).to_pyarrow_table(columns=["status"])["status"]
            except Exception as e:
                logger.warning(f"Could not count rows in {table_name}: {e}")
                continue
            by_status = {s: 0 for s in QUEUE_STATUSES}
            for value in column.to_pylist():
                key = str(value) if value is not None else "null"
                by_status[key] = by_status.get(key, 0) + 1
            counts[table_name] = by_status
            if DELTA_QUEUE_ROWS is not None:
                for status, n in by_status.items():
                    DELTA_QUEUE_ROWS.labels(table=table_name, status=status).set(n)
        return counts

    def gc_all_queues(
        self,
        retention_hours: float | None = None,
        *,
        archive: bool | None = None,
        dry_run: bool = False,
        vacuum: bool = True,
        tables: tuple[str, ...] = QUEUE_TABLES,
    ) -> list[dict[str, Any]]:
        """GC every queue table, then refresh the row-count gauge (#754).

        A failure on one table is logged and reported, not raised, so the
        other tables are still collected. Tables that lost rows are vacuumed
        (retention_hours rules apply) so the deleted files are eventually freed.
        """
        hours = self.queue_retention_hours if retention_hours is None else retention_hours
        keep_history = self.queue_gc_archive if archive is None else archive
        results = []
        for table_name in tables:
            try:
                res = self.gc_queue_table(
                    table_name, hours, archive=keep_history, dry_run=dry_run
                )
            except Exception as e:
                logger.error(f"Queue GC failed for {table_name}: {e}", exc_info=True)
                res = {"table": table_name, "matched": 0, "archived": 0, "deleted": 0,
                       "skipped": f"error: {e}"}
            if vacuum and res["deleted"]:
                try:
                    self._vacuum_table(table_name, 168)
                except Exception as e:
                    logger.warning(f"Vacuum after queue GC failed for {table_name}: {e}")
            results.append(res)
        self.queue_row_counts(tables)
        return results

    def _sync_checkpoint_interval(self, table_name: str, table_path: Path) -> None:
        """Set delta.checkpointInterval on tables created before it was configured (#274).

        Done once per table per process; failures only log, since delta-rs
        still checkpoints at its default interval.
        """
        # Also syncs the retention properties (#493) on existing tables.
        if table_name in self._checkpoint_interval_synced:
            return
        self._checkpoint_interval_synced.add(table_name)
        want = self._table_properties()
        try:
            dt = DeltaTable(str(table_path))
            have = dt.metadata().configuration
            stale = {k: v for k, v in want.items() if have.get(k) != v}
            if stale:
                dt.alter.set_table_properties(stale)
                logger.info(f"Set table properties {stale} on {table_name}")
        except Exception as e:
            logger.warning(f"Could not set table properties {sorted(want)} on {table_name}: {e}")

    def _table_properties(self) -> dict[str, str]:
        """Properties every table is created with and kept in sync to (#274, #493)."""
        retention = getattr(self, "_retention_props", None)
        if retention is None:
            from src.core.config import get_config
            from src.lakehouse.table_properties import retention_properties

            try:
                retention = retention_properties(get_config())
            except ValueError as e:
                # A typo must not stop writes; fall back to Delta's defaults, loudly.
                logger.error(f"[DELTA] Ignoring delta_lake.retention: {e}")
                retention = retention_properties(None)
            self._retention_props = retention
        return {CHECKPOINT_INTERVAL_PROPERTY: str(self.checkpoint_interval), **retention}

    def create_checkpoints(self) -> dict[str, int]:
        """Write a Delta log checkpoint for every table with commits since the last one (#274).

        Returns {table_name: checkpointed_version} for tables that got a new checkpoint.
        """
        created: dict[str, int] = {}
        if not DELTA_AVAILABLE:
            return created
        for name, table_path in self.tables.items():
            if not (table_path / "_delta_log").exists():
                continue
            try:
                dt = DeltaTable(str(table_path))
                version = dt.version()
                last = last_checkpoint_version(table_path)
                if last is not None and last >= version:
                    continue
                dt.create_checkpoint()
                created[name] = version
                if DELTA_CHECKPOINTS is not None:
                    DELTA_CHECKPOINTS.labels(table=name, outcome="created").inc()
                logger.info(f" Checkpointed {name} at version {version}")
            except Exception as e:
                if DELTA_CHECKPOINTS is not None:
                    DELTA_CHECKPOINTS.labels(table=name, outcome="failed").inc()
                logger.error(f"Failed to checkpoint {name}: {e}")
        return created

    def checkpoint(self, timeout: int = 30):

        logger.info(f"Waiting for queue to finish (timeout: {timeout}s)...")

        start_time = time.time()
        # Bounded wait (#166): Queue.join() has no timeout and hung forever when
        # the worker had already exited, so a SIGTERM'd pod never finished.
        while self.write_queue.unfinished_tasks and (time.time() - start_time) < timeout:
            time.sleep(0.05)

        elapsed = time.time() - start_time
        remaining = self.write_queue.qsize()

        if remaining > 0:
            logger.warning(f"  Queue not empty after {elapsed:.1f}s: {remaining} tasks remaining (forcing shutdown)")
        else:
            logger.info(f" Queue emptied in {elapsed:.1f}s")

        logger.info("Checkpointing all Delta tables...")
        self.create_checkpoints()

    def shutdown(self, timeout: int = 15):
        if not self._workers_started:
            logger.debug("Workers were not started, skipping shutdown")
            return

        if self.shutdown_event.is_set():
            logger.debug("Already shut down, skipping")
            return

        if DELTA_MANAGER_SHUTDOWN_TOTAL:
            DELTA_MANAGER_SHUTDOWN_TOTAL.inc()

        start_time = time.time()
        logger.info(f"🛑 Shutting down LakehouseManager (timeout: {timeout}s)...")

        self.shutdown_event.set()

        try:
            self.write_queue.put(None, timeout=1)
        except queue.Full:
            logger.warning("Write queue full, worker may be blocked")

        try:
            self.maintenance_queue.put(None, timeout=1)
        except queue.Full:
            logger.warning("Maintenance queue full, worker may be blocked")

        threads_to_join = [
            (self.worker_thread, "write worker"),
            (self.maintenance_worker_thread, "maintenance worker"),
        ]

        for thread, name in threads_to_join:
            if thread and thread.is_alive():
                logger.debug(f"Waiting for {name} to finish...")
                thread.join(timeout=timeout / 2)

                if thread.is_alive():
                    logger.warning(f"  {name} did not stop in time")
                else:
                    logger.info(f" {name} stopped gracefully")

        # Whatever the worker could not write in time is spilled, never dropped (#166).
        spilled = self._spill_queued_batches(reason="shutdown before write")
        if spilled:
            logger.error(
                f"Shutdown: spilled {spilled} queued batches to {self.spill_path} "
                "(replay with replay_spilled_writes())"
            )

        self.checkpoint(timeout=min(timeout, 5))

        duration = time.time() - start_time
        if DELTA_MANAGER_SHUTDOWN_DURATION_SECONDS:
            DELTA_MANAGER_SHUTDOWN_DURATION_SECONDS.observe(duration)
        logger.info(f" LakehouseManager shutdown complete in {duration:.2f} seconds")

    def _drain_on_exit(self) -> None:
        try:
            self.shutdown(timeout=15)
        except Exception as e:
            logger.error(f"Error during shutdown: {e}", exc_info=True)

    def _shutdown_handler(self, signum, frame):
        """Legacy direct handler (kept for callers that install it themselves)."""
        signal_name = signal.Signals(signum).name
        logger.info(f"🛑 {signal_name} received, initiating graceful shutdown...")

        try:
            self.shutdown(timeout=15)
        except Exception as e:
            logger.error(f"Error during shutdown: {e}", exc_info=True)
        finally:
            logger.info(" Shutdown handler complete")
            sys.exit(0)

    def list_tables(self) -> list[dict[str, Any]]:
        """Per-table summary. File and partition counts come from the Delta log's
        live add actions, so Hive-style partition subdirectories are counted and
        tombstoned (overwritten) files are not (#600)."""
        tables_info = []

        for table_name, table_path in self.tables.items():
            info: dict[str, Any] = {
                "name": table_name,
                "path": str(table_path),
                "exists": (table_path / "_delta_log").exists(),
                "parquet_files": 0,
                "partitions": 0,
                "row_count": 0,
            }

            if info["exists"]:
                try:
                    info["parquet_files"], info["partitions"] = table_file_stats(DeltaTable(str(table_path)))
                    info["row_count"] = self.count(table_name)
                except Exception as e:
                    info["error"] = str(e)
            elif table_path.exists():
                # No log: report stray parquet anywhere under the path.
                info["parquet_files"] = sum(1 for _ in table_path.rglob("*.parquet"))

            tables_info.append(info)

        return tables_info

    def _export_settings(
        self,
        batch_size: int | None,
        max_rows_per_file: int | None,
        max_bytes_per_file: int | None,
    ) -> tuple[int, int | None, int | None]:
        config = Config.get_instance()

        def _limit(value: Any, key: str) -> int | None:
            if value is None:
                value = config.get(f"export.{key}", None)
            if value is None:
                return None
            limit = int(value)
            return limit if limit > 0 else None

        size = batch_size if batch_size is not None else config.get("export.batch_size", None)
        size = int(size) if size else EXPORT_DEFAULT_BATCH_SIZE
        if size <= 0:
            raise ValueError("export batch_size must be positive")
        return size, _limit(max_rows_per_file, "max_rows_per_file"), _limit(max_bytes_per_file, "max_bytes_per_file")

    def export(
        self,
        table_name: str,
        output_path: str,
        format: str = "csv",
        *,
        filters: Any = None,
        columns: list[str] | None = None,
        batch_size: int | None = None,
        max_rows_per_file: int | None = None,
        max_bytes_per_file: int | None = None,
    ) -> dict[str, Any]:
        """Stream a Delta table to CSV / JSON-lines / Parquet without materializing it (#373).

        Rows are scanned in record batches of ``batch_size`` and written
        incrementally, so peak memory is bounded by the batch size rather than the
        table size.  ``filters`` (DNF tuples such as ``[("crawl_date", "=", "2026-10-07")]``
        or a ``pyarrow.dataset`` expression) scope the export to partitions/rows.

        With ``max_rows_per_file`` and/or ``max_bytes_per_file`` set (arguments or
        the ``export.*`` config keys; 0/None = unlimited) the output rolls over into
        ``<stem>.part-00000<suffix>``, ``<stem>.part-00001<suffix>``, ...  The byte
        limit is checked at batch boundaries, so a file can exceed it by at most one
        batch.
        """
        import pyarrow as pa
        import pyarrow.parquet as pq
        from deltalake import DeltaTable

        if format not in EXPORT_FORMATS:
            raise ValueError(f"Unsupported format: {format}")
        batch_size, max_rows, max_bytes = self._export_settings(batch_size, max_rows_per_file, max_bytes_per_file)
        chunked = max_rows is not None or max_bytes is not None

        table_path = self.get_table_path(table_name)
        out_path = Path(output_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)

        if not (table_path / "_delta_log").exists():
            logger.warning(f"No data in table: {table_name}, exporting empty file.")
            schema = pa.schema([])
            batches: Any = iter(())
        else:
            dataset = DeltaTable(str(table_path)).to_pyarrow_dataset()
            expression = filters
            if isinstance(filters, list | tuple):
                expression = pq.filters_to_expression(filters) if filters else None
            scanner = dataset.scanner(
                columns=columns,
                filter=expression,
                batch_size=batch_size,
                batch_readahead=EXPORT_BATCH_READAHEAD,
                fragment_readahead=1,
            )
            schema = scanner.projected_schema
            batches = scanner.to_batches()

        files: list[Path] = []
        sink: _ExportSink | None = None
        total_rows = 0

        def _open() -> _ExportSink:
            path = _export_part_path(out_path, len(files)) if chunked else out_path
            files.append(path)
            return _ExportSink(path, schema, format)

        try:
            for batch in batches:
                offset = 0
                while offset < batch.num_rows:
                    if sink is None:
                        sink = _open()
                    take = batch.num_rows - offset
                    if max_rows is not None:
                        take = min(take, max_rows - sink.rows)
                    sink.write(batch.slice(offset, take))
                    offset += take
                    total_rows += take
                    if (max_rows is not None and sink.rows >= max_rows) or (
                        max_bytes is not None and sink.bytes_written() >= max_bytes
                    ):
                        sink.close()
                        sink = None
            if not files:
                sink = _open()  # header-only / empty output, as before
        finally:
            if sink is not None:
                sink.close()

        logger.info(f" Exported {table_name} to {out_path} ({format}, {total_rows} rows, {len(files)} file(s))")

        size_bytes = sum(path.stat().st_size for path in files if path.exists())
        return {
            "table": table_name,
            "output": str(files[0] if chunked else out_path),
            "files": [str(path) for path in files],
            "format": format,
            "rows": total_rows,
            "columns": len(schema),
            "size_mb": size_bytes / (1024 * 1024),
        }

    def export_all(self, output_dir: str, format: str = "csv", **options: Any) -> list[dict[str, Any]]:
        out_dir = Path(output_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        results = []
        for table_name in self.tables.keys():
            try:
                output_path = out_dir / f"{table_name}.{format}"
                result = self.export(table_name, str(output_path), format, **options)
                results.append(result)
            except Exception as e:
                logger.warning(f"Failed to export {table_name}: {e}")
                results.append({"table": table_name, "error": str(e)})

        return results

    def get_table_schema(self, table_name: str):
        from deltalake import DeltaTable

        table_path = self.get_table_path(table_name)

        if not (table_path / "_delta_log").exists():
            raise ValueError(f"No data found in {table_name}")

        table = DeltaTable(str(table_path))
        return table.schema().to_arrow()

    def table_exists(self, table_name: str) -> bool:
        table_path = self.tables.get(table_name)
        if not table_path:
            return False
        return (table_path / "_delta_log").exists()

    def delete_table(
        self,
        table_name: str,
        *,
        allow_destructive: bool = False,
        hard: bool = False,
        reason: str = "",
    ) -> Path | None:
        """Remove a table, guarded (#614).

        Denied unless ``allow_destructive=True``. By default the table directory
        (data plus the whole ``_delta_log``, so all time travel) is moved to
        ``<base>/_trash/<table>-<UTC stamp>/`` and can be brought back with
        ``restore_table``. ``hard=True`` deletes irreversibly and additionally
        requires ``DELTA_ALLOW_HARD_DELETE=1`` in the environment, so production
        (which never sets it) can't lose a table to one mistaken call. Every
        delete is logged and appended to ``<base>/_audit/table_deletes.jsonl``.
        To empty a table but keep its history, use ``truncate_table``.

        Returns the trash path for a soft delete, else None.
        """
        if not allow_destructive:
            raise PermissionError(
                f"delete_table({table_name!r}) refused: pass allow_destructive=True "
                "(or use truncate_table to empty it while keeping history)"
            )
        if hard and os.getenv("DELTA_ALLOW_HARD_DELETE") != "1":
            raise PermissionError(
                f"hard delete of {table_name!r} refused: set DELTA_ALLOW_HARD_DELETE=1 "
                "(irreversible: destroys all Delta history)"
            )
        table_path = self.tables.get(table_name)
        if not table_path or not table_path.exists():
            return None

        import shutil

        trash: Path | None = None
        if hard:
            shutil.rmtree(table_path)
        else:
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
            trash = self.base_path / TRASH_DIR / f"{table_name}-{stamp}"
            trash.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(table_path), str(trash))
        self._audit_table_delete(table_name, table_path, "hard" if hard else "soft", trash, reason)
        logger.warning(
            f"[TABLE DELETE] {table_name}: {'hard-deleted' if hard else f'moved to {trash}'}"
            + (f" ({reason})" if reason else "")
        )
        return trash

    def restore_table(self, table_name: str, trash_path: str | Path | None = None) -> Path:
        """Move a soft-deleted table back from ``_trash`` (latest copy by default)."""
        import shutil

        table_path = self.get_table_path(table_name)
        if (table_path / "_delta_log").exists():
            raise FileExistsError(f"{table_name} already exists at {table_path}; not overwriting")
        if trash_path is None:
            candidates = sorted((self.base_path / TRASH_DIR).glob(f"{table_name}-*"))
            if not candidates:
                raise FileNotFoundError(f"no trashed copy of {table_name}")
            trash_path = candidates[-1]
        if table_path.exists():
            table_path.rmdir()  # only an empty placeholder can be here (no _delta_log)
        shutil.move(str(trash_path), str(table_path))
        self._audit_table_delete(table_name, table_path, "restore", Path(trash_path), "")
        logger.warning(f"[TABLE RESTORE] {table_name} restored from {trash_path}")
        return table_path

    def truncate_table(self, table_name: str) -> bool:
        """Delete every row with a Delta DELETE commit. Schema and time travel are
        kept (earlier versions stay readable until vacuumed)."""
        table_path = self.get_table_path(table_name)
        if not (table_path / "_delta_log").exists():
            return True
        with self._table_lock(table_name):
            DeltaTable(str(table_path)).delete()
        logger.info(f"Truncated table: {table_name} (Delta DELETE; history kept)")
        return True

    def _audit_table_delete(
        self, table_name: str, table_path: Path, action: str, trash: Path | None, reason: str
    ) -> None:
        import getpass
        import json

        record = {
            "at": datetime.now(UTC).isoformat(),
            "table": table_name,
            "path": str(table_path),
            "action": action,
            "trash": str(trash) if trash else None,
            "reason": reason,
            "user": getpass.getuser(),
            "pid": os.getpid(),
        }
        try:
            audit = self.base_path / AUDIT_DIR / "table_deletes.jsonl"
            audit.parent.mkdir(parents=True, exist_ok=True)
            with open(audit, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(record) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
        except Exception as e:  # the log line above/below still records it
            logger.error(f"[TABLE DELETE] audit write failed for {table_name}: {e}")

    def merge_into(
        self,
        table_name: str,
        updates_data: list[dict[str, Any]],
        merge_key: str | list[str],
        update_columns: list[str],
    ) -> int:
        """
        Upsert rows via MERGE operation on key(s).

        Performs idempotent upserts: if url_hash exists, update specified columns;
        otherwise insert new row. No-op on empty list.

        Args:
            table_name: Name of target table
            updates_data: List of dictionaries to upsert
            merge_key: Column name(s) to match on (e.g., "url_hash" or ["url_hash", "type"])
            update_columns: Columns to update on match (e.g., ["url", "discovered_at"])

        Returns:
            Number of rows updated + inserted, or -1 on failure

        Note:
            Uses a Delta MERGE committed with optimistic concurrency and retried
            on conflict, so concurrent callers never lose each other's rows
            (#169). On failure nothing is committed and -1 is returned.

        Examples:
            >>> lakehouse.merge_into(
            ...     "seed_urls",
            ...     [{"url": "https://example.com", "url_hash": "abc123", "discovered_at": "..."}],
            ...     merge_key="url_hash",
            ...     update_columns=["url", "discovered_at"]
            ... )
        """
        if not updates_data:
            logger.debug(f"[merge_into] No data to merge for {table_name}")
            return 0

        # #169: a real Delta MERGE, committed with optimistic concurrency and
        # retried on conflict. The old read-all/merge-in-memory/overwrite path
        # let concurrent writers clobber each other (last writer won).
        from deltalake.exceptions import CommitFailedError, DeltaError

        merge_keys = [merge_key] if isinstance(merge_key, str) else list(merge_key)
        rows = _dedupe_by_key(updates_data, merge_keys)
        if not self._undeclared_table_allowed(table_name):
            return -1
        from src.lakehouse.gdpr_erasure import suppress_reingest

        rows = suppress_reingest(self.base_path, table_name, rows)
        if not rows:
            return 0
        try:
            table_path = self.get_table_path(table_name)
        except ValueError:  # unregistered table: create it, as write() does
            table_path = self.base_path / table_name
            table_path.mkdir(parents=True, exist_ok=True)
            self.tables[table_name] = table_path
        partitions = self._effective_partitions(table_name, table_path)
        # Same partition keys / metadata as write(), so merged and appended rows
        # look alike (#311: stage2_page_analysis is now upserted by url_hash).
        undomainable = self._enrich_records(table_name, rows, partitions)
        if undomainable:
            self._quarantine_undomainable(table_name, undomainable)
            if not rows:
                return 0

        failure: Exception | None = None
        for attempt in range(1, MERGE_MAX_ATTEMPTS + 1):
            try:
                with self._table_lock(table_name):
                    if not (table_path / "_delta_log").exists() and self._create_from_rows(
                        table_path, rows, partitions
                    ):
                        logger.info(f"[merge_into] {table_name}: created with {len(rows)} rows")
                        return len(rows)
                    return self._merge_rows(table_name, table_path, rows, merge_keys, update_columns)
            except (CommitFailedError, DeltaError) as e:
                conflict = isinstance(e, CommitFailedError) or "already exists" in str(e)
                if conflict and attempt < MERGE_MAX_ATTEMPTS:
                    logger.warning(
                        f"[merge_into] Commit conflict on {table_name} "
                        f"(attempt {attempt}/{MERGE_MAX_ATTEMPTS}), retrying"
                    )
                    time.sleep(MERGE_RETRY_BACKOFF_SECONDS * (2 ** (attempt - 1)))
                    continue
                failure = e
            except Exception as e:
                failure = e
            break

        # No overwrite/append fallback: either would lose concurrent updates or
        # duplicate keys. Nothing was committed, so callers may simply retry.
        if DELTA_MERGE_FAILURES is not None:
            DELTA_MERGE_FAILURES.labels(table=table_name).inc()
        logger.error(f"[merge_into] Failed for {table_name}: {failure}", exc_info=True)
        return -1

    def _create_from_rows(
        self, table_path: Path, rows: list[dict[str, Any]], partition_by: list[str] | None = None
    ) -> bool:
        """Create the table from ``rows``; False if another writer created it first."""
        try:
            write_deltalake(
                str(table_path),
                _with_nullable_tenant(infer_table(rows)),
                mode="error",
                partition_by=partition_by,
                configuration=self._table_properties(),
            )
            return True
        except Exception as e:
            if (table_path / "_delta_log").exists():
                logger.debug(f"[merge_into] {table_path.name} created concurrently ({e}); merging instead")
                return False
            raise

    def _merge_rows(
        self,
        table_name: str,
        table_path: Path,
        rows: list[dict[str, Any]],
        merge_keys: list[str],
        update_columns: list[str],
    ) -> int:
        target = DeltaTable(str(table_path))
        source = _source_table(rows, pa.schema(target.schema().to_arrow()))
        predicate = " AND ".join(f"target.{k} = source.{k}" for k in merge_keys)
        updates = {c: f"source.{c}" for c in update_columns if c in source.column_names}
        merger = target.merge(
            source=source,
            predicate=predicate,
            source_alias="source",
            target_alias="target",
            merge_schema=True,
        )
        if updates:
            merger = merger.when_matched_update(updates=updates)
        metrics = merger.when_not_matched_insert_all().execute()
        updated = int(metrics.get("num_target_rows_updated", 0) or 0)
        inserted = int(metrics.get("num_target_rows_inserted", 0) or 0)
        logger.info(f"[merge_into] {table_name}: {updated} updated, {inserted} inserted")
        return updated + inserted

    def tombstone_urls(self, table_name: str, tombstones: list[TombstoneRecord | dict[str, Any]]) -> int:
        """Soft-delete retracted URLs in ``table_name`` by ``url_hash`` (#417).

        Each existing row whose ``url_hash`` is retracted gets ``is_deleted=true``,
        ``deleted_at`` and ``deleted_reason``. Nothing is removed, and no older
        version is rewritten: the MERGE only touches files that hold a retracted
        row, and time travel still reads the pre-retraction versions. Missing
        columns are added as nullable first. The MERGE is update-only, so an
        unknown hash inserts nothing, and a row that is already deleted keeps its
        first ``deleted_at``. Consumers filter on ``is_deleted``
        (docs/contracts/README.md).

        Returns the number of rows newly marked deleted, or 0 if the table does
        not exist. Raises on failure: nothing is committed, so the caller may retry.
        """
        from deltalake.exceptions import CommitFailedError, DeltaError

        records = [t if isinstance(t, TombstoneRecord) else TombstoneRecord.model_validate(t) for t in tombstones]
        if not records:
            return 0
        if not self._undeclared_table_allowed(table_name):
            raise ValueError(f"tombstone refused: {table_name!r} is an undeclared table (#433)")
        try:
            table_path = self.get_table_path(table_name)
        except ValueError:  # no such table, so nothing to retract
            return 0
        if not (table_path / "_delta_log").exists():
            return 0
        rows = _dedupe_by_key(
            [
                {
                    "url_hash": r.url_hash,
                    "is_deleted": True,
                    "deleted_at": r.deleted_at.isoformat(),
                    "deleted_reason": r.reason,
                }
                for r in records
            ],
            ["url_hash"],
        )

        failure: Exception | None = None
        for attempt in range(1, MERGE_MAX_ATTEMPTS + 1):
            try:
                with self._table_lock(table_name):
                    return self._tombstone_rows(table_name, table_path, rows)
            except (CommitFailedError, DeltaError) as e:
                conflict = isinstance(e, CommitFailedError) or "already exists" in str(e)
                if conflict and attempt < MERGE_MAX_ATTEMPTS:
                    logger.warning(
                        f"[tombstone] Commit conflict on {table_name} "
                        f"(attempt {attempt}/{MERGE_MAX_ATTEMPTS}), retrying"
                    )
                    time.sleep(MERGE_RETRY_BACKOFF_SECONDS * (2 ** (attempt - 1)))
                    continue
                failure = e
            except Exception as e:
                failure = e
            break

        if DELTA_MERGE_FAILURES is not None:
            DELTA_MERGE_FAILURES.labels(table=table_name).inc()
        raise RuntimeError(f"tombstone_urls failed for {table_name}; nothing committed") from failure

    def _tombstone_rows(self, table_name: str, table_path: Path, rows: list[dict[str, Any]]) -> int:
        """One tombstone MERGE attempt. Caller holds the table lock and handles retries."""
        from deltalake.schema import Field as DeltaField
        from deltalake.schema import PrimitiveType

        schema = self._table_schema(table_path)
        if "url_hash" not in schema.names:
            logger.warning(f"[tombstone] {table_name} has no url_hash column; nothing retracted")
            return 0
        added = [
            DeltaField(name, PrimitiveType(typ))
            for name, typ in (("is_deleted", "boolean"), ("deleted_at", "string"), ("deleted_reason", "string"))
            if name not in schema.names
        ]
        if added:
            DeltaTable(str(table_path)).alter.add_columns(added)  # metadata-only, nullable
            if DELTA_SCHEMA_EVOLUTIONS is not None:
                DELTA_SCHEMA_EVOLUTIONS.labels(table=table_name).inc(len(added))
            logger.warning(f"[SCHEMA EVOLUTION] {table_name}: adding columns {[f.name for f in added]} (#417)")
            schema = self._table_schema(table_path)
        metrics = (
            DeltaTable(str(table_path))
            .merge(
                source=_source_table(rows, schema),
                predicate="target.url_hash = source.url_hash",
                source_alias="source",
                target_alias="target",
            )
            .when_matched_update(
                updates={
                    "is_deleted": "source.is_deleted",
                    "deleted_at": "source.deleted_at",
                    "deleted_reason": "source.deleted_reason",
                },
                predicate="target.is_deleted IS NULL OR NOT target.is_deleted",
            )
            .execute()  # no when_not_matched clause: unknown hashes insert nothing
        )
        marked = int(metrics.get("num_target_rows_updated", 0) or 0)
        logger.info(f"[tombstone] {table_name}: {marked} rows marked deleted for {len(rows)} url_hash(es)")
        return marked

    def get_table_history(self, table_name: str) -> list[dict]:
        from deltalake import DeltaTable

        table_path = self.get_table_path(table_name)

        if not (table_path / "_delta_log").exists():
            return []

        table = DeltaTable(str(table_path))
        return list(table.history())

    # =====================================================================================
    # =====================================================================================

    def append_to_table(self, table_name: str, records: list[dict[str, Any]]) -> None:
        if not records:
            logger.debug(f"[append_to_table] No records to append for {table_name}")
            return

        self.write(table_name, records, mode="append", async_write=True)
        logger.debug(f"[append_to_table] Appended {len(records)} records to {table_name}")

    def get_table_size(self, table_name: str) -> int:
        """Total bytes of all files under the table directory (0 if absent)."""
        table_path = self.get_table_path(table_name)
        if not table_path.exists():
            return 0
        return sum(p.stat().st_size for p in table_path.rglob("*") if p.is_file())

    def read_table(self, table_name: str, **kwargs) -> list[dict]:
        return self.read(table_name, **kwargs)

    def get_table_path(self, table_name: str) -> Path:
        table_path = self.tables.get(table_name)
        if not table_path:
            # Not registered on this instance yet - a separate
            # LakehouseManager/DeltaHelper instance pointed at the same
            # base_path may have already written this table to disk.
            # self.tables is per-instance in-memory state, not derived
            # from the filesystem, so auto-discover before giving up.
            candidate_path = self.base_path / table_name
            if (candidate_path / "_delta_log").exists():
                self.tables[table_name] = candidate_path
                table_path = candidate_path
        if not table_path:
            raise ValueError(f"Unknown table: {table_name}")
        return table_path

    def __enter__(self):
        if DELTA_MANAGER_CONTEXT_ENTER_TOTAL:
            DELTA_MANAGER_CONTEXT_ENTER_TOTAL.inc()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        if DELTA_MANAGER_CONTEXT_EXIT_TOTAL:
            DELTA_MANAGER_CONTEXT_EXIT_TOTAL.inc()
        if getattr(self, "_workers_started", False):
            logger.info("Context exit: Shutting down Lakehouse manager.")
            self.shutdown(timeout=5)
        return False

    _instance: "LakehouseManager | None" = None

    @classmethod
    def get_instance(cls, base_path: str | None = None, start_workers: bool = True) -> "LakehouseManager":
        """Process-wide manager; ``get_delta()`` delegates here too (#359)."""
        if cls._instance is None:
            cls._instance = cls(base_path=base_path, start_workers=start_workers)
        elif base_path is not None and Path(base_path).resolve() != Path(cls._instance.base_path).resolve():
            logger.warning(
                f"LakehouseManager.get_instance(base_path={base_path!r}) ignored: the singleton "
                f"already uses {cls._instance.base_path}"
            )
        return cls._instance

    @classmethod
    def reset_instance(cls):
        if cls._instance:
            cls._instance.shutdown()
        cls._instance = None

# =====================================================================================
# =====================================================================================

class InMemoryBackend:
    """Ephemeral test/demo backend.

    Limits (#484): time travel keeps only the last ``history_depth`` versions per
    table (kwarg, else ``delta_lake.memory_history_depth``, default
    ``MEMORY_HISTORY_DEPTH``). Version numbers stay absolute (0 = first write),
    so reading an evicted version raises ValueError rather than silently
    returning a different snapshot. Every retained version is a full copy of
    the table, so memory is about ``history_depth`` times the table size.
    """

    def __init__(self, history_depth: int | None = None, **kwargs):
        self.tables: dict[str, list[dict[str, Any]]] = {}
        # Retained snapshots, oldest first; _next_version gives absolute numbering.
        self.history: dict[str, deque[list[dict[str, Any]]]] = {}
        self._next_version: dict[str, int] = {}
        if history_depth is None:
            try:
                history_depth = Config.get_instance().get("delta_lake.memory_history_depth", None)
            except Exception:
                history_depth = None
        self.history_depth = max(1, int(MEMORY_HISTORY_DEPTH if history_depth is None else history_depth))
        self.base_path = Path("./data/test_delta_lake")
        self.table_paths = {
            "seed_urls": Path("./data/delta_lake/seed_urls"),
            "stage1_discovery": Path("./data/delta_lake/stage1_discovery"),
        }

    def write(
        self,
        table_name: str,
        rows: list[dict[str, Any]],
        mode: str = "append",
        **kwargs,
    ):
        """Write rows to an in-memory table."""
        if not rows:
            return

        if table_name not in self.tables:
            self.tables[table_name] = []

        if mode == "append":
            self.tables[table_name].extend(rows)
        elif mode == "overwrite":
            self.tables[table_name] = rows
        else:
            raise ValueError(f"Unsupported mode: {mode}")

        if table_name not in self.history:
            self.history[table_name] = deque(maxlen=self.history_depth)
        self.history[table_name].append(list(self.tables[table_name]))
        self._next_version[table_name] = self._next_version.get(table_name, 0) + 1

    def _oldest_version(self, table_name: str) -> int:
        return self._next_version.get(table_name, 0) - len(self.history.get(table_name, ()))

    def _get_version(self, table_name: str, version: int | None = None) -> list[dict[str, Any]]:
        if version is None:
            return self.tables.get(table_name, [])
        oldest = self._oldest_version(table_name)
        if table_name not in self.history or not oldest <= version < self._next_version[table_name]:
            raise ValueError(
                f"Version {version} not available for table {table_name} "
                f"(retained: {oldest}..{self._next_version.get(table_name, 0) - 1}, "
                f"history_depth={self.history_depth})"
            )
        return self.history[table_name][version - oldest]

    def read(
        self,
        table_name: str,
        filter: Any = None,
        columns: list[str] | None = None,
        version: int | None = None,
    ) -> list[dict]:
        """Read rows from in-memory table, with optional column selection."""
        if table_name not in self.tables:
            raise ValueError(f"Unknown table: {table_name}")

        data = self._get_version(table_name, version)

        if filter:
            key, value = filter.split("=")
            key = key.strip()
            value = value.strip().strip("'")
            data = [row for row in data if row.get(key) == value]

        if columns:
            return [{col: row.get(col) for col in columns} for row in data]
        return data

    def read_for_tenant(
        self,
        table_name: str,
        tenant_id: str | None = None,
        *,
        include_legacy: bool | None = None,
        **kwargs: Any,
    ) -> list[dict]:
        """Read one tenant. See :func:`filter_rows_by_tenant` (#670)."""
        return apply_tenant_read(self, table_name, tenant_id, include_legacy=include_legacy, **kwargs)

    def list_tables(self) -> list[str]:
        return list(self.tables.keys())

    def table_exists(self, name: str) -> bool:
        return name in self.tables

    def truncate_table(self, name: str) -> bool:
        if name in self.tables:
            self.tables[name] = []
        return True

    def delete_table(self, name: str, *, allow_destructive: bool = False, **kwargs):
        if not allow_destructive:
            raise PermissionError(f"delete_table({name!r}) refused: pass allow_destructive=True")
        if name in self.tables:
            del self.tables[name]
        self.history.pop(name, None)  # snapshots of a deleted table are not kept (#484)
        self._next_version.pop(name, None)

    def get_table_schema(self, name: str):
        if not self.table_exists(name) or not self.tables[name]:
            import pyarrow as pa

            return pa.schema([])

        import pyarrow as pa

        first_record = self.tables[name][0]
        fields = []
        for key, value in first_record.items():
            if isinstance(value, bool):
                field_type = pa.bool_()
            elif isinstance(value, int):
                field_type = pa.int64()
            elif isinstance(value, float):
                field_type = pa.float64()
            elif isinstance(value, str):
                field_type = pa.string()
            else:
                field_type = pa.string()
            fields.append(pa.field(key, field_type))

        return pa.schema(fields)

    def get_table_history(self, name: str) -> list[dict]:
        if not self.table_exists(name):
            return []

        oldest = self._oldest_version(name)
        return [
            {
                "version": oldest + i,
                "timestamp": datetime.now(UTC).isoformat(),
                "operation": "WRITE",
                "operationParameters": {"mode": "Append", "partitionBy": "[]"},
                "user": "test-user",
            }
            for i in range(len(self.history.get(name, ())))
        ]

    def add_to_batch(self, table: str, rows: list[dict]):
        self.write(table, rows, mode="append")

    def flush_all(self):
        pass

    def flush_batch(self, table_name: str):
        pass

    def flush_all_batches(self):
        pass

    def count(self, table_name: str) -> int:
        return len(self.tables.get(table_name, []))

    def merge_into(
        self,
        table_name: str,
        updates_data: list[dict[str, Any]],
        merge_key: str | list[str],
        update_columns: list[str],
    ) -> int:
        """
        Upsert rows via MERGE operation on key(s) (in-memory implementation).

        Performs idempotent upserts: if merge_key exists, update specified columns;
        otherwise insert new row.

        Args:
            table_name: Name of target table
            updates_data: List of dictionaries to upsert
            merge_key: Column name(s) to match on (e.g., "url_hash" or ["url_hash", "type"])
            update_columns: Columns to update on match (e.g., ["url", "discovered_at"])

        Returns:
            Number of rows affected

        Examples:
            >>> backend.merge_into(
            ...     "seed_urls",
            ...     [{"url": "https://example.com", "url_hash": "abc123", "discovered_at": "..."}],
            ...     merge_key="url_hash",
            ...     update_columns=["url", "discovered_at"]
            ... )
        """
        if not updates_data:
            return 0

        if table_name not in self.tables:
            self.tables[table_name] = []

        merge_keys = [merge_key] if isinstance(merge_key, str) else merge_key

        existing_data = self.tables[table_name]
        existing_index: dict[tuple, int] = {}
        for idx, row in enumerate(existing_data):
            row_key = tuple(row.get(k) for k in merge_keys)
            existing_index[row_key] = idx

        updates_count = 0
        inserts_count = 0

        for update_row in updates_data:
            row_key = tuple(update_row.get(k) for k in merge_keys)

            if row_key in existing_index:
                idx = existing_index[row_key]
                existing_row = existing_data[idx]
                for col in update_columns:
                    if col in update_row:
                        existing_row[col] = update_row[col]
                updates_count += 1
            else:
                existing_data.append(update_row)
                inserts_count += 1

        logger.debug(f"[InMemory merge_into] {table_name}: {updates_count} updated, {inserts_count} inserted")
        return updates_count + inserts_count

    def tombstone_urls(self, table_name: str, tombstones: list[TombstoneRecord | dict[str, Any]]) -> int:
        """Soft-delete retracted ``url_hash`` rows in memory (#417). Returns rows newly marked.

        Changed rows are copied and a new snapshot is pushed, as ``write`` does, so
        older versions keep the values they had before the retraction.
        """
        records = [t if isinstance(t, TombstoneRecord) else TombstoneRecord.model_validate(t) for t in tombstones]
        rows = self.tables.get(table_name)
        if not records or rows is None:
            return 0
        by_hash = {r.url_hash: r for r in records}
        updated: list[dict[str, Any]] = []
        marked = 0
        for row in rows:
            record = by_hash.get(row.get("url_hash"))
            if record is None or row.get("is_deleted"):
                updated.append(row)
                continue
            updated.append(
                {
                    **row,
                    "is_deleted": True,
                    "deleted_at": record.deleted_at.isoformat(),
                    "deleted_reason": record.reason,
                }
            )
            marked += 1
        if marked:
            self.tables[table_name] = updated
            if table_name not in self.history:
                self.history[table_name] = deque(maxlen=self.history_depth)
            self.history[table_name].append(list(updated))
            self._next_version[table_name] = self._next_version.get(table_name, 0) + 1
        return marked

    def append_to_table(self, table_name: str, records: list[dict[str, Any]]) -> None:
        if not records:
            return
        self.write(table_name, records, mode="append")

    def get_table_size(self, table_name: str) -> int:
        """Total bytes of all files under the table directory (0 if absent)."""
        table_path = self.get_table_path(table_name)
        if not table_path.exists():
            return 0
        return sum(p.stat().st_size for p in table_path.rglob("*") if p.is_file())

    def read_table(self, table_name: str, **kwargs) -> list[dict]:
        return self.read(table_name, **kwargs)

    def get_table_path(self, table_name: str) -> Path:
        if table_name in self.table_paths:
            return self.table_paths[table_name]
        return self.base_path / table_name

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        return False

# =====================================================================================
# =====================================================================================
def get_lakehouse_manager(mode: str | None = None, **kwargs) -> LakehouseManager | InMemoryBackend:
    from_env = mode is None
    mode = mode or os.getenv("DELTA_BACKEND", "lakehouse")

    if mode == "memory":
        # #621: an env typo or leftover DELTA_BACKEND=memory used to make a
        # whole crawl run write nowhere, with only a warning. Selecting the
        # ephemeral backend from the environment now needs an explicit opt-in;
        # code that passes mode="memory" deliberately (tests, demos) is unaffected.
        if from_env and os.getenv("ALLOW_INMEMORY_DELTA") != "1":
            raise RuntimeError(
                "DELTA_BACKEND=memory selects an ephemeral lake that loses every write "
                "when the process exits. Set ALLOW_INMEMORY_DELTA=1 to use it on purpose, "
                "or DELTA_BACKEND=lakehouse for durable storage."
            )
        logger.warning(
            "  Using in-memory Lakehouse backend! "
            "All data is ephemeral and will be lost when the process exits. "
            "Set DELTA_BACKEND='lakehouse' for persistent storage."
        )
        return InMemoryBackend(**kwargs)

    if "start_workers" not in kwargs:
        kwargs["start_workers"] = True
    return LakehouseManager.get_instance(**kwargs)

@contextmanager
def lakehouse_session(mode: str | None = None, **kwargs):
    mgr = get_lakehouse_manager(mode, **kwargs)
    try:
        yield mgr
    finally:
        if hasattr(mgr, "flush_all"):
            try:
                mgr.flush_all()
            except Exception as e:
                logger.error(f"Failed to flush lakehouse session: {e}", exc_info=True)
        if isinstance(mgr, LakehouseManager):
            LakehouseManager.reset_instance()

# =====================================================================================
# =====================================================================================

DeltaLakeManager = LakehouseManager
InMemoryDeltaManager = InMemoryBackend
get_delta_manager = get_lakehouse_manager
delta_session = lakehouse_session
