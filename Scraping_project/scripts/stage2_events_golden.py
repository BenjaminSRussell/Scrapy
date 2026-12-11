"""Writes the Python events_json_field output for each HTML fixture (the parity goldens).

Run from Scraping_project/:  python scripts/stage2_events_golden.py ../stage2_events/tests/fixtures
The flag is forced on, because the Rust port is only the extraction, not the flag check.
"""
import os
import sys
from pathlib import Path

os.environ["STAGE2_EVENT_EXTRACT_ENABLED"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.stage2.intelligent_analyzer import events_json_field  # noqa: E402

fixtures = Path(sys.argv[1])
for html_file in sorted(fixtures.glob("*.html")):
    html = html_file.read_text(encoding="utf-8")
    out = events_json_field(html)
    assert out is not None, "flag should be on"
    html_file.with_suffix(".events.json").write_text(out, encoding="utf-8", newline="\n")
    print(html_file.name, len(out))
