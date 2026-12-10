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


def cluster(similarity_matrix: Any, threshold: float) -> list[list[int]] | None:
    """``_cluster_facts`` in Rust, or None when declined (the caller runs Python).

    Declined: not a NumPy 2 2-D square float32/float64 array. NumPy 2 compares a
    float32 cell with a Python float in float32 (NEP 50); the dtype is passed so
    Rust compares in the same precision. Floats travel as IEEE-754 f64 bit hex.
    """
    import struct

    import numpy as np

    if int(np.__version__.split(".")[0]) < 2:
        return None
    if not isinstance(similarity_matrix, np.ndarray) or similarity_matrix.ndim != 2:
        return None
    rows, cols = similarity_matrix.shape
    if rows != cols or similarity_matrix.dtype not in (np.float32, np.float64):
        return None
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
        return None

    def hex64(x: float) -> str:
        return struct.pack(">d", float(x)).hex()

    matrix = [[hex64(x) for x in row] for row in similarity_matrix.tolist()]
    reply = _call(
        {"op": "cluster", "matrix": matrix, "threshold": hex64(threshold), "dtype": str(similarity_matrix.dtype)}
    )
    return [[int(j) for j in c] for c in reply["clusters"]]


def entity_sentences(content: str, entity_name: str, min_len: int, max_len: int) -> list[str] | None:
    """``_extract_sentences`` + ``_filter_entity_sentences`` in Rust, or None when declined.

    Declined: non-str or non-ASCII text (Python's Unicode strip/lower/len stay in
    Python), and bounds that are not ints within int64.
    """
    if not isinstance(content, str) or not isinstance(entity_name, str):
        return None
    if not content.isascii() or not entity_name.isascii():
        return None
    for bound in (min_len, max_len):
        if isinstance(bound, bool) or not isinstance(bound, int) or not (-(2**63) <= bound < 2**63):
            return None
    reply = _call(
        {"op": "sentences", "content": content, "entity_name": entity_name, "min_len": min_len, "max_len": max_len}
    )
    return [str(s) for s in reply["sentences"]]
