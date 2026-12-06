"""Stage3Worker._deduplicate_documents across processes, through the real worker path.

Process A dedups batch 1 (writes fingerprints to Redis). Process B, a fresh worker,
dedups batch 2, which repeats some of batch 1 and adds new pages. Survivors must
match between flag off and flag on (Redis via REDIS_HOST/REDIS_PORT).

  REDIS_PORT=16379 STAGE3_LSH_BIN=... python scripts/stage3_worker_dedup_e2e.py
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def _batches() -> tuple[list[dict], list[dict]]:
    rng = random.Random(7)
    words = [f"w{i}" for i in range(5000)]
    base = [" ".join(rng.choice(words) for _ in range(90)) for _ in range(6)]
    b1 = [{"url_hash": f"h{i}", "url": f"https://site.test/{i}", "text_content": t} for i, t in enumerate(base)]
    edit = base[0].split()
    edit[10] = "changed"
    b2 = [
        {"url_hash": "h0-copy", "url": "https://site.test/0-copy", "text_content": base[0]},  # repeat of b1
        {"url_hash": "h0-edit", "url": "https://site.test/0-edit", "text_content": " ".join(edit)},
        {"url_hash": "h9", "url": "https://site.test/9", "text_content": " ".join(rng.choice(words) for _ in range(90))},
    ]
    return b1, b2


def _dedup(batch: list[dict]) -> list[str]:
    from src.stage3.stage3_worker import Stage3Worker

    worker = Stage3Worker.__new__(Stage3Worker)  # skip __init__: no Delta/Postgres needed for dedup
    worker.SIMILARITY_THRESHOLD = 0.5
    survivors = asyncio.run(worker._deduplicate_documents(batch))
    return [d["url_hash"] for d in survivors]


def child(flag: str, which: str) -> None:
    os.environ["STAGE3_RUST_LSH"] = flag
    from src.stage3 import stage3_worker as w

    b1, b2 = _batches()
    if which == "a":
        print(json.dumps({"survivors": _dedup(b1)}))
    else:
        print(json.dumps({"survivors": _dedup(b2)}))
    assert w.FingerprintStore is not None


def run_child(flag: str, which: str) -> list[str]:
    env = dict(os.environ, STAGE3_RUST_LSH=flag)
    out = subprocess.run([sys.executable, __file__, "--child", flag, which], env=env, capture_output=True, text=True, timeout=600)
    if out.returncode != 0:
        raise SystemExit(out.stderr[-2000:])
    return json.loads(out.stdout.strip().splitlines()[-1])["survivors"]


def main() -> int:
    if len(sys.argv) == 4 and sys.argv[1] == "--child":
        child(sys.argv[2], sys.argv[3])
        return 0
    results = {}
    for flag in ("0", "1"):
        # Clear the shared fingerprint key so each flag starts from an empty Redis.
        import redis

        redis.Redis(host="127.0.0.1", port=int(os.environ.get("REDIS_PORT", "6379"))).delete("stage3:minhash:fingerprints")
        a = run_child(flag, "a")
        b = run_child(flag, "b")
        results[flag] = (a, b)
    if results["0"] != results["1"]:
        print("MISMATCH", results)
        return 1
    a, b = results["1"]
    print(f"batch A survivors (fresh Redis): {a}")
    print(f"batch B survivors (new process, Redis reload): {b}")
    if "h0-copy" in b or "h0-edit" in b:
        print("NOTE: a duplicate of batch A survived")
    if "h9" not in b:
        print("FAIL: a new page was dropped")
        return 1
    print("OK: flag off and on survivors identical across processes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
