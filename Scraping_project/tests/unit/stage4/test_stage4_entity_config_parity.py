"""Parity for the optional Rust config validator (STAGE4_RUST_ENTITY_CONFIG, default off).

Goldens: stage4_entity_config/tests/fixtures/config_cases.txt (scripts/stage4_entity_config_golden.py).
The Rust test checks the same goldens; this test runs the built bin when present.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.stage4 import entity_config, rust_entity_config
from src.stage4.entity_config import EntityConfigError

GOLDEN = Path(__file__).resolve().parents[3] / "stage4_entity_config" / "tests" / "fixtures" / "config_cases.txt"
CASES = [line.split("\t", 1) for line in GOLDEN.read_text(encoding="utf-8").splitlines()]
needs_bin = pytest.mark.skipif(rust_entity_config._binary() is None, reason="stage4_entity_config binary not built")


def test_flag_off_keeps_python(monkeypatch):
    monkeypatch.delenv("STAGE4_RUST_ENTITY_CONFIG", raising=False)
    monkeypatch.setattr(rust_entity_config, "config_from_mapping",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("no Rust")))
    assert entity_config.config_from_mapping({"batch_size": 7}, source="x").batch_size == 7
    with pytest.raises(EntityConfigError, match="batch_size must be >= 1, got 0"):
        entity_config.config_from_mapping({"batch_size": 0}, source="x")


@needs_bin
@pytest.mark.parametrize("req_text,want", CASES, ids=[str(i) for i in range(len(CASES))])
def test_rust_response_matches_golden(req_text, want):
    req = json.loads(req_text)
    a = req["args"]
    resp = rust_entity_config.config_from_mapping(json.loads(a["raw_json"]), a["source"])
    assert json.dumps(resp, sort_keys=True, separators=(",", ":")) == want


@needs_bin
def test_flag_on_matches_python_messages(monkeypatch):
    monkeypatch.setenv("STAGE4_RUST_ENTITY_CONFIG", "1")
    with pytest.raises(EntityConfigError, match=r"cfg\.yml: entity_summarization\.input_source must be one of"):
        entity_config.config_from_mapping({"input_source": "csv"}, source="cfg.yml")
    cfg = entity_config.config_from_mapping({"similarity_threshold": 1}, source="x")
    assert cfg.similarity_threshold == 1.0 and isinstance(cfg.similarity_threshold, float)
