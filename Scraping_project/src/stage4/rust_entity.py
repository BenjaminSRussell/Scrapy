"""Optional Rust deterministic core for Stage 4 entity summarization (default off).

Enable with ``STAGE4_RUST_ENTITY=1``. The binary is ``STAGE4_ENTITY_BIN`` or
``stage4_entity/target/release/stage4_entity[.exe]``. Covers fact merge, the cluster
signature, citation numbering and marker embedding. Model calls stay in Python.
Any failure raises RuntimeError and the caller uses the Python implementation.
Parity: tests/unit/stage4/test_stage4_rust_entity_parity.py.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any, cast


def enabled() -> bool:
    return os.environ.get("STAGE4_RUST_ENTITY", "").strip().lower() in {"1", "true", "yes", "on"}


def _binary() -> Path | None:
    explicit = os.environ.get("STAGE4_ENTITY_BIN")
    if explicit:
        return Path(explicit)
    name = "stage4_entity.exe" if os.name == "nt" else "stage4_entity"
    path = Path(__file__).resolve().parents[2] / "stage4_entity" / "target" / "release" / name
    return path if path.exists() else None


def _call(payload: dict) -> dict:
    binary = _binary()
    if binary is None:
        raise RuntimeError("stage4_entity binary not built")
    try:
        proc = subprocess.run(
            [str(binary)],
            input=json.dumps(payload, ensure_ascii=False) + "\n",
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError(f"stage4_entity failed: {exc}") from exc
    if proc.returncode != 0 or not proc.stdout.strip():
        raise RuntimeError(f"stage4_entity exit {proc.returncode}: {proc.stderr.strip()}")
    reply = json.loads(proc.stdout.splitlines()[0])
    if "error" in reply:
        raise RuntimeError(reply["error"])
    return cast("dict[Any, Any]", reply)


def _key(fact: dict[str, Any]) -> list[str]:
    # Same normalisation as merge_facts / cluster_signature: str(x or "").
    return [str(fact.get("fact_text") or ""), str(fact.get("source_url") or "")]


def merge_keep(prior: list[dict[str, Any]], new: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Facts kept by merge_facts, in order (original objects)."""
    combined = prior + new
    reply = _call({"op": "merge", "prior": [_key(f) for f in prior], "new": [_key(f) for f in new]})
    return [combined[i] for i in reply["kept"]]


def cluster_signature(facts: list[dict[str, Any]], clusters: list[list[int]]) -> str:
    reply = _call({"op": "signature", "facts": [_key(f) for f in facts], "clusters": clusters})
    return cast("str", reply["signature"])


def citation_pairs(facts: list[dict[str, Any]]) -> list[tuple[int, int]]:
    """(citation_number, fact_index) for facts with truthy source_references."""
    reply = _call({"op": "citations", "has_refs": [bool(f.get("source_references", [])) for f in facts]})
    return [(int(n), int(i)) for n, i in reply["citations"]]


def embed(summary_text: str, numbers: list[int]) -> str:
    return cast("str", _call({"op": "embed", "summary": summary_text, "numbers": numbers})["text"])
