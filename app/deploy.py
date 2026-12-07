"""Supervise one web process and three private Streamable HTTP MCP processes."""

import os
import signal
import socket
import subprocess
import sys
from time import monotonic, sleep

from .mcp_servers import PROFILES
from .seed import seed
from .settings import validate_deployment
from .storage import initialize


def wait_for_port(process, port):
    deadline = monotonic() + 25
    while process.poll() is None and monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1):
                return
        except OSError:
            sleep(.15)
    raise RuntimeError(f"The MCP server on port {port} failed to start.")


def main():
    validate_deployment()
    seed()
    initialize()
    children = []

    def stop(signum, frame):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        env = os.environ.copy()
        for profile, port in PROFILES.items():
            process = subprocess.Popen([sys.executable, "-m", "app.mcp_servers", profile,
                                        "--transport", "streamable-http", "--port", str(port)])
            children.append(process)
            wait_for_port(process, port)
            env[f"LIGHTHOUSE_{profile.upper()}_MCP"] = f"http://127.0.0.1:{port}/mcp"
        children.append(subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app",
                                         "--host", "0.0.0.0", "--port", env.get("PORT", "8000")], env=env))
        while all(child.poll() is None for child in children):
            sleep(.25)
        raise SystemExit(1)
    finally:
        for child in reversed(children):
            if child.poll() is None:
                child.terminate()
        for child in reversed(children):
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    main()
