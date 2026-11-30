"""Start only this release's localhost API/web, with a separate empty profile."""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import signal
import socket
import subprocess
import sys
import time
from ctypes import wintypes
from pathlib import Path
from urllib.request import urlopen

from dotenv import dotenv_values
from local_setup import ROOT, read_profile

LOCAL = ROOT / ".local"
STATE = LOCAL / "r0-processes.json"
LOGS = LOCAL / "r0-logs"
NO_WINDOW = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
PROFILE_LABEL = "R0"


def identity(pid: int) -> str | None:
    if os.name != "nt":
        try:
            return Path(f"/proc/{pid}/stat").read_text().split()[21]
        except OSError:
            return None
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        values = [wintypes.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(handle, *(ctypes.byref(value) for value in values)):
            return None
        return str((values[0].dwHighDateTime << 32) | values[0].dwLowDateTime)
    finally:
        kernel.CloseHandle(handle)


def state() -> dict:
    return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}


def save(value: dict) -> None:
    LOCAL.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def alive(record: dict | None) -> bool:
    return bool(record and record.get("identity") is not None and identity(record["pid"]) == record["identity"])


def initialize() -> dict[str, str]:
    if not (LOCAL / "api.env").exists():
        subprocess.run([
            sys.executable, str(ROOT / "scripts/local_setup.py"),
            "--api-port", "8030", "--web-port", "5198",
        ], cwd=ROOT, check=True, creationflags=NO_WINDOW)
    return read_profile()


def stop() -> None:
    records = state()
    for name in ("web", "api"):
        record = records.pop(name, None)
        if alive(record):
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(record["pid"]), "/T", "/F"],
                               capture_output=True, check=False, creationflags=NO_WINDOW)
            else:
                os.killpg(record["pid"], signal.SIGTERM)
    save(records)
    print(f"{PROFILE_LABEL} processes stopped; its data and other projects were preserved.")


def start(map_config: Path | None) -> None:
    profile = initialize()
    if not (ROOT / "web/dist/version.json").exists():
        raise RuntimeError(f"Prepare and build the release before starting {PROFILE_LABEL}.")
    env = {**os.environ, **profile, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    env["VOYAURA_DEV_API_URL"] = "http://127.0.0.1:" + profile["VOYAURA_LOCAL_API_PORT"]
    env["VITE_API_BASE_URL"] = "/api/v1"
    env["VITE_AUTH_MODE"] = profile.get("VOYAURA_AUTH_MODE","owner")
    env["VITE_ENABLE_PLANNER_PRACTICE"] = "false"
    records = state()
    if map_config is None and records.get("map_config_file"):
        map_config = Path(records["map_config_file"])
    if map_config:
        values = dotenv_values(map_config)
        if not values.get("VOYAURA_AMAP_WEB_KEY"):
            raise RuntimeError("Selected local map configuration has no Web service key.")
        for key in ("VOYAURA_AMAP_WEB_KEY", "VOYAURA_AMAP_WEB_PRIVATE_KEY"):
            env[key] = values.get(key) or ""
        records["map_config_file"] = str(map_config.resolve())
    LOGS.mkdir(exist_ok=True)
    node = __import__("shutil").which("node")
    if not node:
        raise RuntimeError("Node.js is required.")
    commands = {
        "api": ([sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
                 "--port", profile["VOYAURA_LOCAL_API_PORT"]], ROOT / "api", "/health"),
        "web": ([node, str(ROOT / "web/node_modules/vite/bin/vite.js"), "preview", "--host", "127.0.0.1",
                 "--port", profile["VOYAURA_LOCAL_WEB_PORT"], "--strictPort"], ROOT / "web", "/"),
    }
    launched = []
    try:
        for name, (command, cwd, path) in commands.items():
            if alive(records.get(name)):
                continue
            port = int(profile["VOYAURA_LOCAL_API_PORT" if name == "api" else "VOYAURA_LOCAL_WEB_PORT"])
            with socket.socket() as connection:
                if connection.connect_ex(("127.0.0.1", port)) == 0:
                    raise RuntimeError(f"Port {port} belongs to another process; it was not stopped.")
            with (LOGS / f"{name}.log").open("ab") as output:
                process = subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                           stdout=output, stderr=subprocess.STDOUT,
                                           creationflags=NO_WINDOW, start_new_session=os.name != "nt")
            records[name] = {"pid": process.pid, "identity": identity(process.pid)}
            save(records)
            launched.append(name)
            deadline = time.monotonic() + 35
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(f"{PROFILE_LABEL} {name} exited; inspect its local log.")
                try:
                    with urlopen(f"http://127.0.0.1:{port}{path}", timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    pass
                time.sleep(0.25)
            else:
                raise RuntimeError(f"{PROFILE_LABEL} {name} startup timed out.")
    except Exception:
        # Stop only processes created by this attempt; do not stop an earlier healthy instance.
        failed = {key: value for key, value in records.items() if key in launched}
        save(failed)
        stop()
        save({key: value for key, value in records.items() if key not in launched})
        raise
    save(records)
    print("Web: http://127.0.0.1:" + profile["VOYAURA_LOCAL_WEB_PORT"])
    print("API: http://127.0.0.1:" + profile["VOYAURA_LOCAL_API_PORT"])
    print("Map configured: " + str(bool(env.get("VOYAURA_AMAP_WEB_KEY"))))
    print("Image provider: " + env.get("VOYAURA_IMAGE_PROVIDER", "disabled") + "; text model enabled: " + env.get("VOYAURA_AGENT_LLM_ENABLED", "false"))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["start", "stop", "status"])
    parser.add_argument("--map-config-file", type=Path)
    args = parser.parse_args()
    if args.action == "start":
        start(args.map_config_file)
    elif args.action == "stop":
        stop()
    else:
        for name in ("api", "web"):
            print(name + ": " + ("running" if alive(state().get(name)) else "stopped"))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        sys.exit(str(error))
