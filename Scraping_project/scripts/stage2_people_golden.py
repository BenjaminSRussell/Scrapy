"""Writes the Python extract_people() output for each people fixture (the parity goldens).

Run from Scraping_project/:  python scripts/stage2_people_golden.py ../stage2_events/tests/people_goldens
The fixtures are read from tests/fixtures/people_directory. Each golden is the compact JSON
list of to_record() dicts, the same text the Rust bin prints with --url.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.stage2.people_directory import extract_people  # noqa: E402

URL = "https://uconn.edu/biology/people"
fixtures = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "people_directory"
out_dir = Path(sys.argv[1])
out_dir.mkdir(parents=True, exist_ok=True)
for html_file in sorted(fixtures.glob("*.html")):
    html = html_file.read_text(encoding="utf-8")
    rows = [p.to_record() for p in extract_people(html, URL, enabled=True)]
    text = json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
    (out_dir / (html_file.stem + ".people.json")).write_text(text, encoding="utf-8", newline="\n")
    print(html_file.name, len(rows))
