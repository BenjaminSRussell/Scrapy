"""Writes the Python results for the url_policy rule matching and decide (the parity goldens).

Run from Scraping_project/:  python scripts/stage1_url_policy_golden.py
Writes stage1_url_policy/tests/fixtures/url_policy_cases.txt. Each line is ``<request>\t<response>``,
both canonical JSON (sort_keys, compact, ASCII escaped). The response is ``{"ok","value","error"}``.

Production runs on Linux, where ``fnmatch`` is case-sensitive. On Windows ``fnmatch`` lowercases both
sides, so the generator pins ``fnmatchcase`` to match the Rust port and the Linux behaviour.
"""

import fnmatch as _fnmatch
import itertools
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.stage1 import url_policy as up  # noqa: E402

FIXTURES = ROOT / "stage1_url_policy" / "tests" / "fixtures"

RULES = [
    "", "example.edu", "*.example.edu", "www.example.edu", "/calendar", "/calendar/",
    "example.edu/calendar", "https://example.edu/a", "https://example.edu/a/", "HTTP://EXAMPLE.edu/",
    "https://example.edu/a?x=1", "*/private/*", "*.pdf", "http*://*.edu/*", "[::1]",
    "http://[::1]:8080/x", "example.edu:8080", "/", "https://example.edu", "example.edu/",
    "a[bc]d", "*[!x]z", "*?", "user@example.edu", "example.edu/a;b", "sub.example.edu/x*",
    "Example.EDU", "*/Calendar*", "a[!]b]c",
]

URLS = [
    "", "https://example.edu/", "https://www.example.edu/calendar", "https://example.edu/calendar-archive",
    "https://example.edu/calendar/2024", "http://example.edu/a", "https://example.edu/a",
    "https://example.edu/a/b", "https://example.edu/a?x=1", "https://example.edu/a?x=2",
    "https://example.edu/private/doc.pdf", "https://evil-example.edu/", "https://notexample.edu/",
    "http://[::1]:8080/x", "https://user:pw@example.edu:443/p", "https://EXAMPLE.edu/Path",
    "https://example.edu/a;b", "https://example.edu/x;params", "https://example.edu/a/x;p",
    "ftp://example.edu/a", "https://example.edu", "example.edu/calendar", "  https://example.edu/a  ",
    "https://example.edu/%E4%B8%AD", "https://example.edu/é", "https://example.edu/abc",
    "https://example.edu/abd", "https://example.edu/ab/x", "https://sub.example.edu/x/y",
    "https://example.edu/?", "https://example.edu/#frag", "https://example.edu/a#frag",
    "https://x.edu:80/", "https://example.edu/Calendar", "https://example.edu/a]b",
    "https://example.edu./a", "https://WWW.Example.edu../calendar", "https://u@sub.example.edu.:8080/x/y",
]

HAND_DECIDE = [
    ("https://example.edu/", [], [], [], []),
    ("https://example.edu/", ["example.edu"], [], [], []),
    ("https://other.org/", ["example.edu"], [], [], []),
    ("https://example.edu/x", ["example.edu"], ["example.edu/x"], [], []),
    ("https://other.org/", [], [], [], ["other.org"]),
    ("https://a.edu/", [], [], ["b.edu", "a.edu"], []),
    ("https://a.edu/", ["x.org"], [], ["z.edu", "a.edu"], []),
    ("https://a.edu/", [], [], ["z.edu"], []),
    ("https://a.edu/", ["*.edu"], ["a.edu"], [], []),
    ("https://a.edu/", ["*.edu"], [], [], ["*.edu"]),
    ("https://ab.edu/", ["a*"], [], [], []),
    ("", [], [], [], []),
    ("https://a.edu/", [""], ["  "], [], []),
    ("https://a.edu/", ["/x", "a.edu"], [], [], []),
    ("https://a.edu/x/y", ["a.edu/x"], [], [], []),
]

POLICY_SETS = [
    ([], [], [], []),
    (["example.edu/calendar"], [], [], []),
    (["https://example.edu/a"], ["example.edu"], [], []),
    ([], ["*/private/*"], ["evil-example.edu"], ["example.edu"]),
    (["*.edu"], ["/calendar"], ["sub.example.edu"], ["https://example.edu/a?x=1", "a[bc]d"]),
]


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def rule_case(rule, url):
    req = {"op": "rule_matches", "args": {"rule": rule, "url": url}}
    value = up._rule_matches_py(rule, url)
    return canon(req) + "\t" + canon({"ok": True, "value": value, "error": None})


def decide_case(url, yaml_allow, yaml_block, redis_allow, redis_block):
    req = {
        "op": "decide",
        "args": {
            "url": url,
            "yaml_allow": list(yaml_allow),
            "yaml_block": list(yaml_block),
            "redis_allow": list(redis_allow),
            "redis_block": list(redis_block),
        },
    }
    d = up._decide_py(
        url,
        yaml_allow=tuple(yaml_allow),
        yaml_block=tuple(yaml_block),
        redis_allow=frozenset(redis_allow),
        redis_block=frozenset(redis_block),
    )
    value = {"allowed": d.allowed, "reason": d.reason, "rule": d.rule}
    return canon(req) + "\t" + canon({"ok": True, "value": value, "error": None})


def main():
    up.fnmatch = _fnmatch.fnmatchcase
    lines = [rule_case(rule, url) for rule, url in itertools.product(RULES, URLS)]
    lines += [decide_case(*case) for case in HAND_DECIDE]
    for url in URLS:
        for yaml_allow, yaml_block, redis_allow, redis_block in POLICY_SETS:
            lines.append(decide_case(url, yaml_allow, yaml_block, redis_allow, redis_block))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "url_policy_cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "url_policy cases")


if __name__ == "__main__":
    main()
