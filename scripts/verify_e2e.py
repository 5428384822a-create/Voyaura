"""Run real browser/HTTP acceptance against a fresh, separate local test database.

No personal profile/database is read or modified. No cloud calls. Test records are
explicitly labelled fixtures. Logs stay under ignored .local; no token is printed.
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import uuid
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_ready(url: str, process: subprocess.Popen) -> None:
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError("Test service exited; inspect its local log.")
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        time.sleep(0.25)
    raise RuntimeError("Timed out starting isolated test services.")


def main() -> int:
    account_mode="--accounts" in sys.argv
    production="--production" in sys.argv
    test_args=[arg for arg in sys.argv[1:] if arg not in {"--accounts","--production"}]
    folder = ROOT / ".local" / ("e2e-" + uuid.uuid4().hex[:10])
    folder.mkdir(parents=True)
    api_port, web_port = free_port(), free_port()
    while web_port == api_port:
        web_port = free_port()
    token = secrets.token_urlsafe(32)
    env = {
        **os.environ,
        "VOYAURA_ENVIRONMENT": "local",
        "VOYAURA_AUTH_MODE": "accounts" if account_mode else "owner",
        "VOYAURA_REGISTRATION_ENABLED":"true" if account_mode else "false",
        "VOYAURA_SESSION_COOKIE_SECURE":"false",
        "VOYAURA_SESSION_COOKIE_NAME":"voyaura_test_"+uuid.uuid4().hex[:10],
        "VITE_AUTH_MODE":"accounts" if account_mode else "owner",
        "VOYAURA_E2E_ACCOUNTS":"1" if account_mode else "0",
        "VOYAURA_DATABASE_URL": "sqlite:///" + (folder / "test.db").as_posix(),
        "VOYAURA_AUTH_TOKEN": token,
        "VOYAURA_AUTH_USERNAME": "AuroraRovella",
        "VOYAURA_AMAP_WEB_KEY": "",
        "VOYAURA_AMAP_WEB_PRIVATE_KEY": "",
        "VOYAURA_AGENT_LLM_ENABLED": "false",
        "VOYAURA_AGENT_LLM_API_KEY": "",
        "VOYAURA_DEEPSEEK_API_KEY": "",
        "VOYAURA_IMAGE_PROVIDER": "disabled",
        "VITE_AMAP_KEY": "",
        "VITE_AMAP_SECURITY_CODE": "",
        "VITE_API_BASE_URL": "/api/v1",
        "VITE_ENABLE_PLANNER_PRACTICE": "true",
        "VOYAURA_DEV_API_URL": f"http://127.0.0.1:{api_port}",
        "VOYAURA_E2E_OUTPUT": str(folder / "artifacts"),
        "VOYAURA_E2E_PYTHON": sys.executable,
        "VOYAURA_E2E_TOKEN": token,
        "VOYAURA_E2E_API_URL": f"http://127.0.0.1:{api_port}/api/v1",
        "VOYAURA_E2E_WEB_URL": f"http://127.0.0.1:{web_port}",
        "VOYAURA_CORS_ORIGINS": f"http://127.0.0.1:{web_port}",
    }
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=ROOT / "api",
        env=env,
        check=True,
    )
    subprocess.run(
        [sys.executable, "-m", "app.seed"], cwd=ROOT / "api", env=env, check=True
    )
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    node = shutil.which("node")
    if npm is None or node is None:
        raise RuntimeError("Node/npm are required; run npm ci in web first.")
    processes = []
    logs = []
    # Fresh clones have no ignored build metadata. Prepare a truthful test identity,
    # retaining any existing release identity and removing only files this run owns.
    created_metadata = []
    metadata = [ROOT / "api/app/release-info.json", ROOT / "web/public/version.json"]
    payload = None
    if not any(path.exists() for path in metadata):
        info = {"product": "Voyaura", "release": "e2e-local", "channel": "test",
                "source_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                "source_dirty": bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True).strip()),
                "built_at": datetime.now(UTC).isoformat()}
        payload = json.dumps(info, ensure_ascii=False, indent=2) + "\n"
        for path in metadata:
            with path.open("x", encoding="utf-8") as file:
                file.write(payload)
            created_metadata.append(path)
    try:
        commands = [
            (
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(api_port),
                ],
                ROOT / "api",
                "api.log",
            ),
            (
                [
                    node,
                    str(ROOT / "web/node_modules/vite/bin/vite.js"),
                    *(["preview"] if production else []),
                    "--host",
                    "127.0.0.1",
                    "--strictPort",
                    "--port",
                    str(web_port),
                ],
                ROOT / "web",
                "web.log",
            ),
        ]
        for command, cwd, name in commands:
            log = (folder / name).open("w", encoding="utf-8")
            logs.append(log)
            processes.append(
                subprocess.Popen(
                    command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT
                )
            )
        wait_ready(f"http://127.0.0.1:{api_port}/health", processes[0])
        wait_ready(f"http://127.0.0.1:{web_port}/", processes[1])
        print(
            "Running isolated browser acceptance; fixtures are not real travel.",
            flush=True,
        )
        command = [npm, "run", "test:e2e"]
        if test_args:
            command.extend(["--", *test_args])
        return subprocess.call(command, cwd=ROOT / "web", env=env)
    finally:
        # Only the exact two children launched by this invocation are terminated.
        for process in reversed(processes):
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
        for log in logs:
            log.close()
        for path in created_metadata:
            if path.exists() and path.read_text(encoding="utf-8") == payload:
                path.unlink()
        print("Isolated test evidence:", folder)


if __name__ == "__main__":
    raise SystemExit(main())
