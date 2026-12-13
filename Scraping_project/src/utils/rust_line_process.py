"""One long-lived process per Rust helper binary, speaking its line protocol (default bridges use it).

The helper binaries read one JSON request per stdin line and write one response line per request, and hold no
state between requests. Starting a process per call cost about 7 ms on Windows, which dominated the flag-on
crawl (about 60,000 calls on one link-heavy page). A process is now started once per binary path, reused for
every request, and restarted if it exits. A request that fails in the process is retried once on a fresh one.
"""

from __future__ import annotations

import atexit
import subprocess
import threading
from pathlib import Path
from typing import cast

_lock = threading.Lock()
_procs: dict[str, subprocess.Popen] = {}
spawns = 0  # processes started so far (tests and diagnostics)


def _start(binary: str) -> subprocess.Popen:
    global spawns
    spawns += 1
    return subprocess.Popen(
        [binary],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
        bufsize=1,
    )


def _kill(binary: str) -> None:
    proc = _procs.pop(binary, None)
    if proc is None:
        return
    for stream in (proc.stdin, proc.stdout):
        try:
            if stream is not None:
                stream.close()
        except OSError:
            pass
    try:
        proc.kill()
        proc.wait(timeout=5)
    except (OSError, subprocess.SubprocessError):
        pass


def _exchange(binary: str, line: str) -> str:
    proc = _procs.get(binary)
    if proc is None or proc.poll() is not None:
        _kill(binary)
        proc = _procs[binary] = _start(binary)
    proc.stdin.write(line + "\n")
    proc.stdin.flush()
    reply = proc.stdout.readline()
    if not reply.endswith("\n"):  # empty, or cut off mid-line: the helper died; retry on a fresh one
        raise OSError("helper closed its output")
    return cast("str", reply[:-1])


def request(binary: Path, line: str) -> str:
    """Send one request line to ``binary`` and return its one response line. Raises OSError when it cannot run."""
    key = str(binary)
    with _lock:
        try:
            return _exchange(key, line)
        except (OSError, ValueError):
            _kill(key)
            return _exchange(key, line)


def shutdown() -> None:
    with _lock:
        for key in list(_procs):
            _kill(key)


atexit.register(shutdown)
