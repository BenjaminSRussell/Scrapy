"""Writes the Python results for _visible_words (the parity goldens).

Run from Scraping_project/:  python scripts/utils_soft_ban_golden.py
Writes utils_soft_ban/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical
JSON (sort_keys, compact, ASCII escaped). The response is ``{"ok","value","error"}``.
"""

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.utils import soft_ban as sb  # noqa: E402

FIXTURES = ROOT / "utils_soft_ban" / "tests" / "fixtures"
HAND = [
    "", " ", "hello world", "<p>one two</p>", "<SCRIPT>var x=1;</SCRIPT> visible words here",
    "<style>\n.a{}\n</style>text", "<script>unclosed words", "a<b", "x <!-- c --> y", "tags<br/>glue",
    " nbsp sep", "one two", "a\x1cb", "<img src='a>b'>after", "<<>>", "line1\nline2\r\nline3",
    "中文 字 <b>测试</b>", "<STYLE>x</style>tail", "<script>a</script><script>b</script> c",
    "<style>a</style>b<style>c</style>", "\t　tabs　", "café <i>naïve</i>",
    "<div\nclass='x'>multi\nline</div>", "text\x0bvt\x0cff", "<a href=\"x\">link</a>",
]
POOL = ["<p>", "</p>", "<script>", "</script>", "<style>", "</style>", "word", " ", "\n", "<b x='y'>",
        "<!--", "-->", "é", "\t", "<", ">", "SCRIPT", "</STYLE>", " ", "x"]


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def main():
    docs = list(HAND)
    rng = random.Random(20261207)
    for _ in range(300):
        docs.append("".join(rng.choice(POOL) for _ in range(rng.randint(0, 40))))
    lines = []
    for html in docs:
        req = {"op": "visible_words", "args": {"html": html}}
        resp = {"ok": True, "value": sb._visible_words_py(html), "error": None}
        lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "visible_words cases")


if __name__ == "__main__":
    main()
