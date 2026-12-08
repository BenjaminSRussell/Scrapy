"""Writes the Python results for the js_priority_queue pure rules (the parity goldens).

Run from Scraping_project/:  python scripts/stage1_js_queue_rules_golden.py
Writes stage1_js_queue_rules/tests/fixtures/cases.txt. Each line is ``<request>\t<response>``, both canonical JSON
(sort_keys, compact, ASCII escaped).
"""

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.stage1.processors import js_priority_queue as jpq  # noqa: E402

FIXTURES = ROOT / "stage1_js_queue_rules" / "tests" / "fixtures"
FRAMEWORKS = [None, "React", "vue", "ANGULAR", "next", "Nuxt", "svelte", "ember", "jquery", "x", "Next"]
URLS = ["https://a.edu/", "https://a.edu/app/x", "https://a.edu/Dashboard", "https://portal.edu/",
        "https://a.edu/console/1", "https://a.edu/apply", "https://a.edu/happy/path", "https://a.edu/none",
        "HTTPS://A.EDU/APP", ""]


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


def main():
    rng = random.Random(20261207)
    cases = []
    for size in range(0, 13):
        for max_size in (-1, 0, 1, 5, 12):
            cases.append(("overflow_count", {"size": size, "max_size": max_size},
                          jpq._overflow_count_py(size, max_size)))
    for _ in range(40):
        pri = [rng.randint(-5, 120) for _ in range(rng.randint(0, 12))]
        cases.append(("distribution", {"priorities": pri}, jpq._distribution_py(pri)))
    cases.append(("distribution", {"priorities": []}, jpq._distribution_py([])))
    for framework in FRAMEWORKS:
        for is_spa in (False, True):
            for url in URLS:
                base = rng.randint(0, 50)
                fw = framework if framework else None  # Python passes None for a falsy framework
                cases.append(("fallback_priority", {"base": base, "framework": fw, "is_spa": is_spa, "url": url},
                              jpq._fallback_priority_py(base, fw, is_spa, url)))
    for _ in range(200):
        base = rng.randint(0, 120)
        framework = rng.choice(FRAMEWORKS)
        is_spa = rng.random() < 0.4
        url = rng.choice(URLS)
        cases.append(("fallback_priority", {"base": base, "framework": framework, "is_spa": is_spa, "url": url},
                      jpq._fallback_priority_py(base, framework, is_spa, url)))
    lines = []
    for op, args, value in cases:
        req = {"op": op, "args": args}
        resp = {"ok": True, "value": value, "error": None}
        lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "js queue rule cases")


if __name__ == "__main__":
    main()
