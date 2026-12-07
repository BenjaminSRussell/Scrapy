"""Compare the Delta Lake outputs of two full-stack pipeline passes (for example flag off vs on).

Usage: python scripts/compare_fullstack_runs.py <run_a_data_dir> <run_b_data_dir> [--json out.json]

Each data dir is the /data mount of one pass (it holds delta/<table>/_delta_log). For every
table present in either run this prints the row count and a hash of the canonical rows, then
which columns differ. Columns that carry clock time, ids or timings are left out, because two
passes can never match on those. Rows are compared as sorted JSON, so row order does not matter.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

from deltalake import DeltaTable

VOLATILE = re.compile(r"(_at$|time|timestamp|date$|_id$|^id$|run_id|job_id|uuid|latency|duration|elapsed|_ms$|_seconds$)", re.I)


def list_tables(data_dir: Path) -> dict[str, Path]:
    root = data_dir / "delta"
    if not root.exists():
        return {}
    return {p.parent.relative_to(root).as_posix(): p.parent for p in root.rglob("_delta_log")}


def load_rows(path: Path) -> list[dict]:
    rows = DeltaTable(str(path)).to_pyarrow_table().to_pylist()
    return rows


def stable(row: dict, drop: set[str]) -> dict:
    return {k: v for k, v in row.items() if k not in drop}


def digest(rows: list[dict]) -> str:
    lines = sorted(json.dumps(r, sort_keys=True, default=str) for r in rows)
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()[:16]


def compare(a_dir: Path, b_dir: Path) -> list[dict]:
    a_tables, b_tables = list_tables(a_dir), list_tables(b_dir)
    report = []
    for name in sorted(set(a_tables) | set(b_tables)):
        entry: dict = {"table": name}
        if name not in a_tables or name not in b_tables:
            entry.update(status="only in one run", in_a=name in a_tables, in_b=name in b_tables)
            report.append(entry)
            continue
        a_raw, b_raw = load_rows(a_tables[name]), load_rows(b_tables[name])
        columns = sorted(set(a_raw[0]) | set(b_raw[0])) if a_raw and b_raw else []
        drop = {c for c in columns if VOLATILE.search(c)}
        a_rows = [stable(r, drop) for r in a_raw]
        b_rows = [stable(r, drop) for r in b_raw]
        differing = sorted(
            c for c in set(columns) - drop
            if sorted(json.dumps(r.get(c), sort_keys=True, default=str) for r in a_rows)
            != sorted(json.dumps(r.get(c), sort_keys=True, default=str) for r in b_rows)
        )
        entry.update(
            rows_a=len(a_rows),
            rows_b=len(b_rows),
            digest_a=digest(a_rows),
            digest_b=digest(b_rows),
            ignored_columns=sorted(drop),
            differing_columns=differing,
            status="identical" if digest(a_rows) == digest(b_rows) else "DIFFERS",
        )
        report.append(entry)
    return report


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("run_a", type=Path)
    parser.add_argument("run_b", type=Path)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    report = compare(args.run_a, args.run_b)
    print("| table | rows A | rows B | status | differing columns |")
    print("|---|---|---|---|---|")
    for e in report:
        if "rows_a" in e:
            print(f"| {e['table']} | {e['rows_a']} | {e['rows_b']} | {e['status']} | {', '.join(e['differing_columns']) or '-'} |")
        else:
            print(f"| {e['table']} | - | - | {e['status']} | - |")
    if args.json:
        args.json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    differs = [e for e in report if e.get("status") not in ("identical",)]
    return 1 if differs else 0


if __name__ == "__main__":
    sys.exit(main())
