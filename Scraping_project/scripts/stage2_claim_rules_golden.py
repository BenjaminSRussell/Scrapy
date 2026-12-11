"""Writes the Python results for the stage2 claim token choice (the parity goldens).

Run from Scraping_project/:  python scripts/stage2_claim_rules_golden.py
Writes stage2_claim_rules/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped). A non-ASCII url_hash is declined by Rust; its golden is the decline.
"""

import itertools
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.stage2 import stage2_worker as W  # noqa: E402

FIXTURES = ROOT / "stage2_claim_rules" / "tests" / "fixtures"
URLS = ["https://a.edu/x", "", "x y", "é/p", "  spaced  "]
HASHES = [None, "", "   ", "abc", " abc ", "\tab\n", "a\x1cb", "\x1c", "\x1c\x1d", "é1", "a\x0bb", "0123456789abcdef"]


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def main():
    lines = []
    for url, h in itertools.product(URLS, HASHES):
        req = {"op": "claim_token", "args": {"url": url, "url_hash": h}}
        if h is not None and not h.isascii():
            resp = {"ok": True, "value": None, "error": "declined"}
        else:
            resp = {"ok": True, "value": W._claim_token_py(url, h), "error": None}
        lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "stage2 claim cases")


if __name__ == "__main__":
    main()
