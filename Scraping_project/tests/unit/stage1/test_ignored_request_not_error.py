"""Regression (run-and-use pass, 2026-12-09): a request the spider drops on purpose (robots.txt, SSRF guard)
is logged as ignored at INFO, not as an ERROR "Unknown error" (the localhost crawl logged robots denials that way).
"""
import logging

from scrapy.exceptions import IgnoreRequest
from scrapy.http import Request
from twisted.python.failure import Failure

from src.stage1.experimental.base_spider import BaseSpider


class _Spider(BaseSpider):
    name = "ignored_test"


def test_ignore_request_logs_info_not_error(caplog):
    spider = _Spider.__new__(_Spider)
    spider.settings = None
    try:
        raise IgnoreRequest("Forbidden by robots.txt")
    except IgnoreRequest:
        failure = Failure()
    failure.request = Request("http://127.0.0.1:8781/private/secret.html")
    with caplog.at_level(logging.DEBUG):
        try:
            spider.handle_error(failure)
        except Exception:
            pass  # the rest of handle_error needs a live spider; the log line is what matters here
    errors = [r for r in caplog.records if r.levelno >= logging.ERROR and "Unknown error" in r.getMessage()]
    assert errors == []
    assert any("Request ignored" in r.getMessage() for r in caplog.records)
