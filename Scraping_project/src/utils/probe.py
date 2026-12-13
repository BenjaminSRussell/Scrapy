"""Container health probes that need nothing beyond the Python stdlib (#181).

The worker image is ``python:3.11-slim``, which has no ``procps``, so the
``pgrep -f ...`` probes previously used in the Helm chart exited 127 (and,
run through ``/bin/sh -c``, would have matched the probe's own shell anyway).

Usage (exit code 0 = healthy, 1 = unhealthy)::

    python -m src.utils.probe alive <cmdline-substring>
    python -m src.utils.probe ready-redis            # REDIS_HOST / REDIS_PORT
    python -m src.utils.probe ready-disk             # lake volume watermarks (#561)
    python -m src.utils.probe ready-tcp <host> <port>
    python -m src.utils.probe container              # Docker HEALTHCHECK (#542)

``container`` is unhealthy if PID 1 (the container's main process) is gone or
a zombie; if ``REDIS_HOST`` is set and Redis does not answer PING; or if any
``HEALTHCHECK_TCP=host:port[,host:port]`` dependency is unreachable. Set
``HEALTHCHECK_REDIS=0`` to skip the Redis check.
"""

from __future__ import annotations

import os
import socket
import sys
from pathlib import Path
from typing import cast

from src.utils import rust_probe_parse

PROC = Path("/proc")


def _stat_state_py(stat: str) -> str:
    return stat.rsplit(")", 1)[1].split()[0]


def _stat_ppid_py(stat: str) -> int:
    return int(stat.rsplit(")", 1)[1].split()[1])


def _stat_state(stat: str) -> str:
    """Process state from a /proc stat line. Rust port when UTILS_RUST_PROBE_PARSE is on (default off)."""
    if rust_probe_parse.enabled():
        try:
            return rust_probe_parse.state(stat)
        except RuntimeError:
            pass  # the Python body below decides, and raises for a malformed line as before
    return _stat_state_py(stat)


def _stat_ppid(stat: str) -> int:
    """Parent pid from a /proc stat line. Rust port when UTILS_RUST_PROBE_PARSE is on (default off)."""
    if rust_probe_parse.enabled():
        try:
            return rust_probe_parse.ppid(stat)
        except RuntimeError:
            pass
    return _stat_ppid_py(stat)


def _tcp_deps_py(value: str) -> list[tuple[str, str, str]]:
    triples = []
    for dep in filter(None, (d.strip() for d in value.split(","))):
        host, _, port = dep.rpartition(":")
        triples.append((dep, host, port))
    return triples


def _tcp_triples(value: str) -> list[tuple[str, str, str]]:
    """HEALTHCHECK_TCP entries as (entry, host, port). Rust port when UTILS_RUST_PROBE_PARSE is on (default off)."""
    if rust_probe_parse.enabled():
        try:
            return cast("list[tuple[str, str, str]]", [tuple(t) for t in rust_probe_parse.tcp_deps(value)])
        except RuntimeError:
            pass
    return _tcp_deps_py(value)


def _ancestors(pid: int, proc: Path = PROC) -> set[int]:
    """This process and its parents (so the probe never matches itself or its shell)."""
    seen = {pid}
    while pid > 1:
        try:
            stat = (proc / str(pid) / "stat").read_text()
            pid = _stat_ppid(stat)  # field 4: ppid
        except (OSError, ValueError, IndexError):
            break
        seen.add(pid)
    return seen


def process_alive(pattern: str, proc: Path = PROC) -> bool:
    """True if some other process's command line contains ``pattern``."""
    needle = pattern.encode()
    skip = _ancestors(os.getpid(), proc)
    for entry in proc.iterdir():
        if not entry.name.isdigit() or int(entry.name) in skip:
            continue
        try:
            cmdline = (entry / "cmdline").read_bytes().replace(b"\0", b" ")
        except OSError:
            continue
        if needle in cmdline:
            return True
    return False


def tcp_ready(host: str, port: int, timeout: float = 3.0) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def redis_ready(timeout: float = 3.0) -> bool:
    """Redis answers PING (+PONG, or -NOAUTH which still proves it is up)."""
    from src.utils.redis_env import redis_settings

    settings = redis_settings()  # #511: same contract as the app
    host, port = settings.host, settings.port
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.settimeout(timeout)
            sock.sendall(b"PING\r\n")
            reply = sock.recv(64)
    except OSError:
        return False
    return reply.startswith(b"+PONG") or reply.startswith(b"-NOAUTH")


def disk_ready(path: str | None = None) -> tuple[bool, str]:
    """Lake volume is above its free-space and inode watermarks (#561).

    Readiness, not liveness: a full disk should take the pod out of rotation
    until space is reclaimed, not restart it. The same watermarks gate writes.
    """
    from src.core.config import get_config
    from src.utils.disk_guard import check_volume

    config = get_config()
    lake = path or os.getenv("DELTA_LAKE_PATH") or config.get("delta_lake.base_path", "./data/delta_lake")
    status = check_volume(
        lake,
        float(config.get("delta_lake.disk_min_free_percent", 5)),
        float(config.get("delta_lake.disk_min_free_inodes_percent", 5)),
    )
    return status.shortfall is None, status.shortfall or "ok"


def pid1_running(proc: Path = PROC) -> bool:
    """PID 1 exists and is not a zombie/dead (``/proc/1/stat`` state field)."""
    try:
        stat = (proc / "1" / "stat").read_text()
        state = _stat_state(stat)
    except (OSError, IndexError):
        return False
    return state not in ("Z", "X", "x")


def container_healthy(proc: Path = PROC, timeout: float = 3.0) -> tuple[bool, str]:
    """Docker HEALTHCHECK: main process alive plus its configured dependencies."""
    if not pid1_running(proc):
        return False, "main process (PID 1) not running"
    if os.getenv("REDIS_HOST") and os.getenv("HEALTHCHECK_REDIS", "1") != "0":
        if not redis_ready(timeout=timeout):
            return False, f"redis {os.getenv('REDIS_HOST')}:{os.getenv('REDIS_PORT', '6379')} not answering PING"
    for dep, host, port in _tcp_triples(os.getenv("HEALTHCHECK_TCP", "")):
        if not host or not port.isdigit() or not tcp_ready(host, int(port), timeout=timeout):
            return False, f"dependency {dep} unreachable"
    return True, "ok"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) == 2 and args[0] == "alive":
        ok = process_alive(args[1])
    elif args == ["ready-redis"]:
        ok = redis_ready()
    elif args == ["ready-disk"]:
        ok, why = disk_ready()
        if not ok:
            print(f"not ready: {why}", file=sys.stderr)
    elif len(args) == 3 and args[0] == "ready-tcp":
        ok = tcp_ready(args[1], int(args[2]))
    elif args == ["container"]:
        ok, why = container_healthy()
        if not ok:
            print(f"unhealthy: {why}", file=sys.stderr)
    else:
        print(__doc__, file=sys.stderr)
        return 2
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
