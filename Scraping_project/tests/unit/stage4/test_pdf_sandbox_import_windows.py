"""Regression (run-and-use pass, 2026-12-08): pdf_sandbox must import where signal.SIGKILL is missing (Windows).

It used to reference signal.SIGKILL at module level, so importing it (and large_doc_processor, and the test
collection that imports it) failed on Windows.
"""
import importlib
import signal

from src.stage4 import pdf_sandbox


def test_oom_signal_set_only_has_signals_the_platform_defines():
    expected = {getattr(signal, n) for n in ("SIGKILL", "SIGABRT", "SIGSEGV") if hasattr(signal, n)}
    assert pdf_sandbox._OOM_SIGNALS == expected


def test_module_imports_when_sigkill_is_missing(monkeypatch):
    monkeypatch.delattr(signal, "SIGKILL", raising=False)
    try:
        module = importlib.reload(pdf_sandbox)
        assert signal.SIGABRT in module._OOM_SIGNALS
        assert signal.SIGSEGV in module._OOM_SIGNALS
    finally:
        monkeypatch.undo()
        importlib.reload(pdf_sandbox)
