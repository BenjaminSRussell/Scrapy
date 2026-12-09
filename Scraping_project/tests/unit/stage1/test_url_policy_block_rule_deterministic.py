"""Regression (run-and-use pass 3, 2026-12-09, differential fuzz): when several Redis block rules match a URL,
the Python decision reported whichever came first in a frozenset, and string hashing is randomised per process.
The rule named in the decision changed with PYTHONHASHSEED. Rust (and the allow list) use sorted order, so the
Python block list is now sorted too."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
PROBE = """
import fnmatch, src.stage1.url_policy as up
up.fnmatch = fnmatch.fnmatchcase
d = up._decide_py('https://example.com/a', yaml_allow=(), yaml_block=(),
                  redis_allow=frozenset(), redis_block=frozenset(['EXAMPLE.com', 'example.com.', '*']))
print(d.rule)
"""


@pytest.mark.parametrize("seed", ["1", "2", "3", "4"])
def test_reported_block_rule_is_independent_of_hash_seed(seed):
    env = {**os.environ, "PYTHONHASHSEED": seed, "PYTHONPATH": str(REPO)}
    out = subprocess.run([sys.executable, "-c", PROBE], cwd=REPO, env=env, capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "*"  # sorted: '*' < 'EXAMPLE.com' < 'example.com.'; the first match in sorted order


@pytest.mark.parametrize("rule, url, expected", [
    ("example.com", "http://[x]/a", False),
    ("[x]", "http://[x]/a", False),
    ("x", "Https://[x]/[x]/x%20y#a b", True),   # the Rust port matches the host text 'x'
    ("example.com", "http://[::1/a", False),
    ("http://[x]/", "http://example.com/", False),
])
def test_malformed_bracket_host_matches_like_rust(rule, url, expected):
    import src.stage1.url_policy as up
    assert up._rule_matches_py(rule, url) is expected
