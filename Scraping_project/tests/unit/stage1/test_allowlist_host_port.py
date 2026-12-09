"""Regression (run-and-use pass, 2026-12-09): the URL extractor's allowlist compares the host, not host:port.

With allowed_domains set, every link on a non-default port (a dev or staging site on 8781, say) used to be
dropped as "not allowed", so a crawl of such a site found nothing past the seed page. The Rust port matches
(stage1_url_extractor/tests/host_port.rs).
"""
import pytest

from src.stage1.processors.url_extractor import _is_valid_components_py as valid


@pytest.mark.parametrize(
    "netloc, domains, expected",
    [
        ("127.0.0.1:8781", ["127.0.0.1"], True),
        ("www.uconn.edu:8443", ["uconn.edu"], True),
        ("uconn.edu:443", ["uconn.edu"], True),
        ("evil.test:8443", ["uconn.edu"], False),
        ("uconn.edu.evil.test:8443", ["uconn.edu"], False),
        ("127.0.0.2:8781", ["127.0.0.1"], False),
        ("user:pw@www.uconn.edu:8443", ["uconn.edu"], True),
        ("[::1]:8080", ["::1"], True),
        ("example.test", ["example.test"], True),
    ],
)
def test_allowlist_compares_host_not_port(netloc, domains, expected):
    assert valid("https", netloc, domains) is expected
