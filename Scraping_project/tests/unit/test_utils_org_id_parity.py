"""Parity for the optional Rust org_catalog.resolve_org_id (UTILS_RUST_ORG_ID, default off).

Goldens: utils_org_id/tests/fixtures/cases.txt (scripts/utils_org_id_golden.py).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.utils import rust_org_id as bridge
from src.utils import org_catalog as oc

GOLDEN = Path(__file__).resolve().parents[2] / "utils_org_id" / "tests" / "fixtures" / "cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(bridge.binary_path() is None, reason="utils_org_id binary not built")


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


@needs_bin
def test_bridge_matches_goldens(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_ORG_ID", "1")
    for i, (req_text, want) in enumerate(CASES):
        req = json.loads(req_text)
        assert _canon(bridge.call(req["op"], req["args"])) == want, f"line {i}: {req_text}"
    assert len(CASES) > 20


def test_flag_on_routes_to_rust(monkeypatch):
    monkeypatch.setenv("UTILS_RUST_ORG_ID", "1")
    assert oc.resolve_org_id("  Acme-1 ") == "Acme-1"
    assert oc.resolve_org_id("   ") == "local"
    with pytest.raises(oc.OrgCatalogError, match="must match"):
        oc.resolve_org_id("-bad")

