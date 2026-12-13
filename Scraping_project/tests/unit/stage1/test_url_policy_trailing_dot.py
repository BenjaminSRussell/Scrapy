"""Regression (review M4): a fully qualified host with a trailing dot (``evil.edu.``) must still hit block
rules written without it. Before the fix the URL host kept its dot and matched neither ``== rule`` nor
``endswith('.' + rule)``, so the URL was allowed."""

import pytest

import src.stage1.url_policy as up


@pytest.mark.parametrize(
    "rule, url",
    [
        ("evil.edu", "http://evil.edu./x"),
        ("evil.edu", "http://EVIL.EDU../x"),
        ("evil.edu", "http://www.evil.edu./x"),
        ("evil.edu", "http://u@evil.edu.:80/x"),
        ("evil.edu/x", "http://evil.edu./x/y"),
        ("http://evil.edu/x", "http://evil.edu./x"),
        ("*.evil.edu", "http://www.evil.edu./"),
    ],
)
def test_trailing_dot_host_matches_rule(rule, url):
    assert up._rule_matches_py(rule, url) is True


def test_trailing_dot_host_is_blocked():
    d = up._decide_py("http://evil.edu./x", yaml_allow=(), yaml_block=("evil.edu",), redis_allow=frozenset(), redis_block=frozenset())
    assert not d.allowed and d.reason == "block" and d.rule == "evil.edu"


def test_trailing_dot_does_not_widen_matches():
    assert up._rule_matches_py("evil.edu", "http://notevil.edu./x") is False
