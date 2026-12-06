"""Redis persistence check for the Stage 3 LSH index (flag off vs on).

Writes fingerprints through FingerprintStore in one process, then loads them into a
fresh process (what a worker restart does) and compares dedup decisions with the
flag off and on. Needs a Redis at REDIS_PORT (default 6379).

  cargo build --release --manifest-path stage3_minhash/Cargo.toml --bin stage3_lsh
  python scripts/stage3_redis_persistence_e2e.py write|probe <flag>
"""

from __future__ import annotations

import json
import os
import random
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import redis  # noqa: E402

from src.stage3 import stage3_worker as w  # noqa: E402

PORT = int(os.environ.get("REDIS_PORT", "6379"))
KEY = w._FINGERPRINT_KEY


def _client():
    return redis.Redis(host="127.0.0.1", port=PORT)


def _docs() -> list[tuple[str, str]]:
    rng = random.Random(42)
    words = [f"w{i}" for i in range(5000)]
    base = [" ".join(rng.choice(words) for _ in range(80)) for _ in range(10)]
    docs = [(f"https://ex.test/{i}", t) for i, t in enumerate(base)]
    for i, t in enumerate(base[:5]):
        ws = t.split()
        ws[rng.randrange(len(ws))] = "edited"
        docs.append((f"https://ex.test/{i}-edit", " ".join(ws)))
    docs.append(("https://ex.test/exact-0", base[0]))
    docs.append(("https://ex.test/new", " ".join(rng.choice(words) for _ in range(80))))
    return docs


def _run(mode: str, flag: str) -> dict:
    env = dict(os.environ, STAGE3_RUST_LSH=flag)
    out = subprocess.run(
        [sys.executable, __file__, mode, flag], env=env, capture_output=True, text=True, timeout=600
    )
    if out.returncode != 0:
        raise SystemExit(out.stderr)
    return json.loads(out.stdout.strip().splitlines()[-1])


def write(flag: str) -> None:
    os.environ["STAGE3_RUST_LSH"] = flag
    r = _client()
    r.delete(KEY)
    store = w.FingerprintStore(0.5, r)
    decisions = []
    for url, text in _docs():
        sketch = w._minhash_for_text(text)
        decisions.append(store.is_similar(sketch) or not store.add(url, sketch))
    print(json.dumps({"decisions": decisions, "rows": r.hlen(KEY), "rust": store._rust is not None}))


def probe(flag: str) -> None:
    os.environ["STAGE3_RUST_LSH"] = flag
    r = _client()
    store = w.FingerprintStore(0.5, r)
    loaded_rust = store._rust is not None
    probes = [w._minhash_for_text(t) for _, t in _docs()]
    print(json.dumps({"similar": [store.is_similar(p) for p in probes], "rust": loaded_rust, "rows": r.hlen(KEY)}))


def main() -> int:
    if len(sys.argv) == 3:
        (write if sys.argv[1] == "write" else probe)(sys.argv[2])
        return 0
    # Orchestrator: write with flag off, then probe a fresh process with flag off and with flag on.
    base = _run("write", "0")
    probe_off = _run("probe", "0")
    probe_on = _run("probe", "1")
    print(f"write(flag off): {sum(base['decisions'])} flagged, {base['rows']} rows in Redis")
    if not probe_on["rust"]:
        print("FAIL: Rust LSH not used on reload")
        return 1
    if probe_off["similar"] != probe_on["similar"]:
        print("MISMATCH on reload", probe_off["similar"], probe_on["similar"])
        return 1
    if probe_on["rows"] != base["rows"]:
        print("FAIL: Redis rows changed", probe_on["rows"], base["rows"])
        return 1
    print(f"OK: reload from Redis in a fresh process: flag off and on identical ({sum(probe_on['similar'])}/{len(probe_on['similar'])} probes similar), {probe_on['rows']} rows")
    # Write with the flag on too: decisions must match the flag-off write.
    on = _run("write", "1")
    if on["decisions"] != base["decisions"]:
        print("MISMATCH write", base["decisions"], on["decisions"])
        return 1
    print("OK: writes with flag on and off produce identical decisions")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
