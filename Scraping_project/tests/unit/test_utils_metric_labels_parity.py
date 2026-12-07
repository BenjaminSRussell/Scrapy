"""Parity for the optional Rust metric label helpers (UTILS_RUST_METRIC_LABELS, default off).

Goldens: utils_metric_labels/tests/fixtures/metric_labels_cases.txt (scripts/utils_metric_labels_golden.py).
Each line is ``<request>\t<response>``. The Python bodies are checked on every case; the Rust bin is
checked on a sample (one process per call) when it is built.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.utils import metric_labels as ml
from src.utils import rust_metric_labels

GOLDEN = Path(__file__).resolve().parents[2] / "utils_metric_labels" / "tests" / "fixtures" / "metric_labels_cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_metric_labels.binary_path() is None, reason="utils_metric_labels binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def _python_response(req):
    a = req["args"]
    if req["op"] == "bounded_site_token":
        value = ml._bounded_site_token_py(a["value"])
    else:
        value = ml._bound_stage_py(a["value"], default=a["default"])
    return _canon({"ok": True, "value": value, "error": None})


def test_flag_off_by_default(monkeypatch):
    monkeypatch.delenv("UTILS_RUST_METRIC_LABELS", raising=False)
    monkeypatch.setattr(rust_metric_labels, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert ml.bounded_site_token("uconn-01") == "uconn-01"
    assert ml.bound_stage("Stage2", default="unknown") == "stage2"


def test_python_bodies_match_goldens():
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _python_response(req) == want, f"line {i}: {req_text}"
    assert len(CASES) > 150


@needs_bin
def test_rust_bridge_matches_sampled_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_METRIC_LABELS", "1")
    for i, (req_text, want) in enumerate(CASES[::4]):
        req = json.loads(req_text)
        resp = rust_metric_labels.call(req["op"], req["args"])
        assert _canon(resp) == want, f"sample {i}: {req_text}"


@needs_bin
def test_flag_on_routes_to_rust(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_METRIC_LABELS", "1")
    assert ml.bounded_site_token(" uconn-01 ") == "uconn-01"
    assert ml.bounded_site_token("bad site") == "rejected"
    assert ml.bound_stage("", default="Stage1") == "stage1"
    assert ml.bound_stage("Stage 2", default="unknown") == "rejected"
