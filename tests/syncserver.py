"""Run the official Anki sync server (python -m anki.syncserver) for tests."""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import urllib.request

USERS = {"dev": "pw", "dev2": "pw2"}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start(base) -> tuple[subprocess.Popen, str]:
    port = free_port()
    env = {**os.environ, "SYNC_BASE": str(base), "SYNC_HOST": "127.0.0.1", "SYNC_PORT": str(port)}
    for i, (u, p) in enumerate(USERS.items(), 1):
        env[f"SYNC_USER{i}"] = f"{u}:{p}"
    proc = subprocess.Popen([sys.executable, "-m", "anki.syncserver"], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    url = f"http://127.0.0.1:{port}/"
    for _ in range(100):
        try:
            urllib.request.urlopen(url + "health", timeout=1)
            return proc, url
        except OSError:
            time.sleep(0.1)
    proc.kill()
    raise RuntimeError("sync server did not start")
