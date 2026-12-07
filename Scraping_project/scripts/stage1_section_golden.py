"""Writes the Python section_of/looks_like_trap output for each URL in the corpus (the goldens).

Run from Scraping_project/:  python scripts/stage1_section_golden.py
Reads stage1_policy/tests/fixtures/section_urls.txt and writes section_urls.golden.txt next to it.
Each golden line is the compact JSON the Rust bin prints: {"section":...,"trap":...}.
Lines are taken with the trailing newline removed, as the Rust bin does.
"""
import json
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.stage1.section_noise import looks_like_trap, section_of  # noqa: E402

fixtures = Path(__file__).resolve().parent.parent / "stage1_policy" / "tests" / "fixtures"
urls = (fixtures / "section_urls.txt").read_text(encoding="utf-8").split("\n")
lines = []
for url in urls:
    if url == "":
        continue
    lines.append(json.dumps({"section": section_of(url), "trap": looks_like_trap(url)},
                            separators=(",", ":"), ensure_ascii=False))
(fixtures / "section_urls.golden.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
print(len(lines), "rows")
