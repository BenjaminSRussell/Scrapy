"""Optional Rust MinHash LSH index for Stage 3 (default off).

Enable with ``STAGE3_RUST_LSH=1``. The binary is ``STAGE3_LSH_BIN`` or
``stage3_minhash/target/release/stage3_lsh[.exe]``. Band parameters and query
results match ``datasketch.MinHashLSH`` (tests/unit/stage3/test_stage3_rust_lsh_parity.py).
Redis stays in Python (``FingerprintStore``). Any failure raises RuntimeError and the
caller falls back to datasketch.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path


def enabled() -> bool:
    return os.environ.get("STAGE3_RUST_LSH", "").strip().lower() in {"1", "true", "yes", "on"}


def _binary() -> Path | None:
    explicit = os.environ.get("STAGE3_LSH_BIN")
    if explicit:
        return Path(explicit)
    name = "stage3_lsh.exe" if os.name == "nt" else "stage3_lsh"
    path = Path(__file__).resolve().parents[2] / "stage3_minhash" / "target" / "release" / name
    return path if path.exists() else None


class RustLshIndex:
    """One stateful process per index. Calls are sequential (the worker is single-threaded per batch)."""

    def __init__(self, proc: subprocess.Popen) -> None:
        self._proc = proc

    @classmethod
    def open(cls, threshold: float, num_perm: int) -> RustLshIndex:
        binary = _binary()
        if binary is None:
            raise RuntimeError("stage3_lsh binary not built")
        proc = subprocess.Popen(
            [str(binary)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
        )
        index = cls(proc)
        reply = index._call({"op": "open", "threshold": threshold, "num_perm": num_perm})
        if "error" in reply:
            raise RuntimeError(reply["error"])
        return index

    def _call(self, payload: dict) -> dict:
        assert self._proc.stdin is not None and self._proc.stdout is not None
        self._proc.stdin.write(json.dumps(payload) + "\n")
        self._proc.stdin.flush()
        line = self._proc.stdout.readline()
        if not line:
            raise RuntimeError("stage3_lsh exited")
        reply = json.loads(line)
        if not isinstance(reply, dict):
            raise RuntimeError("bad reply")
        return reply

    def is_similar(self, values: list[int]) -> bool:
        reply = self._call({"op": "is_similar", "hashvalues": values})
        if "similar" not in reply:
            raise RuntimeError(reply.get("error", "bad reply"))
        return bool(reply["similar"])

    def add(self, key: str, values: list[int]) -> bool:
        reply = self._call({"op": "add", "key": key, "hashvalues": values})
        if "added" not in reply:
            raise RuntimeError(reply.get("error", "bad reply"))
        return bool(reply["added"])

    def close(self) -> None:
        if self._proc.stdin is not None:
            self._proc.stdin.close()
        self._proc.wait(timeout=10)
