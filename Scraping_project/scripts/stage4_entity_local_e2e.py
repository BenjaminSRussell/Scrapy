"""Local check: Stage 4 deterministic core, flag off vs on, on a realistic fact set.

  cargo build --release --manifest-path stage4_entity/Cargo.toml --bin stage4_entity
"""

from __future__ import annotations

import os
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.stage4 import entity_summarization as es  # noqa: E402

SOURCES = ["https://news.example.test/a", "https://news.example.test/b", "https://wiki.example.test/ünïcode"]
SENTENCES = [
    "Jane Doe joined the Lab in 2019.",
    "Jane Doe leads the Lab's ground-water project.",
    "Jane Doe received the 2021 award for \"public data\".",
    "Jane Doe joined the Lab in 2019.",
]


def _facts() -> list[dict]:
    facts = []
    for i, src in enumerate(SOURCES):
        for j, text in enumerate(SENTENCES):
            facts.append(
                {
                    "fact_text": text,
                    "source_url": src,
                    "publication_date": datetime(2020 + j, 1, 1, tzinfo=UTC),
                    "source_references": [{"source_url": src}] if (i + j) % 2 == 0 else [],
                }
            )
    return facts


def _run(flag: str) -> tuple[list[str], str, dict, str]:
    os.environ["STAGE4_RUST_ENTITY"] = flag
    facts = _facts()
    merged = es.merge_facts(facts[:5], facts[5:])
    clusters = [[0, 3, 6], [1, 4, 7], [2, 5, 8, 9, 10, 11]]
    signature = es.cluster_signature(merged, [c for c in clusters if all(x < len(merged) for x in c)])
    citations = es.AbstractiveSummarizer._create_citations(None, merged)
    summary = es.AbstractiveSummarizer._embed_citations(None, "Jane Doe joined the Lab.", citations)
    return [m["fact_text"] for m in merged], signature, {k: len(v) for k, v in citations.items()}, summary


def main() -> int:
    off = _run("0")
    on = _run("1")
    if off != on:
        print("MISMATCH\n off:", off, "\n on: ", on)
        return 1
    print(f"OK: {len(off[0])} merged facts, {len(off[2])} citations, flag-off and Rust outputs identical")
    print(f"    summary: {off[3]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
