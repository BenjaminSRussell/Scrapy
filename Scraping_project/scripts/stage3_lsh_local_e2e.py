"""Local check: real text fingerprints (Rust MinHash) through FingerprintStore with
STAGE3_RUST_LSH off and on must make identical dedup decisions.

  cargo build --release --manifest-path stage3_minhash/Cargo.toml --bin stage3_lsh
"""

from __future__ import annotations

import os
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

WORDS = [f"w{i}" for i in range(5000)]  # wide vocabulary so unrelated documents do not overlap


def _docs(seed: int = 3) -> list[tuple[str, str]]:
    rng = random.Random(seed)
    base = [" ".join(rng.choice(WORDS) for _ in range(80)) for _ in range(12)]
    docs: list[tuple[str, str]] = []
    for i, text in enumerate(base):
        docs.append((f"https://example.test/p{i}", text))
        docs.append((f"https://example.test/p{i}-exact", text))
        words = text.split()
        words[rng.randrange(len(words))] = "changed"
        docs.append((f"https://example.test/p{i}-edit", " ".join(words)))
    docs.append(("https://example.test/unrelated", " ".join(rng.choice(WORDS) for _ in range(80))))
    rng.shuffle(docs)
    return docs


def _decisions(flag: str) -> tuple[list[bool], bool]:
    from src.stage3 import stage3_worker as w

    os.environ["STAGE3_RUST_LSH"] = flag
    store = w.FingerprintStore(0.5, None)
    out = []
    for url, text in _docs():
        sketch = w._minhash_for_text(text)
        out.append(store.is_similar(sketch) or not store.add(url, sketch))
    return out, store._rust is not None


def main() -> int:
    off, _ = _decisions("0")
    on, used_rust = _decisions("1")
    if not used_rust:
        print("FAIL: Rust LSH not used (is stage3_lsh built?)")
        return 1
    if on != off:
        print("MISMATCH", [i for i, (a, b) in enumerate(zip(off, on, strict=True)) if a != b])
        return 1
    print(f"OK: {len(off)} documents, {sum(off)} flagged as similar, Rust and datasketch decisions identical")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
