"""Regression (run-and-use pass, 2026-12-09): the disk guard must work where os.statvfs does not exist (Windows).

Before the fix, check_volume raised AttributeError there, and every Delta write failed with it
("module 'os' has no attribute 'statvfs'"), so stage1 discovery rows were lost on Windows.
"""
from collections import namedtuple

from src.utils import disk_guard

Usage = namedtuple("Usage", "total used free")


def test_no_statvfs_falls_back_to_disk_usage(tmp_path, monkeypatch):
    monkeypatch.delattr(disk_guard.os, "statvfs", raising=False)
    monkeypatch.setattr(disk_guard.shutil, "disk_usage", lambda _p: Usage(total=100, used=97, free=3))
    status = disk_guard.check_volume(tmp_path, 5, 5)
    assert round(status.free_percent) == 3
    assert status.shortfall is not None and "free space" in status.shortfall


def test_no_statvfs_with_room_has_no_shortfall(tmp_path, monkeypatch):
    monkeypatch.delattr(disk_guard.os, "statvfs", raising=False)
    monkeypatch.setattr(disk_guard.shutil, "disk_usage", lambda _p: Usage(total=100, used=10, free=90))
    assert disk_guard.check_volume(tmp_path, 5, 5).shortfall is None


def test_real_volume_check_does_not_raise(tmp_path):
    status = disk_guard.check_volume(tmp_path, 0, 0)
    assert status.shortfall is None or isinstance(status.shortfall, str)
