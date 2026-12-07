"""Writes the Python results for the feed_parser link-choice helpers (the parity goldens).

Run from Scraping_project/:  python scripts/stage1_feed_links_golden.py
Writes stage1_feed_links/tests/fixtures/cases.txt. Each line is ``<request>\\t<response>``, both canonical
JSON (sort_keys, compact, ASCII escaped). The response is ``{"ok","value","error"}``.
"""

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.stage1 import feed_parser as fp  # noqa: E402

FIXTURES = ROOT / "stage1_feed_links" / "tests" / "fixtures"
KIND_NAMES = ["rss", "RSS", "Rss", "rdf", "RDF", "channel", "CHANNEL", "feed", "Feed", "FEED",
              "entry", "", "unknown", "rssx", " rss", "atom", "ITEM", "feeds"]
LINKS = [None, "", " ", "https://x.example/a", "#n", " /r ", "mailto:x@y", "http://a.example/x",
         "javascript:void(0)", "data:text/plain,x", "　https://d.example/中", "//cdn.example/z"]
PERMS = [None, "", "true", "false", "FALSE", " False ", "maybe", " true", "\tfalse\n"]
TEXTS = ["", " ", "http://g.example/1", "#frag", "/g/2", " https://g.example/3 ", "mailto:a@b",
         "https://g.example/4?x=1", "urn:g"]
RELS = [None, "", " ", "alternate", "Alternate", " alternate ", "self", "enclosure", "replies", "via",
        "edit", "edit-media", "EDIT", "related", "first", "Self"]
HREFS = ["", " ", "#frag", " #x", "javascript:void(0)", "mailto:a@b", "data:x", "/rel/path", " /p ",
         "http://a.example/x", "https://b.example/y?q=1", "\t https://c.example/ ", "urn:x",
         "HTTP://upper", "　https://d.example/中", "//cdn.example/z", "http://a.example/#f"]
IDS = [None, "", "http://id.example/1", "https://id.example/2", "urn:id", " https://ws.example/ ",
       "ftp://no", "HTTP://id"]
URL_POOL = ["http://a/1", "http://a/2", "http://a/1", "https://b/x", "", "http://c/9", "http://a/2"]


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def main():
    rng = random.Random(20261207)
    cases = []
    for name in KIND_NAMES:
        cases.append(("kind", {"name": name}, fp._kind_name_py(name)))
    for _ in range(300):
        items = []
        for _ in range(rng.randint(0, 4)):
            guids = [[rng.choice(PERMS), rng.choice(TEXTS)] for _ in range(rng.randint(0, 3))]
            items.append({"link": rng.choice(LINKS), "guids": guids})
        args = {"items": items}
        cases.append(("rss_choose", args, fp._rss_choose_py(items)))
    for _ in range(300):
        entries = []
        for _ in range(rng.randint(0, 4)):
            links = [[rng.choice(RELS), rng.choice(HREFS)] for _ in range(rng.randint(0, 4))]
            links = [{"rel": r, "href": h} for r, h in links]
            entries.append({"links": links, "id": rng.choice(IDS)})
        args = {"entries": entries}
        cases.append(("atom_choose", args, fp._atom_choose_py(entries)))
    for _ in range(200):
        urls = [rng.choice(URL_POOL) for _ in range(rng.randint(0, 8))]
        limit = rng.randint(0, 5)
        cases.append(("unique", {"urls": urls, "limit": limit}, fp._unique_py(urls, limit)))

    lines = []
    for op, args, value in cases:
        req = {"op": op, "args": args}
        resp = {"ok": True, "value": value, "error": None}
        lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "feed link cases")


if __name__ == "__main__":
    main()
