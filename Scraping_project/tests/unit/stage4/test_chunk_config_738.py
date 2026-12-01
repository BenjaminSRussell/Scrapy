"""stage4.chunk_size / chunk_overlap are read from config.yml (#738)."""

import pytest
import yaml
from pathlib import Path

from src.stage4 import large_doc_processor as ldp

REPO_CONFIG = Path(__file__).resolve().parents[3] / "config.yml"


@pytest.fixture
def no_delta(monkeypatch):
    monkeypatch.setattr(ldp, "get_delta", lambda: object())


class _Cfg:
    def __init__(self, values):
        self._values = values

    def get(self, key, default=None):
        return self._values.get(key, default)

    def get_section(self, section):
        return {}


def _patch_config(monkeypatch, stage4):
    values = {f"stage4.{k}": v for k, v in stage4.items()}
    monkeypatch.setattr("src.core.config.get_config", lambda: _Cfg(values))


def test_processor_reads_chunk_settings_from_config(monkeypatch, no_delta):
    _patch_config(monkeypatch, {"chunk_size": 4000, "chunk_overlap": 100})
    proc = ldp.LargeDocProcessor()
    assert (proc.CHUNK_SIZE, proc.OVERLAP) == (4000, 100)


def test_processor_defaults_when_keys_absent(monkeypatch, no_delta):
    _patch_config(monkeypatch, {})
    proc = ldp.LargeDocProcessor()
    assert (proc.CHUNK_SIZE, proc.OVERLAP) == (5000, 500)


def test_processor_rejects_overlap_not_below_size(monkeypatch, no_delta):
    _patch_config(monkeypatch, {"chunk_size": 100, "chunk_overlap": 100})
    with pytest.raises(ValueError):
        ldp.LargeDocProcessor()


def test_repo_config_chunk_settings_are_valid():
    stage4 = yaml.safe_load(REPO_CONFIG.read_text(encoding="utf-8"))["stage4"]
    ldp.validate_chunking(stage4["chunk_size"], stage4["chunk_overlap"])
