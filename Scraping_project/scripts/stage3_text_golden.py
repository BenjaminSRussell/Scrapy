"""Writes the Python results for the stage 3 text helpers (the parity goldens).

Run from Scraping_project/:  python scripts/stage3_text_golden.py
Writes stage3_text/tests/fixtures/truncate_cases.txt. Each line is ``<request>\t<response>``, both
canonical JSON (sort_keys, compact, ASCII escaped), where the response is ``{"ok","value","error"}``.
"""

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.utils.text_truncate import truncate_text  # noqa: E402
from src.stage3.quantized_model import quantized_offline_summary  # noqa: E402

FIXTURES = ROOT / "stage3_text" / "tests" / "fixtures"

HAND = [
    ("", 10), ("hello", 10), ("hello", 0), ("hello", -3),
    ("One. Two. Three. Four.", 12), ("One. Two. Three. Four.", 15),
    ("Dr. Smith went home. Then he slept well.", 30),
    ("J. Smith and e.g. the U.S. team won. Great day today.", 40),
    ("Wait! Really? Yes… indeed. Done now and forever more.", 25),
    ("Quote \"done.\" Next sentence continues here for a while.", 25),
    ("word word word word word word word word", 14),
    ("supercalifragilisticexpialidocious and more", 8),
    ("line one\nline two is longer than the budget here", 20),
    ("tab\tseparated\twords that go on for quite a while", 18),
    ("café naïve résumé 北京 日本語 テキスト です。 次の文です。", 20),
    ("éééééééé", 5),
    ("👍🏽👍🏽👍🏽👍🏽👍🏽👍🏽", 4),
    ("a‍b‍c‍d‍e‍f‍g‍h", 5),
    ("x️y️z️w️v️", 3),
    ("一。二。三。四。五。六。七。八。", 6),
    ("Dept. head sat. Dept. chair sat there now.", 24),
    ("Ends with a period.", 19), ("Ends with a period.", 18),
    ("abc", 2), ("abc", 1), ("abc", 3),
]

ALPHABET = [
    "a", "b", "Z", "é", "é", ".", "!", "?", "…", "。", "！", "？", " ", " ", "\n", "\t",
    "'", "”", ")", "]", "Dr", "e.g", "J", "U.S", "‍", "️", "\U0001f3fd", "👍", "-", ",",
    "Prof", "word", "sentence", "北", "ß",
]


def random_cases(seed: int, count: int):
    rng = random.Random(seed)
    out = []
    for _ in range(count):
        text = "".join(rng.choice(ALPHABET) for _ in range(rng.randint(0, 40)))
        limit = rng.randint(-1, 60)
        ratio = rng.choice([0.5, 0.25, 0.9, 0.0, 1.0])
        out.append((text, limit, ratio))
    return out


def main():
    cases = [(t, lim, "…", 0.5) for t, lim in HAND]
    cases += [(t, lim, "…", r) for t, lim, r in random_cases(20261206, 400)]
    cases += [(t, lim, "...", 0.5) for t, lim in HAND[:6]]
    lines = []
    for text, limit, ellipsis, ratio in cases:
        req = {"op": "truncate", "args": {"text": text, "limit": limit, "ellipsis": ellipsis, "min_ratio": ratio}}
        value = truncate_text(text, limit, ellipsis=ellipsis, min_ratio=ratio)
        resp = {"ok": True, "value": value, "error": None}
        lines.append(canon(req) + "\t" + canon(resp))
    FIXTURES.mkdir(parents=True, exist_ok=True)
    (FIXTURES / "truncate_cases.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(len(lines), "truncate cases")

    qlines = []
    qcases = [(t, m) for t, _l in HAND for m in (5, 20, 60)]
    qcases += [("Alpha one. Beta two. Gamma three.", 100), ("  . . .  ", 10), ("", 10), ("No period here", 50)]
    qcases += [("A.B.C. D. E.", 3), ("Sentence one is here. Sentence two is also here. Three.", 25)]
    rng = random.Random(652)
    for _ in range(300):
        text = "".join(rng.choice(ALPHABET + ["."]) for _ in range(rng.randint(0, 60)))
        qcases.append((text, rng.randint(-2, 70)))
    for text, max_chars in qcases:
        req = {"op": "quantized_summary", "args": {"text": text, "max_chars": max_chars}}
        value = quantized_offline_summary(text, max_chars=max_chars)
        qlines.append(canon(req) + "\t" + canon({"ok": True, "value": value, "error": None}))
    (FIXTURES / "quantized_cases.txt").write_text("\n".join(qlines) + "\n", encoding="utf-8", newline="\n")
    print(len(qlines), "quantized cases")


def canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"))


if __name__ == "__main__":
    main()
